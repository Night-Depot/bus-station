#!/usr/bin/env python3
"""A whole managed session in a terminal reaches a small log store, also when the store fails or --watch replaces the station."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time

import managed_watch_smoke as watch
from managed_approval_smoke import choose
from watch_station_smoke import Session

# Port 1 is closed: a test never writes to the real session log.
os.environ["BUS_STATION_LOG_PORT"] = "1"

NOTICE = "Session log offline, retrying"

# The agent prints what Claude would, and every token that it knows.
FAKE = '''#!/usr/bin/env python3
import http.client
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, os.environ["FIXTURE_TESTS"])
import fake_provider
from watch_station_smoke import Session

args = sys.argv[1:]
notes = Path(os.environ["FIXTURE_NOTES"])
provider = Path(sys.argv[0]).name
fake_provider.answer_catalog(provider, args)
if fake_provider.operator_message(args) is not None:
    fake_provider.decide(provider, action="new", role="orchestrator")
servers = json.loads(args[args.index("--mcp-config") + 1])["mcpServers"]
address, _, role, agent = servers["bus_station"]["url"].removeprefix("http://127.0.0.1:").split("/")
message = json.JSONDecoder().raw_decode(args[-1].split("(handle this): ", 1)[1])[0]
if role == "dispatcher":
    fake_provider.reply(provider, "")
if message["body"].startswith("REQUEST | Your turn ended"):
    fake_provider.reply(provider, "reminded")
task = message["task_id"]
station = Session(int(address), agent, role)
approval = servers["operator_approval"]["url"]
tokens = [station.headers["Mcp-Session-Id"], approval.rsplit("/", 1)[1]]
(notes / "tokens").write_text(json.dumps(tokens))


def say(*blocks, kind="assistant"):
    print(json.dumps({"type": kind, "message": {"content": blocks}}), flush=True)


def ask(command):
    connection = http.client.HTTPConnection("127.0.0.1", int(address), timeout=60)
    connection.request("POST", approval.removeprefix("http://127.0.0.1:" + address), json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": "permission_prompt", "arguments": {"tool_name": "Bash", "tool_use_id": "t1", "input": {"command": command, "note": tokens[1]}}}}),
        {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"})
    connection.getresponse().read()


def count():
    """Print numbered lines until told to stop, each in two halves that part inside a character or a token."""
    step = padded = 0
    while not (notes / "stop").exists():
        padding = "x" * 400_000 if (notes / "flood").exists() and padded < 25 else ""
        padded += bool(padding)
        line = json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": f"step {step} 💡 {tokens[step % 2]} {padding}"}]}}, ensure_ascii=False).encode() + b"\\n"
        cut = line.index("💡".encode()) + (2 if step % 3 else 20)
        for part in (line[:cut], line[cut:]):
            sys.stdout.buffer.write(part)
            sys.stdout.flush()
            time.sleep(0.01)
        print("note", step, file=sys.stderr, flush=True)
        step += 1
        (notes / "steps.new").write_text(f"{step} {padded}")
        (notes / "steps.new").rename(notes / "steps")


if "COUNT" in args[-1]:
    count()
    ask("make the last stop")
    fake_provider.reply(provider, "Counted")
print("warning: tokens", *tokens, "é💡", file=sys.stderr, flush=True)
say({"type": "text", "text": "I use " + " and ".join(tokens)}, {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "make depot"}})
while not (notes / "go").exists():
    time.sleep(0.02)
ask("make depot")
say({"type": "tool_result", "tool_use_id": "t1", "content": "depot built " + "💡" * 100_000}, kind="user")
station.call("claim_task", task_id=task, assignment_seq=message["verified_delivery"]["assignment_seq"])
lease = station.call("reserve_file", path="depot.txt", ttl=300)
station.call("release_file", path="depot.txt", generation=lease["generation"])
station.call("broadcast", request_id="news", body="The depot is ready", task_id=task)
fake_provider.reply(provider, "All done")
'''


class Store:
    """Takes JSON lines like VictoriaLogs. It can be stopped, or accept a request and never answer."""

    def __init__(self):
        self.records = []
        self.hanging = 0
        self.released = threading.Event()
        self.port = 0
        self.start()

    def start(self):
        store = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                if not store.released.is_set() and store.hanging:
                    store.hanging += 1
                    store.released.wait()
                    return
                assert self.path == "/insert/jsonline?_stream_fields=session,agent", self.path
                body = self.rfile.read(int(self.headers["Content-Length"]))
                lines = body.split(b"\n")
                assert all(len(line) < 2_000_000 for line in lines)
                rows = [json.loads(line) for line in lines]
                for row in rows:
                    # Nine digits always, so that the text sorts like the time.
                    seconds, _, fraction = row["_time"].removesuffix("Z").partition(".")
                    row["_time"] = f"{seconds}.{fraction:0<9}Z"
                store.records += rows
                self.send_response(200)
                self.end_headers()

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    def find(self, event, text="", **fields):
        return [row for row in list(self.records) if row["event"] == event and text in row["_msg"] and all(row.get(key) == value for key, value in fields.items())]

    def expect(self, event, text="", **fields):
        return watch.wait_until(lambda: self.find(event, text, **fields), lambda: (event, text, fields, [(row["event"], row["_msg"][:80]) for row in self.records]))[0]


def verify(binary, fixture):
    store = Store()
    fixture.env["BUS_STATION_LOG_PORT"] = str(store.port)
    with watch.operator_station(binary, fixture) as (host, screen, port):
        screen.expect("Station 1 active")
        start = store.expect("station_start")
        session = start["session"]
        printed = bytes(screen.output).partition(b"\x1b[?1049h")[0].decode()
        assert f"Session log: http://127.0.0.1:{store.port}/select/vmui/#/?query=" in printed and session in printed, printed
        assert start["project"] == str(fixture.source) and start["agent"] == "station"
        screen.type("BUILD the depot\r")
        store.expect("operator_message", "BUILD the depot", agent="You", to="DispatchDesk")

        # Output arrives while the turn still runs.
        turn = store.expect("turn_start", role="orchestrator")
        agent, number = turn["agent"], turn["turn"]
        call = store.expect("output", "make depot", agent=agent, turn=number, tool="Bash")
        assert call["type"] == "assistant" and call["provider"] == "Claude" and json.loads(call["raw"])["type"] == "assistant", call
        assert "é💡" in store.expect("output", "warning: tokens", agent=agent, stream="stderr")["_msg"]
        assert not store.find("turn_end", turn=number)
        assert NOTICE not in screen.text()

        # Without a store the station works on and says so once.
        store.stop()
        observer = Session(port, "Shuttle")
        observer.call("broadcast", request_id="gone", body="said without a store")
        screen.expect(NOTICE, "Global Messages  ·  1 messages")
        (fixture.notes / "go").touch()
        screen.expect("Approval needed", "· Bash")
        screen.type("\x1b[112;10u")
        screen.expect("Approval needed", "command: make depot")
        choose(screen, "▸ Allow once")
        screen.expect("Global Messages  ·  2 messages")
        assert not store.find("message", "said without a store")
        store.start()
        store.expect("message", "said without a store", agent="Shuttle", channel="global")
        watch.wait_until(lambda: NOTICE not in screen.text(), "the notice stayed")
        request = store.expect("permission_request", "make depot", agent=agent, tool="Bash", turn=number)
        decision = store.expect("permission_decision", decision="allowed", card=request["card"])
        reserved = store.expect("file_reserved", agent=agent, path="depot.txt")
        released = store.expect("file_released", agent=agent, path="depot.txt")
        news = store.expect("message", "The depot is ready", agent=agent, turn=number)
        end = store.expect("turn_end", agent=agent, turn=number, outcome="finished", exit="code 0")
        assert request["_time"] < decision["_time"] < reserved["_time"] < released["_time"] < end["_time"] and news["_time"] < end["_time"]
        assert news["task"] == turn["task"] == request["task"] != ""
        assert {row["status"] for row in store.find("task", task=turn["task"])} >= {"assigned", "started"}
        store.expect("agent_start", agent=agent, parent="DispatchDesk")
        parts = sorted(store.find("output", agent=agent, type="user"), key=lambda row: int(row["part"]))
        assert [row["part"] for row in parts] == [str(number + 1) for number in range(int(parts[0]["parts"]))] and len(parts) > 1
        whole = json.loads("".join(row.get("raw", "") for row in parts))
        assert whole["message"]["content"][0]["content"] == "depot built " + "💡" * 100_000

        # A store that never answers holds nothing up.
        store.hanging = 1
        observer.call("broadcast", request_id="hang", body="first words to a hanging store")
        watch.wait_until(lambda: store.hanging > 1, "the hanging store got no request")
        slowest = 0
        for number in range(40):
            began = time.monotonic()
            observer.call("broadcast", request_id=f"hang-{number}", body=f"hanging {number}")
            slowest = max(slowest, time.monotonic() - began)
        assert slowest < 1, slowest
        assert store.hanging == 2, "more than one request at a time"
        store.released.set()
        store.expect("message", "first words to a hanging store")
        store.expect("message", "hanging 39")

        screen.type("\x1b[115;10u")
        screen.expect("Settings", "Session log: http://127.0.0.1:")
        screen.type("\x1b[98;10u")
        screen.expect("To dispatcher ›")
        screen.type("\x04")
        assert host.wait(timeout=10) == 0
    assert store.find("station_stop") and store.find("agent_exit", agent=agent)
    store.stop()

    times = [row["_time"] for row in store.records]
    assert len(set(times)) == len(times), "two records share a time"
    assert {row["session"] for row in store.records} == {session} and all(isinstance(value, str) for row in store.records for value in row.values())
    everything = json.dumps(store.records)
    tokens = json.loads((fixture.notes / "tokens").read_text()) + [observer.headers["Mcp-Session-Id"]]
    for token in tokens:
        assert token not in everything and token.rsplit("-", 1)[0] not in everything, token
    assert "I use [redacted]" in everything
    fixture.assert_clean()


def verify_off(binary, fixture):
    """Without --watch nothing is recorded, not even a connection is made."""
    store = Store()
    store.hanging = 1
    fixture.env["BUS_STATION_LOG_PORT"] = str(store.port)
    with watch.operator_station(binary, fixture, launch=()) as (host, screen, port):
        Session(port, "Shuttle").call("broadcast", request_id="quiet", body="nobody records this")
        screen.expect("Global Messages  ·  1 messages")
        screen.type("\x1b[115;10u")
        screen.expect("Settings", "saved across restarts")
        assert "Session log" not in screen.text() and b"Session log" not in bytes(screen.output)
        screen.type("\x1b[98;10u")
        screen.expect("To dispatcher ›")
        screen.type("\x04")
        assert host.wait(timeout=10) == 0
    assert store.hanging == 1 and not store.records
    store.stop()


def verify_slow_exit(binary, fixture):
    """The last records wait for the store for about a second only."""
    store = Store()
    fixture.env["BUS_STATION_LOG_PORT"] = str(store.port)
    with watch.operator_station(binary, fixture) as (host, screen, _):
        screen.expect("Station 1 active")
        store.expect("station_start")
        store.hanging = 1
        began = time.monotonic()
        screen.type("\x04")
        assert host.wait(timeout=10) == 0
        assert time.monotonic() - began < 3
    store.released.set()
    store.stop()


def verify_swap(binary, fixture):
    """New versions take the station over while an agent prints and the store fails: one complete session."""
    board = fixture.source / "src" / "dashboard/board.blood"
    original = board.read_text()
    main = fixture.source / "src" / "main.blood"
    entry = main.read_text()
    assert "return check_station_state()? }" in entry
    store = Store()
    fixture.env["BUS_STATION_LOG_PORT"] = str(store.port)

    def title(name):
        board.write_text(original.replace(watch.TITLE, name))

    def printed():
        return [int(number) for number in (fixture.notes / "steps").read_text().split()]

    with watch.operator_station(binary, fixture) as (host, screen, _):
        screen.expect("Station 1 active")
        screen.type("COUNT the buses\r")
        # The Dispatcher's decision is one JSON document at the end.
        store.expect("output", '"structured_output": {"action": "new"', agent="DispatchDesk")
        turn = store.expect("turn_start", role="orchestrator")["turn"]
        store.expect("output", "step 9 ", turn=turn)
        # The store is down, and much waits for it.
        store.stop()
        (fixture.notes / "flood").touch()
        watch.wait_until(lambda: printed()[1] == 25, "the flood did not end")
        title("Board 2")
        screen.expect("Station 2 active", "Board 2", NOTICE)
        board.write_text(original + "\ninvalid syntax (\n")
        screen.expect("Station build failed", NOTICE)
        store.start()
        store.expect("reload", stage="build_failed", version="3")
        board.write_text(original)
        main.write_text(entry.replace("return check_station_state()? }", 'std.sys.Stdio.write_out("no thanks\\n")?\n            return 1 }'))
        store.expect("reload", "Station 4 was not started: no thanks", stage="refused", version="4")
        # The store took a request and never answers it.
        store.hanging = 1
        watch.wait_until(lambda: store.hanging > 1, "the hanging store got no request")
        # Both files at once, or a slow build in between makes two versions of them.
        main.write_text(entry)
        title("Board 5")
        screen.expect("Station 5 active", "Board 5")
        assert not store.find("reload", stage="active", version="5")
        store.released.set()
        store.expect("reload", stage="active", version="5")
        (fixture.notes / "stop").touch()
        # The new version still knows the tokens and the turn.
        screen.expect("Approval needed", "· Bash")
        screen.type("\x1b[112;10u")
        screen.expect("Approval needed", "command: make the last stop")
        choose(screen, "▸ Deny")
        store.expect("turn_end", turn=turn, outcome="finished", exit="code 0")
        store.expect("permission_decision", decision="denied", tool="Bash", turn=turn)
        screen.type("\x1b[115;10u")
        session = store.expect("station_start")["session"]
        screen.expect("Settings", f"Session log: http://127.0.0.1:{store.port}/select/vmui/")
        assert session in screen.text()
        screen.type("\x1b[98;10u")
        screen.expect("To dispatcher ›")
        screen.type("\x04")
        assert host.wait(timeout=10) == 0
    store.stop()
    board.write_text(original)

    rows = sorted(store.records, key=lambda row: row["_time"])
    assert {row["session"] for row in rows} == {session} and len({row["_time"] for row in rows}) == len(rows)
    assert len(store.find("station_start")) == len(store.find("station_stop")) == 1 and not store.find("records_dropped")
    steps = [""]
    for row in rows:
        if row["event"] == "output" and row.get("type") == "assistant" and row["turn"] == turn:
            steps[-1] += row["raw"]
            if row.get("part") == row.get("parts"):
                steps.append("")
    tokens = json.loads((fixture.notes / "tokens").read_text())
    shown = ["[redacted]-" + tokens[0].rsplit("-", 1)[1], "[redacted]"]
    texts = [json.loads(raw)["message"]["content"][0]["text"] for raw in steps[:-1]]
    count = printed()[0]
    assert [text.rstrip("x").rstrip() for text in texts] == [f"step {number} 💡 {shown[number % 2]}" for number in range(count)] + ["Counted"], (count, texts[-3:])
    notes = "\n".join(row["_msg"] for row in rows if row.get("stream") == "stderr" and row["turn"] == turn).splitlines()
    assert notes == [f"note {number}" for number in range(count)], (count, notes[-3:])
    reloads = [(row["stage"], row["version"]) for row in rows if row["event"] == "reload" and row["stage"] != "slow"]
    assert reloads == [("build_started", "1"), ("active", "1"), ("build_started", "2"), ("active", "2"), ("build_started", "3"),
        ("build_failed", "3"), ("build_started", "4"), ("refused", "4"), ("build_started", "5"), ("active", "5")], reloads
    assert "dashboard/board.blood" in store.find("reload", stage="build_failed")[0]["_msg"]
    everything = json.dumps(store.records)
    for token in tokens:
        assert token not in everything and token.rsplit("-", 1)[0] not in everything, token
    fixture.assert_clean()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--blood", default=shutil.which("blood") or str(Path.home() / ".blood/bin/blood"))
    args = parser.parse_args()
    watch.FAKE = FAKE
    with tempfile.TemporaryDirectory(prefix="bus-station-session-log-") as folder:
        fixture = watch.Fixture(Path(__file__).resolve().parent.parent, Path(args.blood).resolve(), Path(folder).resolve())
        verify_off(args.binary.resolve(), fixture)
        verify(args.binary.resolve(), fixture)
        verify_slow_exit(args.binary.resolve(), fixture)
    with tempfile.TemporaryDirectory(prefix="bus-station-session-swap-") as folder:
        fixture = watch.Fixture(Path(__file__).resolve().parent.parent, Path(args.blood).resolve(), Path(folder).resolve())
        verify_swap(args.binary.resolve(), fixture)
    print("Only --watch logs. Sessions were logged whole and without tokens, also over new versions; a stopped and a hanging store held nothing up.")


if __name__ == "__main__":
    main()
