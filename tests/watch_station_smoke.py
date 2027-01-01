#!/usr/bin/env python3
"""Verify that the resident live station survives a failed build and a replacement."""
import argparse
import http.client
import json
import os
from pathlib import Path
import selectors
import shutil
import subprocess
import tempfile
import time

# Port 1 is closed: a test never writes to the real session log.
os.environ["BUS_STATION_LOG_PORT"] = "1"


class Session:
    timeout = 7

    def __init__(self, port, identity, role="worker"):
        self.port = port
        self.path = f"/mcp/{role}/{identity}"
        self.headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        self.sequence = 0
        result, headers = self.rpc("initialize", {
            "protocolVersion": "2025-11-25",
            "clientInfo": {"name": "watch-smoke", "version": "1"},
            "capabilities": {},
        })
        self.headers["Mcp-Session-Id"] = headers["mcp-session-id"]
        self.headers["Mcp-Protocol-Version"] = result["protocolVersion"]
        self.exchange({"jsonrpc": "2.0", "method": "notifications/initialized"}, 202)

    def exchange(self, message, status=200):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=self.timeout)
        try:
            connection.request("POST", self.path, json.dumps(message), self.headers)
            reply = connection.getresponse()
            content = reply.read().decode()
            assert reply.status == status, (reply.status, content)
            headers = {key.lower(): value for key, value in reply.getheaders()}
            if not content:
                return None, headers
            if headers.get("content-type", "").startswith("text/event-stream"):
                content = next(line[5:].strip() for line in content.splitlines() if line.startswith("data:"))
            return json.loads(content), headers
        finally:
            connection.close()

    def rpc(self, method, args):
        self.sequence += 1
        reply, headers = self.exchange({
            "jsonrpc": "2.0", "id": self.sequence, "method": method, "params": args,
        })
        assert reply["id"] == self.sequence and "error" not in reply, reply
        return reply["result"], headers

    def call(self, name, **args):
        result, _ = self.rpc("tools/call", {"name": name, "arguments": args})
        assert not result.get("isError"), result
        return result["structuredContent"]


def verify(project, binary, compiler):
    with tempfile.TemporaryDirectory(prefix="bus-station-watch-live-") as scratch:
        fixture = Path(scratch)
        shutil.copytree(project / "src", fixture / "src")
        for name in ("package.blood", "package.lock"):
            shutil.copyfile(project / name, fixture / name)
        board = fixture / "src/dashboard/board.blood"
        original = board.read_text()
        env = os.environ | {"BLOOD_EXE": str(compiler)}
        with subprocess.Popen(
            [str(binary), "--watch", "--port", "0"],
            cwd=fixture, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        ) as host, selectors.DefaultSelector() as events:
            output = bytearray()
            events.register(host.stdout, selectors.EVENT_READ)

            def expect(mark, start=0):
                deadline = time.monotonic() + 90
                while mark not in output[start:]:
                    if time.monotonic() >= deadline:
                        raise AssertionError((mark, output.decode()))
                    for key, _ in events.select(0.25):
                        page = os.read(key.fd, 16384)
                        if not page:
                            host.wait(timeout=5)
                            raise AssertionError((output.decode(), host.stderr.read().decode()))
                        output.extend(page)

            try:
                expect(b"Bus Station listening on http://127.0.0.1:")
                banner = output.splitlines()[0]
                port = int(banner.rsplit(b":", 1)[1])
                sender = Session(port, "Express")
                receiver = Session(port, "Shuttle")
                sender_session = sender.headers["Mcp-Session-Id"]
                receiver_session = receiver.headers["Mcp-Session-Id"]
                original_pid = host.pid
                first = sender.call("broadcast", request_id="initial", body="first announcement")
                receiver.call("ack_messages", seq=first["seq"])
                later = sender.call("broadcast", request_id="unread", body="still unread")
                lease = sender.call("reserve_file", path="fixture.txt", ttl=120)
                expect(b": still unread")
                expect("  fixture.txt  ← Express  • gen 1".encode())

                def confirm_resident_state():
                    assert host.poll() is None and host.pid == original_pid
                    assert sender.headers["Mcp-Session-Id"] == sender_session
                    assert receiver.headers["Mcp-Session-Id"] == receiver_session
                    replay = sender.call("broadcast", request_id="initial", body="first announcement")
                    assert replay == first
                    unread = receiver.call("read_messages")
                    assert unread["cursor"] == first["seq"]
                    assert unread["messages"] == [later]
                    owned = sender.call("list_reservations")["result"]
                    assert owned == [lease], owned

                start = len(output)
                board.write_text(original.replace("Bus Station  /  Live Board", "Bus Station revised"))
                expect(b"Bus Station revised", start)
                confirm_resident_state()

                start = len(output)
                board.write_text(original + "\ninvalid syntax (\n")
                expect(b"Station build failed", start)
                failure = output[start:].index(b"Station build failed") + start
                expect(b"Bus Station revised", failure)
                confirm_resident_state()

                start = len(output)
                board.write_text(original.replace("Bus Station  /  Live Board", "Bus Station repaired"))
                expect(b"Bus Station repaired", start)
                confirm_resident_state()
                assert not any(path.suffix in {".db", ".sqlite", ".sqlite3"} for path in fixture.iterdir())
            finally:
                if host.poll() is None:
                    host.terminate()
                host.wait(timeout=7)
    print("Resident watch preserved MCP sessions, history, ACK cursor, and live lease through rebuild and recovery.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("--blood", default=shutil.which("blood") or str(Path.home() / ".blood/bin/blood"))
    args = parser.parse_args()
    verify(Path(__file__).resolve().parent.parent, Path(args.binary).resolve(), Path(args.blood).resolve())
