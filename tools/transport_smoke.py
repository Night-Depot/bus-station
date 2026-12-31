#!/usr/bin/env python3
"""Exercise the station over TCP without using an installed station or client."""

import argparse
import concurrent.futures
import http.client
import json
import os
import subprocess
import threading

# Port 1 is closed: a test never writes to the real session log.
os.environ["BUS_STATION_LOG_PORT"] = "1"


TIMEOUT = 5
PROTOCOL = "2025-06-18"


def request(port, method, path, payload=None, session=None, extra=None):
    fields = {"Accept": "application/json, text/event-stream"}
    if session:
        fields.update({"Mcp-Session-Id": session, "Mcp-Protocol-Version": PROTOCOL})
    if payload is not None:
        fields["Content-Type"] = "application/json"
    fields.update(extra or {})
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=TIMEOUT)
    try:
        connection.request(
            method, path, json.dumps(payload) if payload is not None else None, fields
        )
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read().decode()
    finally:
        connection.close()


def rpc(port, path, session, method, params=None, identity=1):
    payload = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if identity is not None:
        payload["id"] = identity
    return request(port, "POST", path, payload, session)


def initialized(port, role, agent):
    path = f"/mcp/{role}/{agent}"
    status, headers, data = rpc(
        port,
        path,
        None,
        "initialize",
        {"protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": {
            "name": "port-smoke", "version": "0.1",
        }},
    )
    assert status == 200, (status, data)
    assert json.loads(data)["result"]["protocolVersion"] == PROTOCOL, data
    session = {name.lower(): value for name, value in headers.items()}["mcp-session-id"]
    status, _, data = rpc(port, path, session, "notifications/initialized", identity=None)
    assert status == 202, (status, data)
    return path, session


def call(port, endpoint, name, arguments=None, identity=1):
    status, _, data = rpc(
        port, *endpoint, "tools/call", {"name": name, "arguments": arguments or {}}, identity
    )
    assert status == 200, (status, data)
    if data.startswith("event: ") or data.startswith("data: "):
        data = "\n".join(line[6:] for line in data.splitlines() if line.startswith("data: "))
    body = json.loads(data)["result"]
    assert not body.get("isError"), body
    return body["structuredContent"]


def run_checks(port):
    status, _, data = request(port, "GET", "/dashboard")
    assert status == 200 and not json.loads(data)["global_messages"], data
    status, _, _ = request(port, "GET", "/dashboard", extra={"Host": "foreign.test"})
    assert status == 403, status
    status, _, _ = request(port, "POST", "/join?role=worker", extra={"Origin": "null"})
    assert status == 403, status

    writer = initialized(port, "orchestrator", "SmokeWriter")
    reader = initialized(port, "worker", "SmokeReader")
    status, _, _ = rpc(port, writer[0], reader[1], "tools/list")
    assert status == 404, status

    sent = threading.Event()

    def wait():
        sent.set()
        return call(port, reader, "wait_messages", {"timeout_ms": 2000}, identity=2)

    with concurrent.futures.ThreadPoolExecutor() as executor:
        pending = executor.submit(wait)
        assert sent.wait(TIMEOUT)
        row = call(port, writer, "broadcast", {"request_id": "one", "body": "smoke"})
        replay = call(port, writer, "broadcast", {"request_id": "one", "body": "smoke"})
        assert row == replay
        result = pending.result(TIMEOUT)
    seq = row["seq"]
    assert result["messages"] == [row] and result["timed_out"] is False, result

    search = call(port, reader, "search_messages", {"query": "smoke"})
    assert search["messages"] == [row], search
    before = call(port, reader, "read_messages")
    assert before["cursor"] == 0 and before["messages"] == [row], before
    call(port, reader, "ack_messages", {"seq": seq})
    after = call(port, reader, "wait_messages", {"timeout_ms": 100})
    assert after["cursor"] == seq and after["timed_out"], after

    status, _, _ = request(port, "DELETE", reader[0], session=reader[1])
    assert status == 200
    status, _, _ = rpc(port, reader[0], reader[1], "tools/list")
    assert status == 404


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    options = parser.parse_args()
    if not options.command:
        parser.error("supply the compiled binary and its arguments")
    with subprocess.Popen(options.command, stdout=subprocess.PIPE, text=True) as child:
        try:
            banner = child.stdout.readline().strip()
            assert banner.startswith("Bus Station listening on http://127.0.0.1:"), banner
            port = int(banner.rsplit(":", 1)[1])
            run_checks(port)
            print("Loopback transport smoke tests passed")
        finally:
            child.terminate()


if __name__ == "__main__":
    main()
