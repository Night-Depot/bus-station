#!/usr/bin/env python3
"""Run fake Manager, Orchestrator and Worker agents below a managed Dispatcher."""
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

SECRET = "private quarry code 3391"

# The assignment text selects a behavior. Every launch is recorded.
FAKE = '''#!/usr/bin/env python3
import json
import os
from pathlib import Path
import shutil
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
    with (notes / "launches").open("a") as log:
        log.write(json.dumps({"pid": os.getpid(), "provider": provider, "model": args[args.index("--model") + 1], "role": "dispatcher", "agent": "DispatchDesk",
            "session": "", "resumed": False, "sender": "You", "body": wanted, "cwd": os.getcwd(), "args": args[:-1]}) + "\\n")
    fake_provider.decide(provider, action="new", role="manager" if "LARGE" in wanted else "orchestrator")
if provider == "codex":
    assert args[0] == "exec", args
    resumed = args[1] == "resume"
    session = args[-2] if resumed else ""
    url = json.loads(next(arg for arg in args if arg.startswith("mcp_servers.bus_station.url=")).partition("=")[2])
else:
    resumed = "--resume" in args
    session = args[args.index("--resume" if resumed else "--session-id") + 1] if "--no-session-persistence" not in args else ""
    url = json.loads(args[args.index("--mcp-config") + 1])["mcpServers"]["bus_station"]["url"]
address, _, role, agent = url.removeprefix("http://127.0.0.1:").split("/")
prompt = args[-1]
message = json.JSONDecoder().raw_decode(prompt.split("(handle this): ", 1)[1])[0]
body, task = message["body"], message["task_id"]
with (notes / "launches").open("a") as log:
    log.write(json.dumps({"pid": os.getpid(), "provider": provider, "model": args[args.index("--model") + 1], "role": role, "agent": agent,
        "session": session, "resumed": resumed, "sender": message["sender"], "body": body, "cwd": os.getcwd(), "args": args[:-1]}) + "\\n")
station = Session(int(address), agent, role)


def finish(text):
    fake_provider.reply(provider, text, "thread-" + agent if provider == "codex" else session)


def hang():
    child = subprocess.Popen(["/bin/sleep", "300"])
    with (notes / "children").open("a") as log:
        log.write(f"{child.pid}\\n")
    time.sleep(300)


if role == "dispatcher":
    if body == "" or message.get("event") != "REROUTE":
        finish("")
    station.call("spawn_agent", role="orchestrator", scope="fixture", task_id=task, body="paraphrased")
    finish("")
if body.startswith("HANG"):
    hang()
if body.startswith("CRASH"):
    child = subprocess.Popen(["/bin/sleep", "300"])
    (notes / "orphan").write_text(str(child.pid))
    sys.exit(3)
if role == "worker":
    lease = station.call("reserve_file", path=agent + ".txt")
    assert lease["owner"] == agent
    finish("part built by " + agent)
delivery = message["verified_delivery"]
if delivery is None:
    # A report from the worker resumes this conversation.
    assert message["sender"] != "DispatchDesk" and resumed, (message, resumed)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", "init", "-q"], check=True)
    station.call("reserve_file", path="draft.txt")
    Path("draft.txt").write_text("draft")
    refused, _ = station.rpc("tools/call", {"name": "send_private", "arguments": {
        "peer": "DispatchDesk", "request_id": "done", "body": "DONE | All parts are built", "task_id": message["task_id"]}})
    assert refused["isError"] and "draft.txt" in json.dumps(refused), refused
    subprocess.run(["git", "add", "draft.txt"], check=True)
    subprocess.run(git + ["commit", "-qm", "draft"], check=True)
    station.call("send_private", peer="DispatchDesk", request_id="done", body="DONE | All parts are built", task_id=message["task_id"])
    station.call("set_task_status", status="done")
    Path("draft.txt").unlink()
    shutil.rmtree(".git")
    finish("ignored because DONE was sent")
assert delivery["kind"] == "root_assignment" and delivery["claim_required"] and not resumed, message
if body.startswith("DECLINE") and not (notes / "declined").exists():
    (notes / "declined").write_text(agent)
    station.call("return_task", task_id=task, assignment_seq=delivery["assignment_seq"], reason="outside my scope")
    finish("")
station.call("claim_task", task_id=task, assignment_seq=delivery["assignment_seq"])
if role == "manager":
    result, _ = station.rpc("tools/call", {"name": "spawn_agent", "arguments": {"role": "orchestrator", "scope": "x", "task_id": task, "body": "build"}})
    assert result["isError"] and "spec_review_id" in json.dumps(result), result
    finish("The spec needs approval first")
if "DECLINE" in body:
    finish("Taken over by " + agent)
station.call("spawn_agent", role="worker", scope="one part", task_id=task, body="HANG in a worker" if "STUCK" in body else "Build one part")
finish("ignored because a worker was assigned")
'''


