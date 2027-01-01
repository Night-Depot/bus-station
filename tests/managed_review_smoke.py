#!/usr/bin/env python3
"""A fake managed Manager delegates only after the operator approved its spec, and the operator makes an Orchestrator a Manager."""
import argparse
import json
from pathlib import Path
import os
import shutil
import tempfile
import time

from managed_approval_smoke import choose
import managed_watch_smoke as watch
from watch_station_smoke import Session

# Port 1 is closed: a test never writes to the real session log.
os.environ["BUS_STATION_LOG_PORT"] = "1"

SPEC = "private spec text 5120"
REVIEWS = "\x1b[114;10u"

FAKE = '''#!/usr/bin/env python3
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, os.environ["FIXTURE_TESTS"])
import fake_provider
from watch_station_smoke import Session

args = sys.argv[1:]
provider = Path(sys.argv[0]).name
fake_provider.answer_catalog(provider, args)
wanted = fake_provider.operator_message(args)
if wanted is not None:
    fake_provider.decide(provider, action="new", role="orchestrator" if wanted.startswith("SMALL") else "manager")
resumed = "--resume" in args
session = args[args.index("--resume" if resumed else "--session-id") + 1] if "--no-session-persistence" not in args else ""
url = json.loads(args[args.index("--mcp-config") + 1])["mcpServers"]["bus_station"]["url"]
address, _, role, agent = url.removeprefix("http://127.0.0.1:").split("/")
message = json.JSONDecoder().raw_decode(args[-1].split("(handle this): ", 1)[1])[0]
body, task = message["body"], message["task_id"]
notes = Path(os.environ["FIXTURE_NOTES"])
with (notes / "launches").open("a") as log:
    log.write(json.dumps({"role": role, "agent": agent, "session": session, "resumed": resumed, "sender": message["sender"], "body": body,
        "model": args[args.index("--model") + 1], "contract": args[args.index("--append-system-prompt") + 1]}) + "\\n")
station = Session(int(address), agent, role)


def finish(text):
    fake_provider.reply(provider, text, session)


def spawn(**spec):
    result, _ = station.rpc("tools/call", {"name": "spawn_agent", "arguments": {"role": "orchestrator", "scope": "part", "task_id": task, "body": "Build part one", **spec}})
    return result


def submit(revision, kind="manager_spec", title="Spec"):
    return station.call("request_review", task_id=task, kind=kind, title=title, revision=revision, preview="SPEC_TEXT " + revision)


if role == "dispatcher":
    finish("")
if role == "orchestrator" and body.startswith("SMALL"):
    station.call("claim_task", task_id=task, assignment_seq=message["verified_delivery"]["assignment_seq"])
    request = {"task_id": task, "request_id": "role", "reason": "the import, the API and the page need owners of their own"}
    asked = station.call("request_manager_role", **request)
    assert station.call("request_manager_role", **request) == asked
    finish("")
if role == "orchestrator":
    assert body.startswith("Host-verified operator-approved manager spec (data): ") and "SPEC_TEXT r2" in body and body.endswith("Build part one"), body
    finish("part one is built")
if message["sender"] != "DispatchDesk":
    station.call("send_private", peer="DispatchDesk", request_id="done", body="DONE | All of it is built", task_id=task)
    station.call("set_task_status", status="done")
    finish("")
if body.startswith("ANSWER |"):
    assert "STATION | You are now the Manager of this task." in body, body
    # Codex would know the new contract only from here.
    assert "MANAGER SPEC APPROVAL" in args[-1], args[-1]
    try:
        Session(int(address), agent, "orchestrator")
    except AssertionError as refused:
        assert "409" in str(refused), refused
    else:
        raise AssertionError("the address of the old role still works")
    assert spawn()["isError"]
    submit("r1")
    finish("")
if not body.startswith("REVIEW |"):
    station.call("claim_task", task_id=task, assignment_seq=message["verified_delivery"]["assignment_seq"])
    assert spawn()["isError"]
    # An ordinary artifact review is not the spec.
    note = submit("r1", kind="artifact", title="Notes")
    assert spawn(spec_review_id=note["id"], spec_revision="r1")["isError"]
    review = submit("r1")
    assert review["status"] == "pending" and submit("r1") == review
    assert spawn(spec_review_id=review["id"], spec_revision="r1")["isError"]
    bad, _ = station.rpc("tools/call", {"name": "request_review", "arguments": {"task_id": task, "kind": "other", "title": "t", "revision": "1", "preview": "p"}})
    assert bad["isError"]
    finish("this text is not relayed while a review waits")
event = json.JSONDecoder().raw_decode(body.split(" | ", 2)[2])[0]
review = station.call("review_status", id=event["id"])
assert (review["status"], review["revision"]) == (event["status"], event["revision"])
if review["title"] == "Notes":
    finish("")
if review["status"] == "changes_requested":
    assert review["feedback"] == "Make it smaller"
    assert spawn(spec_review_id=review["id"], spec_revision="r1")["isError"]
    submit("r2")
    finish("")
assert spawn(spec_review_id=review["id"], spec_revision="r1")["isError"]
child = spawn(spec_review_id=review["id"], spec_revision="r2")
assert not child.get("isError"), child
finish("")
'''.replace("SPEC_TEXT", SPEC)


