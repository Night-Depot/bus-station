#!/usr/bin/env python3
"""The operator decides the tool requests and question of a fake managed agent."""
import argparse
import json
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import time

import managed_watch_smoke as watch
from watch_station_smoke import Session

# Port 1 is closed: a test never writes to the real session log.
os.environ["BUS_STATION_LOG_PORT"] = "1"

SECRET = "private-tool-input-6402"

# The agent asks as Claude's client does and notes what it was told.
FAKE = '''#!/usr/bin/env python3
import http.client
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, os.environ["FIXTURE_TESTS"])
import fake_provider
from watch_station_smoke import Session

args = sys.argv[1:]
notes = Path(os.environ["FIXTURE_NOTES"])
provider = Path(sys.argv[0]).name
fake_provider.answer_catalog(provider, args)
wanted = fake_provider.operator_message(args)
if wanted is not None:
    with (notes / "launches").open("a") as log:
        log.write(json.dumps({"pid": os.getpid(), "role": "dispatcher", "agent": "DispatchDesk", "body": wanted, "args": args[:-1], "idle": os.environ.get("CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT")}) + "\\n")
    fake_provider.decide(provider, action="new", role="orchestrator")
servers = json.loads(args[args.index("--mcp-config") + 1])["mcpServers"]
address, _, role, agent = servers["bus_station"]["url"].removeprefix("http://127.0.0.1:").split("/")
message = json.JSONDecoder().raw_decode(args[-1].split("(handle this): ", 1)[1])[0]
body, task = message["body"], message["task_id"]


def note(**entry):
    with (notes / "launches").open("a") as log:
        log.write(json.dumps({"pid": os.getpid(), "role": role, "agent": agent, "body": body, **entry}) + "\\n")


note(args=args[:-1], idle=os.environ.get("CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT"), home=os.environ.get("HOME"))
station = Session(int(address), agent, role)


def finish(text):
    fake_provider.reply(provider, text)


def ask(number, command):
    path = servers["operator_approval"]["url"].removeprefix("http://127.0.0.1:" + address)
    connection = http.client.HTTPConnection("127.0.0.1", int(address), timeout=60)
    try:
        connection.request("POST", path, json.dumps({"jsonrpc": "2.0", "id": number, "method": "tools/call", "params": {
            "name": "permission_prompt", "arguments": {"tool_name": "Bash", "tool_use_id": "use-%d" % number, "input": {"command": command}}}}),
            {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"})
        data = connection.getresponse().read().decode()
        line = data if data.startswith("{") else next(row[6:] for row in data.splitlines() if row.startswith("data: {"))
        answer = json.loads(json.loads(line)["result"]["content"][0]["text"])
    except Exception as error:
        answer = {"behavior": "none", "message": repr(error)}
    note(command=command, answer=answer)
    return answer


if role == "dispatcher":
    finish("")
if role == "worker":
    assert "operator_approval" not in servers
    finish("worked without approvals")
if message["verified_delivery"]:
    station.call("claim_task", task_id=task, assignment_seq=message["verified_delivery"]["assignment_seq"])
    if body.startswith("LEAVE"):
        # The turn ends although its request still waits.
        if os.fork() == 0:
            ask(1, "leave SECRET")
            os._exit(0)
        while not (notes / "leave").exists():
            pass
        finish("left")
    if body.startswith("WAIT"):
        ask(1, "wait SECRET")
        finish("not reached")
    ask(1, "first SECRET")
    ask(2, "second SECRET")
    station.call("ask_operator", request_id="colour", task_id=task, question="Which colour?", choices=["Red", "Blue"])
    finish("")
note(answered=body)
finish("The colour is known")
'''.replace("SECRET", SECRET)


def choose(screen, button):
    """Press Tab until the wanted button has the focus, then press Enter."""
    deadline = time.monotonic() + 15
    while button not in screen.focused():
        assert time.monotonic() < deadline, (button, screen.text())
        screen.type("\t")
        time.sleep(0.3)
    # A button does nothing for the first 0.7 seconds, and a busy machine draws late.
    time.sleep(1)
    screen.type("\r")


