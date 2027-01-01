#!/usr/bin/env python3
"""Play one task through the simulated station: no model, listener or file."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile
import time

import managed_watch_smoke as watch

# Port 1 is closed: a test never writes to the real session log.
os.environ["BUS_STATION_LOG_PORT"] = "1"


def press(screen, mark):
    """Press Tab until the mark is on the focused row or in the hint about it, then Enter."""
    deadline = time.monotonic() + 15
    while mark not in screen.focused() and not (mark.startswith("Enter") and mark in screen.text()):
        assert time.monotonic() < deadline, (mark, screen.text())
        screen.type("\t")
        time.sleep(0.3)
    # A button does nothing for the first 0.7 seconds, and a busy machine draws late.
    time.sleep(1)
    screen.type("\r")


def decide(screen):
    """Two agents wait: a long call that has to be read first, and a short one."""
    locked = "Allow once: read all of it first"
    screen.expect("Approval needed", "· Write")
    screen.type("\x1b[112;10u")
    screen.expect("· Write", "Show more lines", locked)
    for _ in range(10):
        if locked not in screen.text():
            break
        press(screen, "Show more lines")
        time.sleep(0.9)
    press(screen, "Enter allows Write for")
    screen.expect("command: npm test -- autosave --run", "▸ Deny")
    press(screen, "Enter denies Bash for")
    screen.expect("Mock: you allowed this Write call once. Nothing was run.", "Mock: you denied this Bash call. Nothing was run.")
    watch.wait_until(lambda: "Approval needed" not in screen.text(), lambda: screen.text())


def verify(binary):
    with tempfile.TemporaryDirectory(prefix="bus-station-lab-") as folder:
        root = Path(folder)
        tools = root / "bin"
        tools.mkdir()
        # Any program that the lab starts would leave a mark.
        for name in ("claude", "codex", "git", "blood"):
            tool = tools / name
            tool.write_text(f"#!/bin/sh\necho {name} >> {root / 'started'}\n")
            tool.chmod(0o700)
        env = os.environ | {"PATH": f"{tools}:/usr/bin:/bin", "HOME": folder, "XDG_CONFIG_HOME": f"{folder}/config"}
        before = sorted(root.rglob("*"))

        def run(*options):
            return subprocess.run([binary, *options], cwd=root, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20)

        assert "requires an interactive terminal" in run("--test-data").stderr
        for option in (("--managed", "."), ("--watch",), ("--integration-root", ".")):
            refused = run("--test-data", *option)
            assert refused.returncode == 2 and "--test-data runs alone" in refused.stderr, refused
        taken = run("--test-data=occupied-port")
        assert taken.returncode == 0 and taken.stdout.count("TEST MODE · port held by") == 3, taken
        assert taken.stdout.count("appears to be used by a Bus Station") == 1 and taken.stdout.count("not a recognized Bus Station") == 2, taken

        master, slave = watch.open_terminal()
        host = subprocess.Popen([binary, "--test-data"], cwd=root, env=env, stdin=slave, stdout=slave, stderr=slave, start_new_session=True)
        os.close(slave)
        screen = watch.Screen(master)
        try:
            screen.expect("TEST MODE · mock agents", " online  •  ", "Reviews (8)", "Questions (20)")
            decide(screen)
            screen.type("Try the narrow viewport\r")
            screen.expect("Tasks (13)", "Questions (21)", "What should this simulated validation cover?", "▸ Check both paths")
            screen.type("test-data: agent stopped\r")
            screen.expect("stopped before finishing.", "▸ Technical details")
            assert "fixture-secret" not in screen.text(), screen.text()
            screen.type("test-data: approval\r")
            screen.expect("Approval needed", "· Bash")
            screen.type("\x1b[112;10u")
            screen.expect("Approval needed", "command: npm test -- autosave --run", "▸ Allow once")
            screen.type("\x04")
            assert host.wait(timeout=10) == 0
        finally:
            if host.poll() is None:
                host.kill()
                host.wait()
            os.close(master)
        assert sorted(root.rglob("*")) == before, "the lab started a program or wrote a file"
    print("The lab played approvals, a task and a stopped agent without a model, program, listener or file.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    verify(parser.parse_args().binary.resolve())
