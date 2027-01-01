#!/usr/bin/env python3
"""Run the ordinary station in another project, where no Blood compiler exists."""
import argparse
import json
import os
from pathlib import Path
import signal
import shutil
import subprocess
import tempfile
import termios
import time

import managed_watch_smoke as watch
from watch_station_smoke import Session

# Port 1 is closed: a test never writes to the real session log.
os.environ["BUS_STATION_LOG_PORT"] = "1"

ONLY_FOR_DEVELOPMENT = "--watch is only for developing Bus Station"


def tree(folder):
    return {str(path.relative_to(folder)): path.read_bytes() if path.is_file() else None for path in folder.rglob("*")}


class Project(watch.Fixture):
    """A workspace of some other project. Any use of a compiler leaves a note."""

    def __init__(self, repository, root):
        tripwire = root / "tripwire"
        self.compiled = root / "compiled"
        tripwire.write_text(f'#!/bin/sh\necho "$@" >> "{self.compiled}"\nexit 1\n')
        tripwire.chmod(0o700)
        super().__init__(repository, tripwire, root)
        shutil.rmtree(self.source)
        self.source.mkdir()
        (self.source / "README").write_text("Another project\n")
        (self.source / "package.blood").write_text('Package {\n    name: "another"\n    deps: [\n        Dep {\n            name: "bus_station",\n        },\n    ]\n}\n')
        (root / "bin" / "blood").symlink_to(tripwire)
        self.places = [self.source, self.launch_dir, self.scratch, root / "home"]
        self.before = [tree(place) for place in self.places]

    def assert_untouched(self):
        assert [tree(place) for place in self.places] == self.before, [tree(place) for place in self.places]
        assert not self.compiled.exists(), self.compiled.read_text()


def children(pid):
    rows = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout
    return [int(row) for row in rows.split()]


def verify_managed(binary, project, launch):
    launches = len(project.launches())
    with watch.operator_station(binary, project, launch=launch) as (host, screen, port):
        screen.expect(watch.TITLE, "Agents  ·  ", "Chat with Dispatcher", "DispatchDesk · dispatcher ○")
        # It only asks both CLIs for their models, and that ends by itself.
        watch.wait_until(lambda: children(host.pid) == [], "an idle station kept a process", 7)
        assert project.launches()[launches:] == [], "an idle station started a turn"
        screen.type(f"Move the depot {watch.SECRET}\r")
        launch = watch.wait_until(lambda: project.launches()[launches:], "the Dispatcher did not start")[0]
        assert launch["cwd"] == str(project.source) and children(host.pid) == [launch["pid"]]
        screen.type("half-typed")
        screen.expect(f"  Move the depot {watch.SECRET}", "› half-typed")
        (project.notes / "release").touch()
        screen.expect("  Assigned to ", "  Working on it", "DispatchDesk · dispatcher ○", "› half-typed")
        assert [row["body"] for row in project.launches()[launches:]] == [f"Move the depot {watch.SECRET}"] * 2
        assert watch.SECRET not in watch.get(port, "/dashboard?limit=100")[1]
        screen.type("\x15\x04")
        assert host.wait(timeout=10) == 0
        assert b"Building the station" not in screen.output, "the ordinary dashboard mentions a rebuild"
    (project.notes / "release").unlink()
    project.assert_untouched()


