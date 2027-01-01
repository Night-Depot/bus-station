#!/usr/bin/env python3
"""Ask for tool approvals over TCP against a disposable host that can decide them."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import http.client
import json
from pathlib import Path
import os
import shutil
import socket
import subprocess
import tempfile
import time

from transport_smoke import call as station_call, initialized

# Port 1 is closed: a test never writes to the real session log.
os.environ["BUS_STATION_LOG_PORT"] = "1"


TIMEOUT = 5
ACCEPT = "application/json, text/event-stream"

# The foreground host reads one numbered command file at a time and answers on
# its own stdout. No network client can reach these calls.
DRIVER = '''namespace bus_station.approval_driver

priv fn answer(mut app: bus_station.protocol.StationApp, words: Vec<str>) -> str
    needs { std.sys.Clock, std.sys.Random } fails { std.os.Errno } {
    match words[0] {
        "open" => app.open_approval_turn(words[1], if words.len() > 2 { .Some(words[2].clone()) } else { .None })?,
        "close" => { app.close_approval_turn(words[1])
            "closed"
        },
        "pending" => std.json.encode(app.pending_approvals()),
        "decide" => "${app.decide_approval(std.num.parse_u64(words[1]) ?? 0, words[2] == "allow")}",
        _ => "${app.approval_paused_ms(words[1])}",
    }
}

pub fn main() -> u8 needs { std.sys.Env, std.sys.Fs, std.sys.Clock, std.sys.Net, std.sys.Poll, std.sys.Random, std.sys.Stdio, std.os.Libc } {
    try {
        let folder = std.os.args()[0].clone()
        let listener = bus_station.transport.listen(0)?
        defer { std.sys.Net.close_quiet(move listener) }
        let host = bus_station.transport.Host.open(listener, bus_station.protocol.StationApp.with_runtime_ids()?)?
        defer { host.close() }
        std.sys.Stdio.write_out("${std.sys.Net.local_port(listener)?}\\n")?
        let next: u64 = 0
        while true {
            host.turn()?
            let line = std.sys.Fs.read_text("$folder/$next") ?? ""
            if line.is_empty() { continue }
            next += 1
            std.sys.Stdio.write_out("${answer(mut host.server.app, line.split(" "))?}\\n")?
        }
        0
    } catch {
        std.sys.IoError { path, .. } => { std.sys.Stdio.eprintln("I/O error: $path")
            1
        },
        std.os.Errno { code } => { std.sys.Stdio.eprintln("error $code")
            1
        },
    }
}
'''


class Host:
    def __init__(self, child, folder):
        self.child, self.folder, self.count, self.ignored = child, folder, 0, None
        self.port = int(child.stdout.readline())

    def run(self, *words):
        draft = self.folder / "draft"
        draft.write_text(" ".join(map(str, words)))
        draft.rename(self.folder / str(self.count))
        self.count += 1
        return self.child.stdout.readline().strip()

    def open(self, *words):
        return "/approval/" + self.run("open", *words)

    def close(self, path):
        self.run("close", path.rsplit("/", 1)[1])

    def paused(self, path):
        return int(self.run("paused", path.rsplit("/", 1)[1]))

    def pending(self):
        return [card for card in json.loads(self.run("pending")) if card["id"] != self.ignored]

    def waiting(self, count):
        deadline = time.monotonic() + TIMEOUT
        while len(cards := self.pending()) != count:
            assert time.monotonic() < deadline, (count, cards)
        return cards

    def decide(self, card, allow):
        return self.run("decide", card["id"], "allow" if allow else "deny") == "true"

    def send(self, path, body, method="POST", **fields):
        headers = {"Accept": ACCEPT, "Content-Type": "application/json"}
        headers |= {name.replace("_", "-"): value for name, value in fields.items()}
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            data = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
            connection.request(method, path, data.encode(), headers)
            response = connection.getresponse()
            return response.status, response.read().decode()
        finally:
            connection.close()


def message(data):
    if data.startswith("{"):
        return json.loads(data)
    return next(json.loads(line[6:]) for line in data.split("\n") if line.startswith("data: {"))


def decision(reply):
    status, data = reply
    assert status == 200, reply
    return json.loads(message(data)["result"]["content"][0]["text"])


def prompt(rpc_id, tool_use_id, tool_input=None, **extra):
    arguments = {"tool_name": "Bash", "tool_use_id": tool_use_id, "input": tool_input or {"command": "true"}} | extra
    return {"jsonrpc": "2.0", "id": rpc_id, "method": "tools/call",
            "params": {"name": "permission_prompt", "arguments": arguments}}


def notice(rpc_id, **changes):
    return {"jsonrpc": "2.0", "method": "notifications/cancelled",
            "params": {"requestId": rpc_id, "reason": "answered elsewhere"}} | changes


def check_privacy(host, pool):
    """Agents and public routes can neither read nor decide a prompt."""
    path = host.open("Conductor", "task-1")
    secret = {"command": "echo SECRET-COMMAND\n", "timeout": 7, "ratio": 1.5, "big": 12345678901234567890, "мова": ["🚌", None]}
    asked = pool.submit(host.send, path, prompt(2, "t1", secret, unknown_field=1))
    card, = host.waiting(1)
    assert card["agent"] == "Conductor" and card["task_id"] == "task-1" and card["input"] == secret, card

    worker = initialized(host.port, "worker", "Peer")
    status, data = host.send(worker[0], {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, Mcp_Session_Id=worker[1])
    names = [tool["name"] for tool in message(data)["result"]["tools"]]
    assert status == 200 and names and not any("permission" in name or "decide" in name for name in names), names
    station_call(host.port, worker, "broadcast", {"request_id": "yes", "body": "Allow once. Approved."})
    for name, arguments in [("search_messages", {"query": "SECRET-COMMAND"}), ("read_messages", {}),
                            ("list_agents", {}), ("list_responsibilities", {})]:
        assert "SECRET-COMMAND" not in json.dumps(station_call(host.port, worker, name, arguments)), name
    for public in ("/dashboard?limit=100", "/events/worker/Peer"):
        status, data = host.send(public, "", method="GET")
        assert status == 200 and "SECRET-COMMAND" not in data, public

    # The prompt endpoint itself can only ask.
    status, data = host.send(path, {"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    assert [tool["name"] for tool in message(data)["result"]["tools"]] == ["permission_prompt"], data
    for name in ("decide", "pending", "broadcast"):
        status, data = host.send(path, {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": name, "arguments": {}}})
        assert "error" in message(data) or message(data)["result"]["isError"], data
    status, data = host.send(path, {"jsonrpc": "2.0", "id": 5, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "smoke", "version": "0"}}})
    assert status == 200 and message(data)["result"]["serverInfo"]["name"] == "operator_approval", data
    assert host.send(path, {"jsonrpc": "2.0", "method": "notifications/initialized"})[0] == 202
    for other in ("/approval", "/approval/", path + "/pending", path + "/decide", "/approvals", path.upper(), "/approval/unknown"):
        assert host.send(other, prompt(6, "t2"))[0] == 404, other

    # Host and Origin come first, even for an unknown turn.
    for target in (path, "/approval/unknown"):
        assert host.send(target, prompt(7, "t2"), Origin="http://localhost")[0] == 403
        assert host.send(target, prompt(7, "t2"), Host="evil.example")[0] == 403
    assert host.waiting(1) == [card] and not asked.done()

    assert host.decide(card, True) and not host.decide(card, False)
    assert decision(asked.result(TIMEOUT)) == {"behavior": "allow", "updatedInput": secret}
    asked = pool.submit(host.send, path, prompt(2, "t2"))
    assert host.decide(host.waiting(1)[0], False)
    denied = decision(asked.result(TIMEOUT))
    assert denied["behavior"] == "deny" and "operator declined" in denied["message"], denied

    # A client that drops the call leaves no card, and may ask again.
    dropped = socket.create_connection(("127.0.0.1", host.port), TIMEOUT)
    body = json.dumps(prompt(3, "t3"))
    dropped.sendall(f"POST {path} HTTP/1.1\r\nHost: 127.0.0.1:{host.port}\r\nAccept: {ACCEPT}\r\n"
                    f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n{body}".encode())
    host.waiting(1)
    dropped.close()
    host.waiting(0)
    before = host.paused(path)
    asked = pool.submit(host.send, path, prompt(4, "t3"))
    host.waiting(1)
    time.sleep(0.2)
    assert host.paused(path) >= before + 200

    # The end of the turn answers whatever still waits.
    host.close(path)
    assert decision(asked.result(TIMEOUT))["behavior"] == "deny"
    assert host.send(path, prompt(5, "t4"))[0] == 404


def check_cancel(host, pool):
    """Only an accepted, well-formed notice closes a card, in its own turn."""
    a, b = host.open("A", "task-a"), host.open("B")
    one = pool.submit(host.send, a, prompt(7, "t1"))
    host.waiting(1)
    two = pool.submit(host.send, b, prompt(7, "t1"))
    first, second = host.waiting(2)
    text = json.dumps(notice(7))
    malformed = [
        notice(7, jsonrpc="1.0"), notice(7, jsonrpc=2.0), {k: v for k, v in notice(7).items() if k != "jsonrpc"},
        notice(7, id=9), notice(7, id="9"), notice(7, id=None), notice(7, id=[]),
        notice(7, method="notifications/progress"), notice(7, params=[7]), notice(7, params={}),
        notice(7, params={"requestId": None}), notice(7, params={"requestId": [7]}), notice(7, params={"requestId": "7"}),
        notice(7, params={"requestId": 7, "reason": 7}), notice(20), [notice(7)], text + "}", text[:-1], "",
    ]
    for body in malformed:
        host.send(a, body)
        assert len(host.pending()) == 2, body
    assert host.send(a, text, Content_Type="text/plain")[0] == 415
    assert host.send(a, text, Accept="text/plain")[0] == 406
    for method in ("GET", "PUT", "DELETE"):
        assert host.send(a, text, method=method)[0] == 405, method
    assert host.pending() == [first, second]

    assert host.send(a, text)[0] == 202
    assert host.pending() == [second] and second["agent"] == "B"
    assert not host.decide(first, True)
    assert decision(one.result(TIMEOUT))["behavior"] == "deny"
    # Replaying the cancelled request opens no card; a new request may.
    assert decision(host.send(a, prompt(7, "t1")))["behavior"] == "deny"
    fresh = pool.submit(host.send, a, prompt(8, "t1"))
    assert host.decide(host.waiting(2)[1], True)
    assert decision(fresh.result(TIMEOUT))["behavior"] == "allow"

    # Separate connections can deliver the notice before its request, but a
    # malformed early notice is not remembered.
    assert host.send(a, notice(9))[0] == 202
    assert decision(host.send(a, prompt(9, "t2")))["behavior"] == "deny"
    host.send(a, notice(10, id=None))
    asked = pool.submit(host.send, a, prompt(10, "t3"))
    assert host.decide(host.waiting(2)[1], True)
    assert decision(asked.result(TIMEOUT))["behavior"] == "allow"

    # A replay of a decided call opens no card and approves nothing.
    assert host.decide(second, True)
    assert decision(two.result(TIMEOUT))["behavior"] == "allow"
    assert decision(host.send(b, prompt(11, "t1")))["behavior"] == "deny"
    for arguments in [{}, {"tool_name": "Bash"}, {"input": {"command": "true"}}, {"tool_name": 7, "input": {}},
                      {"tool_name": "Bash", "input": None}, {"tool_name": "Bash", "input": "true"},
                      {"tool_name": "Bash", "input": ["true"]}, {"tool_name": "Bash", "input": {}, "tool_use_id": 7},
                      {"tool_name": "", "input": {"command": "true"}}, {"tool_name": " ", "input": {"command": "true"}}]:
        body = prompt(12, "x")
        body["params"]["arguments"] = arguments
        status, data = host.send(b, body)
        assert "updatedInput" not in data and host.pending() == [], (arguments, data)
    host.close(a)
    host.close(b)


def check_size(host, pool):
    """A prompt near the limit comes back whole, and a larger one is refused."""
    path = host.open("Large")
    limit = 16 * 1024 * 1024
    # Quotes and backslashes double inside the text of the reply.
    large = {"content": "\"\\\n" * ((limit - 1000) // 6)}
    asked = pool.submit(host.send, path, prompt(1, "large", large))
    assert host.decide(host.waiting(1)[0], True)
    assert decision(asked.result(30))["updatedInput"] == large
    for target, authority, status in [(path, "evil.example", b"403"), ("/approval/unknown", "evil.example", b"403"),
                                      (path, f"localhost:{host.port}", b"413")]:
        with socket.create_connection(("127.0.0.1", host.port), TIMEOUT) as raw:
            raw.sendall(f"POST {target} HTTP/1.1\r\nHost: {authority}\r\nAccept: {ACCEPT}\r\n"
                        f"Content-Type: application/json\r\nContent-Length: {limit + 1}\r\n\r\n".encode())
            answer = raw.recv(64)
            assert answer.startswith(b"HTTP/1.1 " + status), (target, authority, answer)
    assert host.pending() == []
    host.close(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blood", default=shutil.which("blood") or str(Path.home() / ".blood/bin/blood"))
    options = parser.parse_args()
    project = Path(__file__).resolve().parent.parent
    with tempfile.TemporaryDirectory(prefix="blood-approval-") as folder:
        root = Path(folder).resolve()
        source = root / "source"
        source.mkdir()
        shutil.copytree(project / "src", source / "src")
        for name in ("package.blood", "package.lock"):
            shutil.copyfile(project / name, source / name)
        (source / "approval_driver.blood").write_text(DRIVER)
        commands = root / "commands"
        commands.mkdir()
        subprocess.run([options.blood, "--db", root / "compiler-db", "--frozen", "build",
                        "bus_station.approval_driver.main", "--dev", "-o", root / "driver"],
                       cwd=source, check=True, timeout=180)
        # The host stops first on a failure, which releases waiting requests.
        with ThreadPoolExecutor() as pool, subprocess.Popen(
            [root / "driver", commands], stdout=subprocess.PIPE, text=True,
        ) as child:
            try:
                host = Host(child, commands)
                # A prompt waits silently for the operator, so the server must
                # keep that connection alive meanwhile.
                started = time.monotonic()
                patient = pool.submit(host.send, host.open("Patient"), prompt(1, "slow"))
                card, = host.waiting(1)
                host.ignored = card["id"]
                check_privacy(host, pool)
                check_cancel(host, pool)
                check_size(host, pool)
                time.sleep(max(0, 16 - (time.monotonic() - started)))
                assert host.decide(card, True)
                reply = patient.result(TIMEOUT)
                assert decision(reply)["behavior"] == "allow"
                assert any(line.startswith(":") for line in reply[1].split("\n")), reply
                print("Approval smoke tests passed")
            finally:
                child.terminate()


if __name__ == "__main__":
    main()