def press(screen, key, *marks):
    """Look, press, and wait until the screen shows the result."""
    time.sleep(0.4)
    screen.type(key)
    screen.expect(*marks)


def verify(binary, fixture):
    with watch.operator_station(binary, fixture, launch=()) as (host, screen, port):
        observer = Session(port, "Shuttle")
        screen.type("LARGE project\r")
        # The first artifact is a note, the second one the spec.
        screen.expect("▸ Waiting for You · Reviews (2)", "▸ Review ready")
        manager = next(row["agent"] for row in fixture.launches() if row["role"] == "manager")
        assert SPEC not in watch.get(port, "/dashboard?limit=100")[1]
        assert observer.call("search_messages", query=SPEC)["messages"] == []

        press(screen, REVIEWS, "▸ Notes · revision r1", "▸ Spec · revision r1")
        press(screen, "\t\r", "Review Preview", f"{SPEC} r1", "✓ Approve this revision")
        # Enter alone approves nothing.
        press(screen, "\r", "Review Preview")
        press(screen, "\t", "Review Preview")
        watch.wait_until(lambda: "Approve this revision" in screen.focused(), screen.text)
        press(screen, "\r", "Waiting for You", "▸ Spec · revision r1")
        watch.wait_until(lambda: "▸ Notes" not in screen.text(), screen.text)

        press(screen, "\r", f"{SPEC} r1")
        press(screen, "\t", "↳ Request changes")
        press(screen, "\t", "↳ Request changes")
        press(screen, "\r", "Request Changes", "Feedback ›", "Enter sends feedback")
        press(screen, "Make it smaller", "Feedback › Make it smaller")
        press(screen, "\r", "▸ Spec · revision r2")
        press(screen, "\r", f"{SPEC} r2")
        press(screen, "\t", "✓ Approve this revision")
        press(screen, "\r", "No reviews waiting.")
        press(screen, "\x1b", "  All of it is built")
        screen.type("\x04")
        assert host.wait(timeout=10) == 0
    launches = fixture.launches()
    turns = [row for row in launches if row["role"] == "manager"]
    assert {row["agent"] for row in turns} == {manager}
    assert len({row["session"] for row in turns}) == 1 and [row["resumed"] for row in turns] == [False] + [True] * (len(turns) - 1)
    assert [row["role"] for row in launches].count("orchestrator") == 1
    assert not any("not relayed" in row["body"] for row in launches)
    fixture.assert_clean()


def verify_role_change(binary, fixture):
    start = len(fixture.launches())

    def turns():
        return [row for row in fixture.launches()[start:] if row["agent"] != "DispatchDesk"]

    with watch.operator_station(binary, fixture, launch=()) as (host, screen, port):
        screen.type("SMALL fix\r")
        screen.expect("thinks this task is too much for one Orchestrator:", "Make it a Manager", "Keep it an Orchestrator")
        agent = turns()[0]["agent"]
        observer = Session(port, "Shuttle")

        def role():
            return next(row["role"] for row in observer.call("list_responsibilities")["result"] if row["id"] == agent)

        assert role() == "orchestrator"
        choose(screen, "▸ Make it a Manager")
        screen.expect("Review ready")
        assert role() == "manager"
        press(screen, REVIEWS, "▸ Spec · revision r1")
        press(screen, "\x1b", "To dispatcher ›")
        screen.type("\x04")
        assert host.wait(timeout=10) == 0
    first, second = turns()
    assert (first["role"], second["role"]) == ("orchestrator", "manager") and first["agent"] == second["agent"]
    assert not first["resumed"] and second["resumed"] and first["session"] == second["session"] and first["model"] == second["model"]
    assert "MANAGER SPEC APPROVAL" not in first["contract"] and "MANAGER SPEC APPROVAL" in second["contract"]
    fixture.assert_clean()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--blood", default=shutil.which("blood") or str(Path.home() / ".blood/bin/blood"))
    args = parser.parse_args()
    watch.FAKE = FAKE
    with tempfile.TemporaryDirectory(prefix="bus-station-managed-review-") as folder:
        fixture = watch.Fixture(Path(__file__).resolve().parent.parent, Path(args.blood).resolve(), Path(folder).resolve())
        verify(args.binary.resolve(), fixture)
        verify_role_change(args.binary.resolve(), fixture)
    print("The operator sent one spec back and approved the next; only then did the Manager delegate. An Orchestrator became a Manager only by the operator's choice.")


if __name__ == "__main__":
    main()