def verify_menu(binary, project):
    """A bare launch asks for the mode first."""
    for key in ("\x1b", "1", "2"):
        master, slave = watch.open_terminal()
        initial = termios.tcgetattr(slave)
        host = subprocess.Popen([binary], cwd=project.launch_dir, env=project.env | {"BUS_STATION_PORT": "0"},
            stdin=slave, stdout=slave, stderr=slave, start_new_session=True)
        try:
            screen = watch.Screen(master)
            watch.wait_until(lambda: b"Esc cancel" in screen.output, "the launch menu did not open")
            assert b"listening" not in screen.output
            screen.type(key)
            if key == "1":
                screen.expect(watch.TITLE, "Agents  ·  0/0 online")
                port = int(bytes(screen.output).split(b"http://127.0.0.1:", 1)[1].split()[0])
                Session(port, "Express").call("broadcast", request_id="hello", body="hello")
                screen.expect("Agents  ·  1/1 online", "Global Messages  ·  1 messages")
                assert children(host.pid) == []
                host.send_signal(signal.SIGINT)
            elif key == "2":
                screen.expect("DispatchDesk · dispatcher ○", "To dispatcher ›")
                screen.type("FAIL in the launch directory\r")
                screen.expect("  FAIL in the launch directory", "  I couldn't route that message")
                assert project.launches()[-1]["cwd"] == str(project.launch_dir)
                screen.type("\x04")
            assert host.wait(timeout=10) == 0
            assert termios.tcgetattr(slave) == initial, "terminal mode was not restored"
            assert key != "\x1b" or b"listening" not in screen.output, "a cancelled launch started a station"
        finally:
            if host.poll() is None:
                host.terminate()
                host.wait(timeout=5)
            os.close(slave)
            os.close(master)
        project.assert_untouched()


def serve(binary, project, *options):
    return subprocess.Popen([binary, *options], cwd=project.launch_dir, env=project.env,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def verify_without_terminal(binary, project):
    for options, frames in (
        (("serve", "--port", "0", "--refresh", "1"), True),
        (("--managed", project.source, "--port", "0"), True),
        (("serve", "--managed", project.source, "--port", "0", "--no-dashboard"), False),
    ):
        with serve(binary, project, *options) as host:
            try:
                port = int(host.stdout.readline().rsplit(b":", 1)[1])
                time.sleep(2.6)
                agents = json.loads(watch.get(port, "/dashboard")[1])["agents"]
                online = [row["online"] for row in agents if row["id"] == "DispatchDesk"]
                assert online == ([True] if "--managed" in options else []), agents
                taken = subprocess.run([binary, "serve", "--port", str(port)], capture_output=True, text=True, timeout=10, env=project.env)
                assert taken.returncode == 1 and "appears to be used by a Bus Station" in taken.stderr, taken
            finally:
                host.terminate()
                output, errors = host.communicate(timeout=10)
        assert host.returncode == 0 and errors == b"", errors
        assert b"\x1b" not in output and b"Private" not in output and b"Building the station" not in output, output
        assert b"Session log" not in output, output
        if not frames:
            assert output == b"", output
        elif "--refresh" in options:
            assert 2 <= output.count(b"No global messages.") <= 4, output
        else:
            assert output.count(b"No global messages.") >= 1, output
    project.assert_untouched()


def verify_refusals(binary, project):
    missing = project.source / "missing"
    for options, reason in (
        (("--watch", "--port", "0"), ONLY_FOR_DEVELOPMENT),
        (("--watch", "--managed", project.source, "--port", "0"), ONLY_FOR_DEVELOPMENT),
        (("--managed", missing, "--port", "0"), "--managed directory not found"),
        (("--managed", project.source / "README", "--port", "0"), "--managed must name a directory"),
    ):
        stopped = subprocess.run([binary, *options], cwd=project.launch_dir, env=project.env,
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10)
        assert stopped.returncode == 1 and stopped.stdout == "" and reason in stopped.stderr, stopped
    assert "without --watch" in subprocess.run([binary, "--watch", "--port", "0"], cwd=project.launch_dir, env=project.env,
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10).stderr
    project.assert_untouched()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    binary = parser.parse_args().binary.resolve()
    with tempfile.TemporaryDirectory(prefix="bus-station-ordinary-") as folder:
        project = Project(Path(__file__).resolve().parent.parent, Path(folder).resolve())
        for launch in ((), ("serve",)):
            verify_managed(binary, project, launch)
        verify_menu(binary, project)
        verify_without_terminal(binary, project)
        verify_refusals(binary, project)
    print("The ordinary station ran managed and manual dashboards without a compiler and left the project untouched.")


if __name__ == "__main__":
    main()