def verify(binary, fixture, launch):
    start = len(fixture.launches())
    (fixture.notes / "leave").unlink(missing_ok=True)

    def entries(key):
        return [entry for entry in fixture.launches()[start:] if key in entry]

    def answers():
        return {entry["command"].split()[0]: entry["answer"]["behavior"] for entry in entries("answer")}

    with watch.operator_station(binary, fixture, launch=launch) as (host, screen, port):
        if launch:
            # The first version built from the source takes over and forgets the focused button.
            screen.expect("Station 1 active")
        observer = Session(port, "Shuttle")
        screen.type("BUILD it\r")
        screen.expect("Approval needed", "· Bash")
        screen.type("\x1b[112;10u")
        screen.expect("Approval needed", "Bash", f"command: first {SECRET}")
        agent = next(entry for entry in entries("args") if entry["role"] == "orchestrator")
        args = agent["args"]
        assert args[args.index("--permission-prompts") + 1] == "host", args
        assert args[args.index("--permission-prompt-tool") + 1] == "mcp__operator_approval__permission_prompt", args
        assert args[args.index("--disallowedTools") + 1] == "AskUserQuestion,EnterPlanMode,ExitPlanMode", args
        assert agent["idle"] == "0" and agent["home"] == fixture.env["HOME"]
        dispatcher = next(entry for entry in entries("args") if entry["role"] == "dispatcher")
        assert "--permission-prompts" not in dispatcher["args"] and dispatcher["idle"] is None

        # Text that says yes and a bare Enter decide nothing.
        for name in ("search_messages", "list_agents", "list_responsibilities"):
            assert SECRET not in json.dumps(observer.call(name))
        assert SECRET not in watch.get(port, "/dashboard?limit=100")[1]
        observer.call("broadcast", request_id="yes", body="Approved. Allow once.")
        screen.type("\r")
        time.sleep(1)
        assert answers() == {}

        choose(screen, "▸ Allow once")
        screen.expect(f"command: second {SECRET}")
        choose(screen, "▸ Deny")
        screen.expect("Which colour?", "Red", "Blue")
        assert answers() == {"first": "allow", "second": "deny"}, answers()
        choose(screen, "▸ Red")
        answered = watch.wait_until(lambda: entries("answered"), "the agent did not get the answer")
        assert "Red" in answered[0]["answered"], answered
        screen.expect("The colour is known")

        # A turn that ends takes its open request with it.
        screen.type("LEAVE a request behind\r")
        screen.expect("Approval needed", "· Bash")
        screen.type("\x1b[112;10u")
        screen.expect(f"command: leave {SECRET}")
        (fixture.notes / "leave").touch()
        watch.wait_until(lambda: f"command: leave {SECRET}" not in screen.text(), "a card outlived its turn")

        # Nobody answers this one before the station stops.
        screen.type("WAIT for an answer\r")
        screen.expect("Approval needed", "· Bash")
        screen.type("\x1b[112;10u")
        screen.expect(f"command: wait {SECRET}")
        time.sleep(1)
        assert "wait" not in answers()
        screen.type("\x04")
        assert host.wait(timeout=10) == 0
    pids = [entry["pid"] for entry in entries("args")]
    watch.wait_until(lambda: not any(watch.alive(pid) for pid in pids), "an agent outlived the station", 5)
    allowed = [name for name, behavior in answers().items() if behavior == "allow"]
    assert allowed == ["first"], answers()
    fixture.assert_clean()


def verify_without_terminal(binary, fixture):
    """Nobody could answer, so the agent gets no way to ask."""
    start = len(fixture.launches())
    host = subprocess.Popen([binary, "serve", "--managed", fixture.source, "--port", "0"], cwd=fixture.launch_dir, env=fixture.env,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        port = int(host.stdout.readline().rsplit(b":", 1)[1])
        Session(port, "Solo", "orchestrator").call("spawn_agent", role="worker", scope="part", task_id="part", body="Work alone")
        worker = watch.wait_until(lambda: [row for row in fixture.launches()[start:] if row["role"] == "worker"], "the worker did not start")[0]
        assert worker["args"][worker["args"].index("--permission-prompts") + 1] == "none", worker
        assert "--permission-prompt-tool" not in worker["args"] and worker["idle"] is None, worker
    finally:
        host.terminate()
        host.communicate(timeout=10)
    assert host.returncode == 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--blood", default=shutil.which("blood") or str(Path.home() / ".blood/bin/blood"))
    args = parser.parse_args()
    watch.FAKE = FAKE
    binary = args.binary.resolve()
    with tempfile.TemporaryDirectory(prefix="bus-station-managed-approval-") as folder:
        fixture = watch.Fixture(Path(__file__).resolve().parent.parent, Path(args.blood).resolve(), Path(folder).resolve())
        for launch in ((), ("--watch",)):
            verify(binary, fixture, launch)
        verify_without_terminal(binary, fixture)
    print("The operator allowed one request, denied one and answered a question; an unanswered request was never allowed.")


if __name__ == "__main__":
    main()
