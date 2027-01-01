#!/usr/bin/env python3
"""Test the launch menu on a real PTY: every way out must restore the terminal."""
import argparse
import fcntl
import os
from pathlib import Path
import pty
import selectors
import shutil
import signal
import struct
import subprocess
import tempfile
import termios
import time

# Port 1 is closed: a test never writes to the real session log.
os.environ["BUS_STATION_LOG_PORT"] = "1"

# The menu only, so no station starts and no port is opened.
HOST = r'''
namespace menu_fixture

pub fn main() -> u8 needs { std.sys.Env, std.sys.Poll, std.sys.Tty, std.sys.Stdio, std.sys.Signals, std.os.Libc } {
    try {
        let chosen = bus_station.launcher.choose()?
        if chosen is .Some(launch) {
            let mode = if launch.mode is .Manual { "Manual" } else { "Dispatcher" }
            let port = if launch.port is .Some(number) { "$number" } else { "default" }
            std.sys.Stdio.eprintln("chose $mode on $port")
        } else {
            std.sys.Stdio.eprintln("cancelled")
        }
        0
    } catch {
        bus_station.CliError { message } => {
            std.sys.Stdio.eprintln(message)
            2
        },
        _ => 1,
    }
}
'''
ERROR = "namespace bus_station\n\npub struct CliError {\n    pub message: str,\n}\n"
ENTER = b"\x1b[?1049h\x1b[>1u\x1b[?25l"
LEAVE = b"\x1b[0m\x1b[<1u\x1b[?25h\x1b[?1049l"


def resize(fd, rows, cols):
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


class Menu:
    def __init__(self, binary, port=None, size=(24, 80)):
        self.master, self.slave = pty.openpty()
        resize(self.slave, *size)
        self.initial = termios.tcgetattr(self.slave)
        env = {key: value for key, value in os.environ.items() if key != "BUS_STATION_PORT"}
        if port is not None:
            env["BUS_STATION_PORT"] = port
        self.output = bytearray()
        self.host = subprocess.Popen(
            [binary], env=env, stdin=self.slave, stdout=self.slave, stderr=self.slave, start_new_session=True)
        self.events = selectors.DefaultSelector()
        self.events.register(self.master, selectors.EVENT_READ)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self.host.poll() is None:
            self.host.kill()
            self.host.wait(timeout=5)
        self.events.close()
        os.close(self.slave)
        os.close(self.master)

    def read(self, seconds):
        for fd, _ in self.events.select(seconds):
            self.output.extend(os.read(fd.fd, 8192))

    def expect(self, mark, start=0):
        deadline = time.monotonic() + 5
        while mark not in self.output[start:]:
            assert time.monotonic() < deadline, (mark, bytes(self.output))
            self.read(0.1)

    def press(self, keys, mark):
        start = len(self.output)
        os.write(self.master, keys)
        self.expect(mark, start)

    def finish(self, result, code=0, opened=True):
        # Restoring modes waits on Darwin until the PTY master has read all output.
        deadline = time.monotonic() + 5
        while self.host.poll() is None and time.monotonic() < deadline:
            self.read(0.05)
        assert self.host.poll() == code, (self.host.poll(), bytes(self.output))
        self.expect(result)
        assert termios.tcgetattr(self.slave) == self.initial
        assert self.output.count(ENTER) == self.output.count(LEAVE) == int(opened), bytes(self.output)
        if opened:
            assert self.output.index(LEAVE) < self.output.index(result)


def verify(project, compiler):
    with tempfile.TemporaryDirectory(prefix="bus-station-launch-menu-") as directory:
        fixture = Path(directory)
        for name in ("cli/launcher.blood", "dashboard/colors.blood", "dashboard/keys.blood", "dashboard/operator_ui.blood"):
            shutil.copyfile(project / "src" / name, fixture / Path(name).name)
        (fixture / "package.blood").write_text(
            'Package { name: "menu_fixture", toolchain: "0.0.30", ffi: Ffi {}, entry: "menu_fixture.main" }\n')
        (fixture / "main.blood").write_text(HOST)
        (fixture / "error.blood").write_text(ERROR)
        binary = fixture / "menu"
        subprocess.run(
            [compiler, "--db", str(fixture / "compiler-db"), "--frozen", "build", "-o", binary],
            cwd=fixture, check=True, timeout=60)

        ready = b"Esc cancel"
        for keys, result in [
            (b"\r", b"chose Manual on default"), (b"2", b"chose Dispatcher on default"),
            (b"\x1b[B\r", b"chose Dispatcher on default"), (b"\x1b", b"cancelled"), (b"\x1b[27u", b"cancelled"),
            (b"q", b"cancelled"), (b"\x03", b"cancelled"), (b"\x1b[120;10u", b"cancelled"),
        ]:
            with Menu(binary) as menu:
                menu.expect(ready)
                assert termios.tcgetattr(menu.slave) != menu.initial
                os.write(menu.master, keys)
                menu.finish(result)

        # An arrow split across reads is not Esc, and a resize redraws the menu.
        with Menu(binary, port="0") as menu:
            menu.expect(b"> 1. Manual  |  Connect your own agents")
            os.write(menu.master, b"\x1b[")
            time.sleep(0.2)
            menu.press(b"B", b"\x1b[7m> 2. Dispatcher  |  Chat and managed Claude sessions")
            start = len(menu.output)
            resize(menu.slave, 2, 12)
            menu.expect(b"\x1b[2;1H\x1b[7m> 2. Dispat\x1b[0m", start)
            assert b"Choose mode" not in menu.output[start:]
            os.write(menu.master, b"\r")
            menu.finish(b"chose Dispatcher on 0")

        for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            with Menu(binary) as menu:
                menu.expect(ready)
                menu.host.send_signal(number)
                menu.finish(b"cancelled")

        with Menu(binary, port="70000") as menu:
            menu.finish(b"BUS_STATION_PORT must be an integer from 0 to 65535", code=2, opened=False)
        # A PTY without a size still shows the whole menu.
        with Menu(binary, size=(0, 0)) as menu:
            menu.expect(ready)
            os.write(menu.master, b"1")
            menu.finish(b"chose Manual on default")
    print("Launch menu started both modes, cancelled on keys and signals, followed a resize, and restored the terminal each time.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blood", default=shutil.which("blood") or str(Path.home() / ".blood/bin/blood"))
    args = parser.parse_args()
    verify(Path(__file__).resolve().parent.parent, str(Path(args.blood).resolve()))
