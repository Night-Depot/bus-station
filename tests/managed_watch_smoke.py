#!/usr/bin/env python3
"""Assign work to a fake Dispatcher in a managed watch session on a real PTY."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import contextlib
import fcntl
import http.client
import json
import os
from pathlib import Path
import pty
import re
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time

from watch_station_smoke import Session

# Port 1 is closed: a test never writes to the real session log.
os.environ["BUS_STATION_LOG_PORT"] = "1"

CLEAR = b"\x1b[2J"
TITLE = "Bus Station  /  Live Board"
SECRET = "private depot code 7719"

# The message text selects a behavior. Every launch is recorded.
FAKE = '''#!/usr/bin/env python3
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, os.environ["FIXTURE_TESTS"])
import fake_provider
from watch_station_smoke import Session

args = sys.argv[1:]
notes = Path(os.environ["FIXTURE_NOTES"])
provider = Path(sys.argv[0]).name
fake_provider.answer_catalog(provider, args)
wanted = fake_provider.operator_message(args)
if wanted is not None:
    role, agent, message = "dispatcher", "DispatchDesk", {"sender": "You", "body": wanted}
else:
    if provider == "codex":
        url = json.loads(next(arg for arg in args if arg.startswith("mcp_servers.bus_station.url=")).partition("=")[2])
    else:
        url = json.loads(args[args.index("--mcp-config") + 1])["mcpServers"]["bus_station"]["url"]
    address, _, role, agent = url.removeprefix("http://127.0.0.1:").split("/")
    message = json.JSONDecoder().raw_decode(args[-1].split("(handle this): ", 1)[1])[0]
with (notes / "launches").open("a") as log:
    log.write(json.dumps({"pid": os.getpid(), "provider": provider, "model": args[args.index("--model") + 1], "role": role, "agent": agent, "sender": message["sender"], "body": message["body"], "cwd": os.getcwd()}) + "\\n")
if role != "dispatcher":
    fake_provider.reply(provider, "Working on it", args[args.index("--session-id") + 1] if "--session-id" in args else "fixture")

if message["body"].startswith("FAIL"):
    sys.exit(1)
if message["body"].startswith("HANG"):
    child = subprocess.Popen(["/bin/sleep", "300"])
    (notes / "descendant").write_text(str(child.pid))
    time.sleep(300)
while not (notes / "release").exists():
    time.sleep(0.05)
if wanted is not None:
    fake_provider.decide(provider, action="new", role="orchestrator")
station = Session(int(address), agent, role)
station.call("list_responsibilities")
result = "Noted: " + message["body"]
if message["body"].startswith("QUESTION |"):
    station.call("forward_message", seq=message["seq"], target="You")
elif message["body"].startswith("ASK"):
    station.call("send_private", peer=message["sender"], request_id="reply-%d" % message["seq"], body="Use the second plan")
fake_provider.reply(provider, result)
'''


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def wait_until(check, what, seconds=40):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.03)
    raise AssertionError(what() if callable(what) else what)


class Fixture:
    def __init__(self, project, compiler, root):
        self.source = root / "checkout"
        self.launch_dir = root / "elsewhere"
        self.notes = root / "notes"
        self.scratch = root / "scratch"
        home = root / "home"
        bin_dir = root / "bin"
        for folder in (self.source, self.launch_dir, self.notes, self.scratch, home, bin_dir):
            folder.mkdir()
        (self.source / "src").mkdir()
        for source in [*project.glob("src/*.blood"), project / "package.blood", project / "package.lock"]:
            shutil.copyfile(source, self.source / source.relative_to(project))
        self.files = sorted(path.name for path in self.source.iterdir())
        for name in ("claude", "codex"):
            fake = bin_dir / name
            fake.write_text(FAKE)
            fake.chmod(0o700)
        # Only the compiler sees the real home, which holds its package receipts.
        wrapper = root / "blood"
        wrapper.write_text(f"#!/bin/sh\nHOME={shlex.quote(str(Path.home()))} exec {shlex.quote(str(compiler))} \"$@\"\n")
        wrapper.chmod(0o700)
        path = os.pathsep.join([str(bin_dir), str(Path(sys.executable).parent), "/usr/bin", "/bin"])
        for name in ("claude", "codex"):
            assert shutil.which(name, path=path) == str(bin_dir / name)
        self.models = home / "config" / "bus-station" / "role-models.json"
        self.models.parent.mkdir(parents=True)
        self.env = os.environ | {
            "PATH": path, "BLOOD_EXE": str(wrapper), "TMPDIR": str(self.scratch),
            "HOME": str(home), "XDG_CONFIG_HOME": str(home / "config"),
            "FIXTURE_TESTS": str(project / "tests"), "FIXTURE_NOTES": str(self.notes),
            # Title jobs are extra turns that would blur the counts below.
            "BUS_STATION_NO_TITLE_REFINEMENT": "1",
        }

    def launches(self):
        log = self.notes / "launches"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def dispatched(self):
        return [row for row in self.launches() if row["role"] == "dispatcher"]

    def descendant(self):
        note = self.notes / "descendant"
        return int(note.read_text()) if note.exists() and note.read_text() else None

    def assert_clean(self):
        assert sorted(path.name for path in self.source.iterdir()) == self.files
        assert not list(self.launch_dir.iterdir())
        # The compiler keeps its own directory here. The watcher removes its own.
        assert not list(self.scratch.glob(".bus-station-build*")), list(self.scratch.iterdir())
        commands = subprocess.run(["ps", "-axo", "command"], capture_output=True, text=True, check=True).stdout
        assert str(self.scratch) not in commands, "a compiler or candidate outlived the station"


class Screen:
    """The latest complete repaint of a host attached to a PTY."""

    def __init__(self, master):
        self.master = master
        self.output = bytearray()
        threading.Thread(target=self.drain, daemon=True).start()

    def drain(self):
        with contextlib.suppress(OSError):
            while page := os.read(self.master, 65536):
                self.output.extend(page)

    def text(self):
        """Every drawn piece of a row on a line of its own, without colours."""
        frame = bytes(self.output).rpartition(CLEAR)[2].decode(errors="replace")
        return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", re.sub(r"\x1b\[\d+;\d+H", "\n", frame))

    def focused(self):
        """The button or row that Enter would act on."""
        frame = bytes(self.output).rpartition(CLEAR)[2].decode(errors="replace")
        return re.sub(r"\x1b\[[0-9;]*m", "", "".join(re.findall(r"\x1b\[7m((?:\x1b\[38[0-9;]*m)?[^\x1b]*)", frame)))

    def expect(self, *marks):
        wait_until(lambda: all(mark in self.text() for mark in marks), lambda: (marks, self.text()))

    def type(self, text):
        os.write(self.master, text.encode())


def open_terminal():
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 50, 200, 0, 0))
    return master, slave


@contextlib.contextmanager
def operator_station(binary, fixture, *options, launch=("--watch",)):
    master, slave = open_terminal()
    initial = termios.tcgetattr(slave)
    host = subprocess.Popen(
        [binary, *launch, "--managed", fixture.source, "--port", "0", *options],
        cwd=fixture.launch_dir, env=fixture.env, stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
    )
    screen = Screen(master)
    try:
        screen.expect("To dispatcher ›")
        assert termios.tcgetattr(slave) != initial
        port = int(bytes(screen.output).split(b"http://127.0.0.1:", 1)[1].split()[0])
        yield host, screen, port
        assert host.wait(timeout=10) == 0
        assert termios.tcgetattr(slave) == initial, "terminal mode was not restored"
        wait_until(lambda: b"\x1b[?2004l" in screen.output, "bracketed paste stayed on")
    finally:
        if host.poll() is None:
            # The station stops its providers only on a graceful exit.
            host.terminate()
            try:
                host.wait(timeout=5)
            except subprocess.TimeoutExpired:
                host.kill()
                host.wait()
        os.close(slave)
        os.close(master)


def get(port, target):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=7)
    try:
        connection.request("GET", target)
        reply = connection.getresponse()
        return reply.status, reply.read().decode()
    finally:
        connection.close()


def assert_private(binary, port, worker):
    status, dashboard = get(port, "/dashboard?limit=100")
    assert status == 200 and SECRET not in dashboard
    command = subprocess.run([binary, "dashboard", "--json", "--port", str(port)], capture_output=True, text=True, timeout=10, check=True)
    assert json.loads(command.stdout)["agents"] and SECRET not in command.stdout
    assert SECRET not in get(port, "/events/worker/Shuttle")[1]
    assert worker.call("search_messages", query=SECRET)["messages"] == []
    for name in ("read_messages", "wait_messages", "search_messages"):
        for peer in ("You", "DispatchDesk"):
            extra = {"timeout_ms": 0} if name == "wait_messages" else {}
            result, _ = worker.rpc("tools/call", {"name": name, "arguments": {"peer": peer, **extra}})
            assert SECRET not in json.dumps(result), result
    for name in ("list_agents", "list_responsibilities"):
        assert SECRET not in json.dumps(worker.call(name))


def verify_reload(binary, fixture):
    board = fixture.source / "src" / "dashboard_board.blood"
    original = board.read_text()
    with operator_station(binary, fixture, "--dispatcher-model", "sonnet") as (host, screen, port):
        screen.expect("Station 1 active", TITLE, "Settings · Sonnet")
        sender = Session(port, "Express")
        receiver = Session(port, "Shuttle")
        owner = Session(port, "Bystander", "orchestrator")
        tokens = [client.headers["Mcp-Session-Id"] for client in (sender, receiver, owner)]
        first = sender.call("broadcast", request_id="initial", body="first announcement")
        receiver.call("ack_messages", seq=first["seq"])
        later = sender.call("broadcast", request_id="unread", body="still unread")
        lease = sender.call("reserve_file", path="fixture.txt", ttl=300)

        assignment = f"Move the depot 💡 {SECRET}"
        screen.type(assignment + "\r")
        screen.expect(assignment, "DispatchDesk · dispatcher ●")
        launch = wait_until(lambda: fixture.launches(), "the Dispatcher did not start")[0]
        assert launch["model"] == "sonnet" and launch["body"] == assignment
        assert launch["cwd"] == str(fixture.source)
        draft = "› half-typed 💡 dra"
        screen.type(draft[2:])
        screen.expect(draft)

        def confirm_resident_state(turn_running):
            assert host.poll() is None
            assert tokens == [client.headers["Mcp-Session-Id"] for client in (sender, receiver, owner)]
            assert sender.call("broadcast", request_id="initial", body="first announcement") == first
            unread = receiver.call("read_messages")
            assert unread["cursor"] == first["seq"] and unread["messages"] == [later]
            assert sender.call("list_reservations")["result"] == [lease]
            assert len(fixture.dispatched()) == 1 and alive(launch["pid"]) == turn_running
            assert_private(binary, port, receiver)

        confirm_resident_state(True)
        board.write_text(original.replace(TITLE, "Bus Station revised"))
        screen.expect("Station 2 active", "Bus Station revised", assignment, draft)
        confirm_resident_state(True)

        board.write_text(original + "\ninvalid syntax (\n")
        screen.expect("Station build failed", "Bus Station revised", draft)
        confirm_resident_state(True)

        # The turn that started before both rebuilds can still finish.
        (fixture.notes / "release").touch()
        screen.expect("  Assigned to ", "  Working on it", "DispatchDesk · dispatcher ○", "Station build failed", draft)
        assert [(row["role"], row["body"]) for row in fixture.launches()[1:]] == [("orchestrator", assignment)]
        wait_until(lambda: not alive(launch["pid"]), "the finished provider was not reaped")

        board.write_text(original.replace(TITLE, "Bus Station repaired"))
        screen.expect("Station 4 active", "Bus Station repaired", draft)
        confirm_resident_state(False)

        # The prompt of a turn from before the rebuilds opens from the agent list.
        screen.type("\x1b[97;10u")
        screen.expect("Back to station", "DispatchDesk · dispatcher")
        for _ in range(12):
            screen.type("\t")
            time.sleep(0.2)
            if "DispatchDesk · dispatcher" in (screen.focused() or ""):
                break
        screen.type("\r")
        screen.expect("Prompt · DispatchDesk", "Latest message", SECRET)
        assert_private(binary, port, receiver)
        screen.type("\x1b[27u")
        screen.expect("Back to station")
        screen.type("\x1b[27u")
        screen.expect(draft)

        # Finish the preserved draft, then fail one turn without repeating it.
        screen.type("ft\x15FAIL this request\r")
        screen.expect("  FAIL this request", "  I couldn't route that message with the configured Dispatcher model.")
        time.sleep(1)
        assert [entry["body"] for entry in fixture.dispatched()] == [assignment, "FAIL this request"]

        screen.type("HANG until shutdown\r")
        descendant = wait_until(fixture.descendant, "the hanging turn did not start")
        hanging = fixture.dispatched()[-1]["pid"]
        assert_private(binary, port, receiver)
        screen.type("\x04")
        assert host.wait(timeout=10) == 0
    board.write_text(original)
    wait_until(lambda: not alive(hanging) and not alive(descendant), "a provider process outlived the station", 5)
    fixture.assert_clean()


def verify_agent_messages(binary, fixture):
    """Expects the release note, so only the held turn waits."""
    release = fixture.notes / "release"
    release.unlink()
    start = len(fixture.dispatched())
    with operator_station(binary, fixture) as (host, screen, port):
        screen.expect("Station 1 active")
        alpha = Session(port, "Alpha", "orchestrator")
        beta = Session(port, "Beta", "manager")
        shuttle = Session(port, "Shuttle")

        def tell(agent, request, body, **extra):
            return agent.call("send_private", peer="DispatchDesk", request_id=request, body=body, **extra)

        def mail(agent):
            rows = agent.call("search_messages", peer="DispatchDesk", sender="DispatchDesk")["messages"]
            return [row["body"] for row in reversed(rows)]

        def turns():
            return [(entry["sender"], entry["body"]) for entry in fixture.dispatched()[start:]]

        # Everything below arrives while the first turn is held open.
        screen.type(f"Build the depot {SECRET}\r")
        expected = [("You", f"Build the depot {SECRET}")]
        wait_until(lambda: turns() == expected, turns)
        tell(beta, "note", "ASK which plan")
        tell(alpha, "note", "Hello from Alpha")
        tell(beta, "broken", "FAIL for Beta")
        tell(alpha, "report", f"RESULT | Walls are up {SECRET} \x1b[2J")
        screen.type("Second request\r")
        screen.expect("  Second request")
        tell(beta, "late", "Last note")
        time.sleep(0.5)
        assert turns() == expected, "two turns ran at once"
        release.touch()
        expected += [
            ("Beta", "ASK which plan"), ("Alpha", "Hello from Alpha"), ("Beta", "FAIL for Beta"),
            ("You", "Second request"), ("Beta", "Last note"),
        ]
        wait_until(lambda: turns() == expected, turns)
        screen.expect(
            "  Noted: Hello from Alpha", "  Dispatcher could not route this message.",
            f"  Walls are up {SECRET} \\u{{1b}}[2J", "  Noted: Last note",
        )
        assert mail(beta) == ["Use the second plan"]
        assert mail(alpha) == []
        built = [row for row in fixture.launches() if row["body"] == f"Build the depot {SECRET}" and row["role"] == "orchestrator"]
        assert len(built) == 1, "the owner did not get the operator's own words"
        time.sleep(0.3)
        screen.type("\t")
        time.sleep(0.3)
        screen.type("\r")
        screen.expect("Hide technical details", "  Claude returned no completed turn; check login and tool permissions")

        # An agent that thanks for every reply ends the exchange with one turn.
        tell(beta, "thanks", "Thanks")
        expected.append(("Beta", "Thanks"))
        screen.expect("  Noted: Thanks")
        time.sleep(1)
        assert turns() == expected and mail(beta) == ["Use the second plan"]

        owner = Session(port, built[0]["agent"], "orchestrator")
        task = owner.call("search_messages", peer="DispatchDesk", sender="DispatchDesk")["messages"][-1]["task_id"]
        question = f"QUESTION | Paint the {SECRET} door?"
        tell(owner, "question", question, task_id=task)
        expected.append((built[0]["agent"], question))
        screen.expect("Your input needed · ", f"Paint the {SECRET} door?", "Reply here", "DispatchDesk · dispatcher ○")
        assert_private(binary, port, shuttle)
        tell(owner, "done", "DONE | Depot finished", task_id=task)
        screen.expect("  Depot finished")
        wait_until(lambda: "Reply here" not in screen.text(), screen.text)
        assert turns() == expected
        screen.type("\x04")
    fixture.assert_clean()


def verify_saved_model(binary, fixture):
    saved = {"dispatcher": {"provider": "codex", "id": "gpt-fixture"}, "manager": None, "orchestrator": None}
    fixture.models.write_text(json.dumps(saved))
    fixture.notes.joinpath("release").touch()
    for options, chosen in (((), ("codex", "gpt-fixture")), (("--dispatcher-model", "opus"), ("claude", "opus"))):
        with operator_station(binary, fixture, *options) as (_, screen, port):
            screen.expect("Station 1 active")
            screen.type("Use the saved model\r")
            screen.expect("  Assigned to ", "DispatchDesk · dispatcher ○")
            launch = fixture.dispatched()[-1]
            assert (launch["provider"], launch["model"]) == chosen, launch
            screen.type("\x04")

    launches = len(fixture.launches())
    fixture.models.write_text('{"dispatcher": {"provider": "codex"')
    for options in ((), ("--dispatcher-model", "opus")):
        stopped = subprocess.run(
            [binary, "--watch", "--managed", fixture.source, "--port", "0", *options], cwd=fixture.launch_dir,
            env=fixture.env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10,
        )
        assert stopped.returncode != 0 and "listening" not in stopped.stdout, stopped
        assert str(fixture.models) in stopped.stderr, stopped
    fixture.models.unlink()
    assert len(fixture.launches()) == launches
    fixture.assert_clean()


def verify_hangup(binary, fixture):
    """Close the terminal itself, as a terminal window does."""
    (fixture.notes / "descendant").unlink(missing_ok=True)
    master, slave = open_terminal()
    host = subprocess.Popen(
        [binary, "--watch", "--managed", fixture.source, "--port", "0"],
        cwd=fixture.launch_dir, env=fixture.env, stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
        preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0),
    )
    os.close(slave)
    output = b""
    try:
        while b"Building station 1" not in output:
            output += os.read(master, 65536)
        os.write(master, b"HANG until the window closes\r")
        reader = threading.Thread(target=lambda: drain_until(master, "dispatcher ●".encode()), daemon=True)
        reader.start()
        descendant = wait_until(fixture.descendant, "the hanging turn did not start")
        launch = fixture.launches()[-1]
        reader.join(timeout=10)
        assert not reader.is_alive()
    finally:
        os.close(master)
        try:
            host.wait(timeout=10)
        finally:
            if host.poll() is None:
                host.kill()
                host.wait()
    assert host.returncode >= 0, f"the station died from signal {-host.returncode}"
    wait_until(lambda: not alive(launch["pid"]) and not alive(descendant), "a provider process outlived the window", 5)
    fixture.assert_clean()


def drain_until(master, mark):
    output = b""
    while mark not in output:
        output += os.read(master, 65536)


def verify_refused_versions(binary, fixture):
    """A version that cannot go on with the state never replaces the running one."""
    main, board = fixture.source / "src" / "main.blood", fixture.source / "src" / "dashboard_board.blood"
    saved, screen_state = fixture.source / "src" / "protocol_saved.blood", fixture.source / "src" / "dashboard_saved.blood"
    originals = {path: path.read_text() for path in (main, board, saved, screen_state)}

    def change(path, old, new):
        text = originals[path]
        assert old in text, old
        path.write_text(text.replace(old, new))

    with operator_station(binary, fixture) as (host, screen, port):
        screen.expect("Station 1 active", TITLE)
        worker = Session(port, "Express")
        first = worker.call("broadcast", request_id="kept", body="still here")
        screen.type("draft that stays")

        def refused(number, reason):
            screen.expect(f"Station {number} was not started: {reason}", TITLE, "› draft that stays")
            assert host.poll() is None
            assert worker.call("broadcast", request_id="kept", body="still here") == first

        # A new field without a default.
        change(saved, "    priv sequence: u64,\n", "    priv sequence: u64,\n    priv surprise: u64,\n")
        saved.write_text(saved.read_text().replace("sequence: app.sequence,\n", "sequence: app.sequence, surprise: 1,\n"))
        refused(2, "it cannot read the state: surprise must be")
        # A field that the new version would silently drop.
        text = originals[screen_state].replace("    priv error: str,\n", "").replace(", error: screen.error.clone()", "").replace("    screen.error = saved.error.clone()\n", "")
        screen_state.write_text(text)
        saved.write_text(originals[saved])
        refused(3, "it would lose state.window.screen.error")
        screen_state.write_text(originals[screen_state])
        # One that crashes on the state, and one that never answers.
        change(main, "return check_station_state()? }", "let none: Vec<u64> = []\n            return none[words.len()].to_u8() }")
        refused(4, "it stopped while reading the state")
        change(main, "return check_station_state()? }", "std.sys.Clock.sleep(std.time.millis(60_000)) }")
        screen.expect("Station 5 was slow; checking it again")
        refused(5, "it was too slow to read the state")
        main.write_text(originals[main])
        change(board, TITLE, "Bus Station repaired")
        screen.expect("Station 6 active", "Bus Station repaired", "› draft that stays")
        assert worker.call("broadcast", request_id="kept", body="still here") == first
        screen.type("\x15\x04")
    board.write_text(originals[board])
    fixture.assert_clean()


def verify_signal(binary, fixture, number):
    (fixture.notes / "descendant").unlink(missing_ok=True)
    with operator_station(binary, fixture) as (host, screen, _):
        # The first build is still running when the assignment arrives.
        screen.expect("Building station 1")
        screen.type("HANG during the build\r")
        descendant = wait_until(fixture.descendant, "the hanging turn did not start")
        launch = fixture.launches()[-1]
        assert launch["model"] == "haiku"
        host.send_signal(number)
        assert host.wait(timeout=10) == 0
    wait_until(lambda: not alive(launch["pid"]) and not alive(descendant), "a provider process outlived the station", 5)
    fixture.assert_clean()


def verify_without_terminal(binary, fixture):
    launches = len(fixture.launches())
    host = subprocess.Popen(
        [binary, "--watch", "--managed", fixture.source, "--port", "0"], cwd=fixture.launch_dir, env=fixture.env,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    try:
        port = int(host.stdout.readline().rsplit(b":", 1)[1])
        output = b""
        while b"No global messages." not in output:
            page = os.read(host.stdout.fileno(), 65536)
            assert page, output
            output += page
        assert b"\x1b" not in output and b"Private" not in output, output
        agents = json.loads(get(port, "/dashboard")[1])["agents"]
        assert [row["online"] for row in agents if row["id"] == "DispatchDesk"] == [True], agents
        host.terminate()
        assert host.wait(timeout=10) == 0
    finally:
        if host.poll() is None:
            host.kill()
        host.wait()
        host.stdout.close()
    assert len(fixture.launches()) == launches
    fixture.assert_clean()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("--blood", default=shutil.which("blood") or str(Path.home() / ".blood/bin/blood"))
    args = parser.parse_args()
    binary = Path(args.binary).resolve()
    project = Path(__file__).resolve().parent.parent
    bystander = subprocess.Popen(["/bin/sleep", "600"])

    def signals(binary, fixture):
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            verify_signal(binary, fixture, number)

    # Each group has a checkout, a compiler store and stations of its own.
    groups = [
        [verify_reload, verify_agent_messages, verify_saved_model],
        [signals, verify_hangup, verify_without_terminal],
        [verify_refused_versions],
    ]

    def run(group):
        with tempfile.TemporaryDirectory(prefix="bus-station-managed-watch-") as folder:
            fixture = Fixture(project, Path(args.blood).resolve(), Path(folder).resolve())
            for verify in group:
                verify(binary, fixture)

    try:
        with ThreadPoolExecutor(len(groups)) as pool:
            list(pool.map(run, groups))
        assert bystander.poll() is None
    finally:
        bystander.kill()
        bystander.wait()
    print("Managed watch kept the operator draft, Dispatcher turn and station state through rebuilds and cleaned up on exit.")


if __name__ == "__main__":
    main()
