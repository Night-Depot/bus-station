#!/usr/bin/env python3
"""The operator decides the permission requests of a fake Codex agent."""
import argparse
import json
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import time

from managed_approval_smoke import choose
import managed_watch_smoke as watch
from watch_station_smoke import Session

# Port 1 is closed: a test never writes to the real session log.
os.environ["BUS_STATION_LOG_PORT"] = "1"

SECRET = "private-codex-input-5120"
NOTICE = "Codex approvals unavailable"

# It reads its arguments and runs a trusted hook as Codex does.
FAKE = '''#!/usr/bin/env python3
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import tomllib

sys.path.insert(0, os.environ["FIXTURE_TESTS"])
import fake_provider
from watch_station_smoke import Session

KEY = "/<session-flags>/config.toml:permission_request:0:0"
args = sys.argv[1:]
notes = Path(os.environ["FIXTURE_NOTES"])
provider = Path(sys.argv[0]).name


def note(**entry):
    with (notes / "launches").open("a") as log:
        log.write(json.dumps({"pid": os.getpid(), **entry}) + "\\n")


def settings():
    """Every -c value is TOML, or plain text if it is not."""
    found = {}
    for flag, value in zip(args, args[1:]):
        if flag == "-c":
            name, _, text = value.partition("=")
            found[name] = tomllib.loads("value = " + text)["value"]
    return found


def digest(groups):
    return "sha256:" + hashlib.sha256(json.dumps(groups, sort_keys=True).encode()).hexdigest()


if provider == "codex" and args[0] == "app-server" and "-c" in args:
    note(role="app-server", args=args)
    assert args[:3] == ["app-server", "--listen", "stdio://"], args
    own = settings()["hooks.PermissionRequest"]
    methods = []
    for line in sys.stdin:
        request = json.loads(line)
        methods.append(request["method"])
        if (notes / "silent").exists():
            continue
        if request["method"] == "hooks/list":
            assert methods == ["initialize", "initialized", "hooks/list"] and request["params"] == {"cwds": [os.getcwd()]}, request
            hook = {"eventName": "permissionRequest", "handlerType": "command", "trustStatus": "untrusted"}
            print(json.dumps({"id": request["id"], "result": {"data": [{"cwd": os.getcwd(), "warnings": [], "errors": [], "hooks": [
                hook | {"source": "user", "key": "/home/hooks.json:permission_request:0:0", "currentHash": "sha256:foreign"},
                hook | {"source": "sessionFlags", "key": KEY, "currentHash": digest(own)}]}]}}), flush=True)
        elif "id" in request:
            print(json.dumps({"id": request["id"], "result": {"userAgent": "fixture"}}), flush=True)
    sys.exit(0)

if "--input-format" in args or args[0] == "app-server":
    # The operator writes before the station knows the models.
    time.sleep(1)
fake_provider.answer_catalog(provider, args)
wanted = fake_provider.operator_message(args)
if wanted is not None:
    fake_provider.decide(provider, action="new", role="orchestrator")

assert provider == "codex" and args[0] == "exec" and "--ignore-user-config" in args and "dangerously" not in " ".join(args), args
config = settings()
assert config["sandbox_mode"] == "workspace-write" and config["approval_policy"] == "on-request", config
address, _, role, agent = config["mcp_servers.bus_station.url"].removeprefix("http://127.0.0.1:").split("/")
message = json.JSONDecoder().raw_decode(args[-1].split("(handle this): ", 1)[1])[0]
body, task = message["body"], message["task_id"]
token = os.environ.get("BUS_STATION_APPROVAL_TOKEN")
groups = config.get("hooks.PermissionRequest")
note(role=role, body=body, args=args, token=token, hook=groups is not None)
assert token is None or token not in " ".join(args)


def start(tool, tool_input):
    """The hook as Codex runs it: the user's shell, a session of its own, JSON on stdin."""
    assert config["hooks.state"] == {KEY: {"trusted_hash": digest(groups)}}, config["hooks.state"]
    (group,), = groups,
    assert tool in group["matcher"].split("|")
    (hook,), = group["hooks"],
    assert hook["type"] == "command" and hook["timeout"] == 3900
    child = subprocess.Popen([os.environ["FIXTURE_SHELL"], "-c", hook["command"]], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, start_new_session=True)
    child.stdin.write(json.dumps({"session_id": "s", "turn_id": "t", "transcript_path": None, "cwd": os.getcwd(), "hook_event_name": "PermissionRequest",
        "model": "gpt-fixture", "permission_mode": "default", "tool_name": tool, "tool_input": tool_input}))
    child.stdin.close()
    child.stdin = None
    return child


def ask(name, tool="Bash"):
    child = start(tool, {"command": name + " SECRET", "description": "because of " + name})
    out, error = child.communicate()
    note(asked=name, code=child.returncode, out=out, error=error)


if groups is None:
    fake_provider.reply(provider, "Codex refused by itself")
if message["verified_delivery"]:
    station = Session(int(address), agent, role)
    station.call("claim_task", task_id=task, assignment_seq=message["verified_delivery"]["assignment_seq"])
if body.startswith("REQUEST | Your turn ended"):
    (notes / "reminded").touch()
    fake_provider.reply(provider, "reminded")
if body.startswith("LEAVE"):
    # The turn ends although its hook still waits.
    if os.fork() == 0:
        os.setsid()
        os.close(1)
        ask("leave")
        os._exit(0)
    while not (notes / "leave").exists():
        time.sleep(0.05)
    fake_provider.reply(provider, "left")
if body.startswith("WAIT"):
    if os.fork() == 0:
        os.setsid()
        os.close(1)
        ask("wait")
        os._exit(0)
    time.sleep(300)
ask("first")
ask("second", "apply_patch")
ask("permissions", "request_permissions")
dropped = start("Bash", {"command": "dropped SECRET"})
while not (notes / "drop").exists():
    time.sleep(0.05)
os.killpg(dropped.pid, signal.SIGKILL)
dropped.wait()
while not (notes / "finish").exists():
    time.sleep(0.05)
fake_provider.reply(provider, "All requests were decided")
'''.replace("SECRET", SECRET)


