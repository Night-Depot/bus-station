#!/usr/bin/env python3
"""Replace the core, keys and draft of a managed station while its agent works and asks."""
import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import threading
import time

import codex_approval_smoke as codex
import managed_approval_smoke as approval
import managed_watch_smoke as watch
from watch_station_smoke import Session

# Port 1 is closed: a test never writes to the real session log.
os.environ["BUS_STATION_LOG_PORT"] = "1"

SECRET = approval.SECRET

# Asks once, works on until told, asks again and reports.
FAKE = approval.FAKE.replace('''    ask(1, "first ''', '''    if body.startswith("LONG"):
        ask(1, "before SECRET")
        while not (notes / "go-on").exists():
            time.sleep(0.05)
        ask(2, "after SECRET")
        finish("Long work is done")
    ask(1, "first ''').replace("before SECRET", f"before {SECRET}").replace("after SECRET", f"after {SECRET}").replace("import sys\n", "import sys\nimport time\n", 1)

CODEX = codex.FAKE.replace('ask("first")\n', '''ask("first")
while not (notes / "go-on").exists():
    time.sleep(0.05)
''')
assert CODEX != codex.FAKE


def commands():
    return subprocess.run(["ps", "-axo", "pid,command"], capture_output=True, text=True, check=True).stdout.splitlines()


def descriptors(pid):
    rows = subprocess.run(["lsof", "-a", "-p", str(pid), "-d", "0-999", "-Ff"], capture_output=True, text=True).stdout
    return len([row for row in rows.splitlines() if row.startswith("f")])


def assert_nothing_leaked(fixture):
    """The state stays in memory: no file that the station could have written holds it, and no argument."""
    assert not any(SECRET in line for line in commands()), "private text is an argument"
    for folder in (fixture.scratch, fixture.source, fixture.launch_dir):
        for path in folder.rglob("*"):
            if path.is_file():
                data = path.read_bytes()
                assert SECRET.encode() not in data and b"unsent words" not in data, path


def verify(binary, fixture):
    sources = {name: fixture.source / "src" / name for name in ("store/station.blood", "dashboard/keys.blood", "dashboard/screen.blood", "dashboard/board.blood")}
    originals = {name: path.read_text() for name, path in sources.items()}

    def edit(name, old, new):
        text = sources[name].read_text()
        assert old in text, old
        sources[name].write_text(text.replace(old, new))

    def answers():
        return {entry["command"].split()[0]: entry["answer"]["behavior"] for entry in fixture.launches() if "answer" in entry}

    with watch.operator_station(binary, fixture) as (host, screen, port):
        screen.expect("Station 1 active")
        worker = Session(port, "Express", "orchestrator")
        first = worker.call("broadcast", request_id="kept", body="kept message")
        lease = worker.call("reserve_file", path="kept.txt", ttl=600)
        screen.type("LONG job for the agent\r")
        screen.expect("Approval needed", "· Bash")
        agent = next(row for row in fixture.launches() if row["role"] == "orchestrator")
        screen.type("unsent words\x1b[13;2usecond # line\x1b[D\x1b[D\x1b[D\x1b[D")
        screen.expect("unsent words", "second # line")

        # A waiting client gets its normal empty answer early and asks again.
        problems, pages, stop = [], [], threading.Event()

        def listen():
            try:
                listener = Session(port, "Listener", "orchestrator")
                listener.timeout = 30
                while not stop.is_set():
                    pages.append(listener.call("wait_messages", peer="Express", timeout_ms=20000))
            except Exception as problem:
                problems.append(repr(problem))

        listening = threading.Thread(target=listen, daemon=True)
        listening.start()

        # The key, the prompt of the draft and a rule of the core change at once.
        edit("dashboard/keys.blood", "if byte >= 32 && byte < 127 {", "if byte == '%' { return .Some(Key { code: .Char(64) }) }\n            if byte >= 32 && byte < 127 {")
        edit("dashboard/screen.blood", '"To dispatcher › "', '"New prompt › "')
        edit("store/station.blood", "peer is not registered", "nobody here has that name")
        screen.expect("Station update is ready and waits for your permission decision", "To dispatcher › unsent words")
        time.sleep(2)
        assert answers() == {}, "a waiting request was decided"
        assert watch.alive(agent["pid"]) and "New prompt" not in screen.text()

        screen.expect("Approval needed", "· Bash")
        screen.type("\x1b[112;10u")
        approval.choose(screen, "▸ Allow once")
        screen.expect("Station 2 active", "New prompt › unsent words", "second # line")
        watch.wait_until(lambda: answers() == {"before": "allow"}, answers)
        assert host.poll() is None and watch.alive(agent["pid"])
        watch.wait_until(lambda: pages or problems, "the wait did not end for the new version")
        assert not problems and not any(page["messages"] for page in pages), (problems, pages)
        # The caret is where it was, and the new key works.
        screen.type("%")
        screen.expect("second # @line")
        failed, _ = worker.rpc("tools/call", {"name": "send_private", "arguments": {"peer": "Nobody", "request_id": "x", "body": "x"}})
        assert "nobody here has that name" in json.dumps(failed), failed
        assert worker.call("broadcast", request_id="kept", body="kept message") == first
        assert worker.call("list_reservations")["result"] == [lease]
        assert_nothing_leaked(fixture)

        # The same turn of the same agent asks again, now in the new version.
        (fixture.notes / "go-on").touch()
        screen.expect("Approval needed", "· Bash")
        screen.type("\x1b[112;10u")
        screen.expect(f"command: after {SECRET}")
        approval.choose(screen, "▸ Deny")
        screen.expect("Long work is done", "second # @line")
        assert answers() == {"before": "allow", "after": "deny"}, answers()
        watch.wait_until(lambda: not watch.alive(agent["pid"]), "the finished agent was not reaped")

        # Several more replacements leave no descriptors and no old programs behind.
        before = descriptors(host.pid)
        for number in (3, 4, 5):
            edit("dashboard/board.blood", watch.TITLE if number == 3 else f"Board {number - 1}", f"Board {number}")
            screen.expect(f"Station {number} active", f"Board {number}", "second # @line")
        assert descriptors(host.pid) <= before, (before, descriptors(host.pid))
        programs = [path.name for path in fixture.scratch.glob(".bus-station-build*/station-*")]
        assert programs == ["station-5"], programs

        # A message sent now still wakes the client that waited through it all.
        worker.call("broadcast", request_id="late", body="late message")
        worker.call("send_private", peer="Listener", request_id="wake", body="wake up")
        watch.wait_until(lambda: any(page["messages"] for page in pages) or problems, "the listener got nothing")
        assert not problems, problems
        stop.set()
        worker.call("send_private", peer="Listener", request_id="end", body="stop")
        listening.join(timeout=25)
        assert not listening.is_alive() and not problems, problems

        # Return sends the kept draft, with its line break.
        screen.type("\x1b[F\r")
        sent = watch.wait_until(lambda: [row for row in fixture.launches() if row["body"].startswith("unsent words")], "the draft was not sent")
        assert sent[0]["body"] == "unsent words\nsecond # @line", sent
        assert_nothing_leaked(fixture)
        screen.type("\x04")
    for name, text in originals.items():
        sources[name].write_text(text)
    fixture.assert_clean()


