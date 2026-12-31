#!/usr/bin/env python3
"""Find the compiler for --watch, then start both modes from its menu on a real PTY."""
import argparse
import contextlib
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import termios

from launch_menu_smoke import ENTER, LEAVE
import managed_watch_smoke as watch

# Port 1 is closed: a test never writes to the real session log.
os.environ["BUS_STATION_LOG_PORT"] = "1"

GOOD = "blood 0.0.26 (#26b18274, store vintage #33f2e756)"


def write_compiler(path, version=GOOD, status=0, log=""):
    """A compiler that only knows its version and notes how it was asked to build."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'#!/bin/sh\nif [ "$1" = --version ]; then echo "{version}"; exit {status}; fi\necho "$0" >> "{log}"\nexit 1\n')
    path.chmod(0o700)
    return path


def verify_lookup(binary, fixture, root):
    log = root / "builds"
    env = {key: value for key, value in fixture.env.items() if key != "BLOOD_EXE"}
    assert shutil.which("blood", path=env["PATH"]) is None, "blood is on the PATH of the fixture"
    on_path = root / "tools" / "blood"
    in_home = Path(env["HOME"]) / ".blood" / "bin" / "blood"
    with_path = {"PATH": f"{on_path.parent}{os.pathsep}{env['PATH']}"}

    def refuse(reason, **extra):
        stopped = subprocess.run([binary, "--watch", "--managed", fixture.source, "--port", "0"], cwd=fixture.launch_dir,
            env=env | extra, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20)
        assert stopped.returncode == 1 and stopped.stdout == "" and reason in stopped.stderr, (reason, stopped)

    def accept(compiler, **extra):
        log.unlink(missing_ok=True)
        # The station and its builds run in different directories.
        host = subprocess.Popen([binary, "--watch", "--managed", fixture.source, "--port", "0"], cwd=fixture.launch_dir,
            env=env | extra, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        try:
            watch.wait_until(lambda: log.exists() and log.read_text().endswith("\n"), f"{compiler} did not build")
            assert Path(log.read_text().splitlines()[0]).is_absolute() and compiler.samefile(log.read_text().splitlines()[0])
        finally:
            host.terminate()
            _, errors = host.communicate(timeout=10)
        assert host.returncode == 0 and errors == "bus-station: Session log offline, retrying\n", errors

    refuse("no Blood compiler found; install Blood 0.0.26")
    write_compiler(in_home, log=log)
    accept(in_home)
    write_compiler(on_path, log=log)
    accept(on_path, **with_path)
    chosen = write_compiler(root / "chosen" / "blood", log=log)
    accept(chosen, BLOOD_EXE="../chosen/blood", **with_path)
    accept(chosen, BLOOD_EXE=str(chosen), **with_path)

    # Good compilers on PATH and in the home never replace a wrong BLOOD_EXE.
    refuse("BLOOD_EXE not found: ../missing/blood", BLOOD_EXE="../missing/blood", **with_path)
    plain = root / "plain"
    plain.write_text("text\n")
    refuse(f"BLOOD_EXE is not an executable file: {plain}", BLOOD_EXE=str(plain), **with_path)
    broken = write_compiler(root / "broken", status=3)
    refuse(f"cannot run the Blood compiler {broken}", BLOOD_EXE=str(broken), **with_path)
    for version in ("blood 0.0.260 (#26b18274)", "blood 0.0.25", "blood 10.0.26", "something else"):
        wrong = write_compiler(root / "wrong", version)
        refuse(f"--watch needs Blood 0.0.26, but {wrong} is: {version}", BLOOD_EXE=str(wrong), **with_path)
    write_compiler(on_path, "blood 0.0.260")
    refuse(f"--watch needs Blood 0.0.26, but {on_path} is: blood 0.0.260", **with_path)
    shutil.rmtree(in_home.parents[1])


@contextlib.contextmanager
def launch(binary, folder, env):
    """A bare --watch, which must end by itself and restore the terminal."""
    master, slave = watch.open_terminal()
    initial = termios.tcgetattr(slave)
    host = subprocess.Popen([binary, "--watch"], cwd=folder, env=env | {"BUS_STATION_PORT": "0"},
        stdin=slave, stdout=slave, stderr=slave, start_new_session=True)
    screen = watch.Screen(master)
    try:
        yield host, screen
        host.wait(timeout=10)
        assert termios.tcgetattr(slave) == initial, "terminal mode was not restored"
    finally:
        if host.poll() is None:
            host.terminate()
            try:
                host.wait(timeout=5)
            except subprocess.TimeoutExpired:
                host.kill()
                host.wait()
        os.close(slave)
        os.close(master)


def verify_menu(binary, fixture, root):
    wrong = write_compiler(root / "wrong", "blood 0.0.260")
    for folder, env, reason in (
        (fixture.source, fixture.env | {"BLOOD_EXE": str(wrong)}, b"--watch needs Blood 0.0.26"),
        (fixture.launch_dir, fixture.env, b"--watch is only for developing Bus Station"),
    ):
        with launch(binary, folder, env) as (host, screen):
            watch.wait_until(lambda: reason in screen.output, lambda: bytes(screen.output))
            assert host.wait(timeout=10) == 1
            assert ENTER not in screen.output, "the menu opened before the checks"

    for key in ("\x1b", "1", "2"):
        with launch(binary, fixture.source, fixture.env) as (host, screen):
            watch.wait_until(lambda: b"Esc cancel" in screen.output, "the launch menu did not open")
            assert b"listening" not in screen.output
            screen.type(key)
            if key == "1":
                screen.expect("Station 1 active", watch.TITLE, "Agents  ·  0/0 online")
                host.send_signal(signal.SIGINT)
            elif key == "2":
                screen.expect("Station 1 active", "DispatchDesk · dispatcher ○", "To dispatcher ›")
                screen.type("Move the depot\r")
                started = watch.wait_until(fixture.dispatched, "the Dispatcher did not start")[0]
                assert started["cwd"] == str(fixture.source) and started["body"] == "Move the depot"
                (fixture.notes / "release").touch()
                screen.expect("  Assigned to ", "  Working on it", "DispatchDesk · dispatcher ○")
                screen.type("\x04")
            assert host.wait(timeout=10) == 0
            watch.wait_until(lambda: LEAVE in screen.output, "the menu stayed on the screen")
            assert key != "\x1b" or b"listening" not in screen.output, "a cancelled launch started a station"
        fixture.assert_clean()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--blood", default=shutil.which("blood") or str(Path.home() / ".blood/bin/blood"))
    args = parser.parse_args()
    binary = args.binary.resolve()
    with tempfile.TemporaryDirectory(prefix="bus-station-watch-menu-") as folder:
        root = Path(folder).resolve()
        fixture = watch.Fixture(Path(__file__).resolve().parent.parent, Path(args.blood).resolve(), root)
        verify_lookup(binary, fixture, root)
        verify_menu(binary, fixture, root)
    print("Watch found only the right compiler, and its menu cancelled or started both modes and restored the terminal.")


if __name__ == "__main__":
    main()