def decision(entry):
    assert entry["code"] == 0 and entry["error"] == "", entry
    output = json.loads(entry["out"])["hookSpecificOutput"]
    assert output["hookEventName"] == "PermissionRequest", output
    return output["decision"]


def verify(binary, fixture, shell):
    start = len(fixture.launches())
    fixture.env["FIXTURE_SHELL"] = shell
    for name in ("leave", "drop", "finish"):
        (fixture.notes / name).unlink(missing_ok=True)

    def entries(key, value=None):
        return [entry for entry in fixture.launches()[start:] if key in entry and value in (None, entry[key])]

    def asked(name):
        return watch.wait_until(lambda: entries("asked", name), f"the hook did not end: {name}")[0]

    with watch.operator_station(binary, fixture, launch=()) as (host, screen, port):
        observer = Session(port, "Shuttle")
        screen.type("BUILD it\r")
        screen.expect("Approval needed", "· Bash")
        screen.type("\x1b[112;10u")
        screen.expect("Approval needed", "Bash", f"command: first {SECRET}", "description: because of first", "cwd: ")
        command_rows = "".join(line.split("│ ", 1)[1] for line in screen.text().splitlines() if "│ " in line)
        assert f"cwd: {fixture.source}" in command_rows
        assert NOTICE not in screen.text()
        lookup, = entries("role", "app-server")
        watch.wait_until(lambda: not watch.alive(lookup["pid"]), "the app-server outlived its answer")
        token = entries("role", "orchestrator")[0]["token"]
        assert token

        def assert_private():
            public = watch.get(port, "/dashboard?limit=100")[1] + watch.get(port, "/events/worker/Shuttle")[1]
            for name in ("search_messages", "list_agents", "list_responsibilities"):
                public += json.dumps(observer.call(name))
            assert SECRET not in public and token not in public and token not in screen.text()
            commands = subprocess.run(["ps", "-axo", "command"], capture_output=True, text=True, check=True).stdout
            assert not any(token in line for line in commands.splitlines() if " exec " in line), "the token is an argument of Codex"

        assert_private()
        assert not entries("asked")
        choose(screen, "▸ Allow once")
        assert decision(asked("first")) == {"behavior": "allow"}
        screen.expect("apply_patch", f"command: second {SECRET}")
        choose(screen, "▸ Deny")
        denied = decision(asked("second"))
        assert denied["behavior"] == "deny" and "operator declined" in denied["message"], denied

        # A permission for the whole turn never becomes a card.
        denied = decision(asked("permissions"))
        assert denied["behavior"] == "deny" and "whole turn" in denied["message"], denied
        screen.expect(f"command: dropped {SECRET}")
        assert "request_permissions" not in screen.text()
        (fixture.notes / "drop").touch()
        watch.wait_until(lambda: f"command: dropped {SECRET}" not in screen.text(), "a card outlived its hook")
        (fixture.notes / "finish").touch()
        screen.expect("All requests were decided")

        # A turn that ends takes its open request with it.
        (fixture.notes / "reminded").unlink(missing_ok=True)
        screen.type("LEAVE a request behind\r")
        screen.expect("Approval needed", "· Bash")
        screen.type("\x1b[112;10u")
        screen.expect(f"command: leave {SECRET}")
        (fixture.notes / "leave").touch()
        watch.wait_until(lambda: f"command: leave {SECRET}" not in screen.text(), "a card outlived its turn")
        assert decision(asked("leave"))["behavior"] == "deny"
        watch.wait_until((fixture.notes / "reminded").exists, "nobody told the agent that its request was closed")
        assert_private()

        # Nobody answers this one before the station stops.
        screen.type("WAIT for an answer\r")
        screen.expect("Approval needed", "· Bash")
        screen.type("\x1b[112;10u")
        screen.expect(f"command: wait {SECRET}")
        assert not entries("asked", "wait")
        screen.type("\x04")
        assert host.wait(timeout=10) == 0
    stopped = asked("wait")
    if stopped["code"] == 0:
        assert decision(stopped)["behavior"] == "deny"
    else:
        assert stopped["code"] == 2 and stopped["out"] == "" and stopped["error"].strip(), stopped
    assert len(entries("role", "app-server")) == 1, "the hook is looked up once"
    fixture.assert_clean()