def verify(binary, fixture):
    fixture.models.write_text(json.dumps({"dispatcher": None, "manager": {"provider": "codex", "id": "gpt-fixture"}, "orchestrator": {"provider": "claude", "id": "opus"}}))

    def turns(**wanted):
        return [entry for entry in fixture.launches() if all(entry[key] == value for key, value in wanted.items())]

    with watch.operator_station(binary, fixture) as (host, screen, port):
        observer = Session(port, "Shuttle")
        screen.expect("Station 1 active")

        # This agent and its worker stay busy during everything that follows.
        screen.type("STUCK until shutdown\r")
        watch.wait_until(lambda: turns(role="worker", body="HANG in a worker"), "the stuck worker did not start")
        stuck = turns(role="worker")[0]
        screen.type("HANG until shutdown\r")
        watch.wait_until(lambda: turns(role="orchestrator", body="HANG until shutdown"), "the stuck orchestrator did not start")

        screen.type(f"Build a wall {SECRET}\r")
        screen.expect("  All parts are built")
        first, second = turns(role="orchestrator", agent=turns(body=f"Build a wall {SECRET}", role="orchestrator")[0]["agent"])
        worker, = turns(role="worker", body="Build one part")
        assert first["body"] == f"Build a wall {SECRET}", "the Dispatcher's paraphrase replaced the operator's text"
        assert second["resumed"] and second["session"] == first["session"] and second["sender"] == worker["agent"]
        assert second["body"] == f"PROGRESS | part built by {worker['agent']}"
        assert first["model"] == worker["model"] == "opus" and turns(role="dispatcher")[0]["model"] == "haiku"
        assert first["cwd"] == str(fixture.source)
        for entry in turns(provider="claude"):
            if entry["role"] == "dispatcher" and entry["sender"] == "You":
                assert "--permission-prompts" not in entry["args"] and entry["args"][entry["args"].index("--tools") + 1] == "", entry
            else:
                assert entry["args"][entry["args"].index("--permission-prompts") + 1] == ("none" if entry["role"] == "dispatcher" else "host"), entry
            assert "--permission-mode" not in entry["args"] and not any(arg.startswith("--") and "dangerously" in arg for arg in entry["args"]), entry

        screen.type("CRASH while building\r")
        crashed = watch.wait_until(lambda: turns(role="orchestrator", body="CRASH while building"), "the crash did not start")[0]["agent"]
        screen.expect(f"  {crashed} stopped before finishing.")
        assert not watch.alive(int((fixture.notes / "orphan").read_text())), "the crashed turn left a process behind"

        screen.type("DECLINE this first\r")
        screen.expect("  Taken over by")
        declined = (fixture.notes / "declined").read_text()
        takers = [entry["agent"] for entry in turns(role="orchestrator", body="DECLINE this first")]
        assert len(takers) == 2 and takers[0] == declined != takers[1], takers

        screen.type("LARGE project\r")
        screen.expect("  The spec needs approval first")
        manager, = turns(role="manager")
        assert manager["provider"] == "codex" and manager["model"] == "gpt-fixture"
        assert 'sandbox_mode="workspace-write"' in manager["args"] and 'approval_policy="on-request"' in manager["args"]

        # Nothing was repeated, the stuck turns still run, and agents see no private text.
        time.sleep(1)
        assert len(turns(agent=crashed)) == 1 and len(turns(agent=stuck["agent"])) == 1
        busy = [entry["pid"] for entry in fixture.launches() if entry["body"].startswith("HANG") and entry["role"] != "dispatcher"]
        assert len(busy) == 2 and all(watch.alive(pid) for pid in busy)
        _, dashboard = watch.get(port, "/dashboard?limit=100")
        assert SECRET not in dashboard, dashboard
        rows = {row["id"]: row for row in observer.call("list_responsibilities")["result"]}
        assert SECRET not in json.dumps(rows) and rows[stuck["agent"]]["online"] and rows[stuck["agent"]]["status"] == "running", rows
        children = [int(pid) for pid in (fixture.notes / "children").read_text().split()]
        assert len(children) == 2 and all(watch.alive(pid) for pid in children)
        screen.type("\x04")
        assert host.wait(timeout=10) == 0
    watch.wait_until(lambda: not any(watch.alive(pid) for pid in busy + children), "a managed agent outlived the station", 5)
    fixture.assert_clean()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blood", default=shutil.which("blood") or str(Path.home() / ".blood/bin/blood"))
    args = parser.parse_args()
    watch.FAKE = FAKE
    with tempfile.TemporaryDirectory(prefix="bus-station-managed-spawn-") as folder:
        root = Path(folder).resolve()
        compiler = Path(args.blood).resolve()
        fixture = watch.Fixture(Path(__file__).resolve().parent.parent, compiler, root)
        binary = root / "station"
        subprocess.run(
            [compiler, "--db", root / "compiler-db", "--frozen", "build", "bus_station.main", "--dev", "-o", binary],
            cwd=fixture.source, check=True, timeout=180,
        )
        verify(binary, fixture)
    print("Managed agents were spawned, resumed, returned, isolated on failure and reaped on exit.")


if __name__ == "__main__":
    main()