def verify_codex(binary, fixture):
    """The card of a Codex hook postpones the new version, whose agents still ask through it."""
    board = fixture.source / "src" / "dashboard/board.blood"

    def entries(key, value):
        return [entry for entry in fixture.launches() if entry.get(key) == value]

    def decision(name):
        return codex.decision(watch.wait_until(lambda: entries("asked", name), f"the hook did not end: {name}")[0])["behavior"]

    with watch.operator_station(binary, fixture) as (host, screen, port):
        screen.expect("Station 1 active")
        screen.type("BUILD it\r")
        screen.expect("Approval needed", "· Bash")
        screen.type("\x1b[112;10u")
        screen.expect(f"command: first {codex.SECRET}")
        agent, = entries("role", "orchestrator")
        board.write_text(board.read_text().replace(watch.TITLE, "Board 2"))
        screen.expect("Station update is ready and waits for your permission decision", f"command: first {codex.SECRET}")
        time.sleep(2)
        assert not entries("asked", "first") and "Board 2" not in screen.text(), "a waiting request was decided"
        approval.choose(screen, "▸ Allow once")
        screen.expect("Station 2 active", "Board 2")
        assert decision("first") == "allow" and host.poll() is None and watch.alive(agent["pid"])
        # The turn from before, then an agent of the new version.
        (fixture.notes / "go-on").touch()
        screen.expect(f"command: second {codex.SECRET}")
        approval.choose(screen, "▸ Deny")
        assert decision("second") == "deny"
        (fixture.notes / "drop").touch()
        (fixture.notes / "finish").touch()
        screen.expect("All requests were decided")
        screen.type("WAIT for an answer\r")
        screen.expect("Approval needed", "· Bash")
        screen.type("\x1b[112;10u")
        screen.expect(f"command: wait {codex.SECRET}")
        approval.choose(screen, "▸ Allow once")
        assert decision("wait") == "allow"
        assert len(entries("role", "app-server")) == 1, "the hook was looked up again"
        assert codex.NOTICE not in screen.text()
        screen.type("\x04")
    fixture.assert_clean()


def verify_signal(binary, fixture):
    """A signal that arrives while the final state is checked still ends the station."""
    main, board = fixture.source / "src" / "main.blood", fixture.source / "src" / "dashboard/board.blood"
    old = "return check_station_state()? }"
    assert old in main.read_text()

    def checks():
        return {line.split()[0] for line in commands() if str(fixture.scratch) in line and "--check-station-state" in line}

    with watch.operator_station(binary, fixture) as (host, screen, port):
        screen.expect("Station 1 active")
        main.write_text(main.read_text().replace(old, "std.sys.Clock.sleep(std.time.millis(2_000))\n            return check_station_state()? }"))
        first = watch.wait_until(checks, "the new version was not checked")
        watch.wait_until(lambda: checks() - first, "the final state was not checked")
        host.send_signal(signal.SIGTERM)
        assert host.wait(timeout=10) == 0
        assert "Station 2 active" not in screen.text()
    fixture.assert_clean()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--blood", default=shutil.which("blood") or str(Path.home() / ".blood/bin/blood"))
    args = parser.parse_args()
    binary = args.binary.resolve()
    with tempfile.TemporaryDirectory(prefix="bus-station-watch-handover-") as folder:
        watch.FAKE = FAKE
        fixture = watch.Fixture(Path(__file__).resolve().parent.parent, Path(args.blood).resolve(), Path(folder).resolve())
        verify(binary, fixture)
        verify_signal(binary, fixture)
    with tempfile.TemporaryDirectory(prefix="bus-station-watch-codex-") as folder:
        verify_codex(binary, codex.open_fixture(args.blood, folder, CODEX))
    print("New versions of the core, keys and draft took over a working agent, its permission turn, the draft and all station state.")


if __name__ == "__main__":
    main()