def verify_silent(binary, fixture):
    """Without an answer Codex gets no hook, refuses by itself, and the operator is told."""
    (fixture.notes / "silent").touch()
    for launch, build in ((), ""), (("--watch",), "Station 1 active"):
        start = len(fixture.launches())
        with watch.operator_station(binary, fixture, launch=launch) as (host, screen, port):
            screen.expect(build)
            assert NOTICE not in screen.text()
            began = time.monotonic()
            screen.type("BUILD without a hook\r")
            screen.expect("Codex refused by itself", NOTICE, build)
            assert time.monotonic() - began >= 4.5
            agent = next(row for row in fixture.launches()[start:] if row.get("role") == "orchestrator")
            assert not agent["hook"] and agent["token"] is None and "hooks" not in " ".join(agent["args"]), agent
            assert NOTICE not in watch.get(port, "/dashboard?limit=100")[1]
            screen.type("\x04")
    # A station that stops takes an unanswered lookup with it.
    start = len(fixture.launches())
    with watch.operator_station(binary, fixture, launch=()) as (host, screen, port):
        screen.type("BUILD and stop\r")
        lookup = watch.wait_until(lambda: [row for row in fixture.launches()[start:] if row.get("role") == "app-server"], "no lookup")[0]
        screen.type("\x04")
        assert host.wait(timeout=10) == 0
    watch.wait_until(lambda: not watch.alive(lookup["pid"]), "the app-server outlived the station", 5)
    assert not [row for row in fixture.launches()[start:] if row.get("role") == "orchestrator"]
    (fixture.notes / "silent").unlink()
    fixture.assert_clean()


def open_fixture(blood, folder, fake=FAKE):
    watch.FAKE = fake
    fixture = watch.Fixture(Path(__file__).resolve().parent.parent, Path(blood).resolve(), Path(folder).resolve())
    fixture.models.write_text(json.dumps({"dispatcher": None, "manager": None, "orchestrator": {"provider": "codex", "id": "gpt-fixture"}}))
    # The hook ignores the operator's curl settings and proxies.
    Path(fixture.env["HOME"], ".curlrc").write_text("fail-early\nproxy = http://127.0.0.1:1\n")
    fixture.env |= {"http_proxy": "http://127.0.0.1:1", "ALL_PROXY": "http://127.0.0.1:1", "FIXTURE_SHELL": "/bin/sh"}
    # macOS checks a new program at its first start, which can outlast the 5 s that a CLI has to answer.
    for name in ("claude", "codex"):
        subprocess.run([shutil.which(name, path=fixture.env["PATH"]), "app-server"], env=fixture.env, stdin=subprocess.DEVNULL, capture_output=True)
    return fixture


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--blood", default=shutil.which("blood") or str(Path.home() / ".blood/bin/blood"))
    args = parser.parse_args()
    binary = args.binary.resolve()
    with tempfile.TemporaryDirectory(prefix="bus-station-codex-approval-") as folder:
        fixture = open_fixture(args.blood, folder)
        for shell in ("/bin/sh", "/bin/zsh"):
            if Path(shell).exists():
                verify(binary, fixture, shell)
        verify_silent(binary, fixture)
    print("The operator allowed one Codex request and denied one; every other request ended as a denial.")


if __name__ == "__main__":
    main()
