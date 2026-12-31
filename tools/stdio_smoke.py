#!/usr/bin/env python3
"""Exercise the native newline-delimited MCP transport with disposable pipes."""

import argparse
import json
import os
import selectors
import subprocess
import time

# Port 1 is closed: a test never writes to the real session log.
os.environ["BUS_STATION_LOG_PORT"] = "1"


def run_checks(command):
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            def send(method, params, request_id=None):
                message = {"jsonrpc": "2.0", "method": method, "params": params}
                if request_id is not None:
                    message["id"] = request_id
                proc.stdin.write(json.dumps(message).encode() + b"\n")
                proc.stdin.flush()

            output = bytearray()
            with selectors.DefaultSelector() as selector:
                selector.register(proc.stdout, selectors.EVENT_READ)

                def read():
                    deadline = time.monotonic() + 5
                    while b"\n" not in output:
                        assert selector.select(max(0, deadline - time.monotonic())), output
                        chunk = proc.stdout.read1(32768)
                        assert chunk, (proc.poll(), output)
                        output.extend(chunk)
                    end = output.index(b"\n")
                    response = json.loads(output[:end])
                    del output[:end + 1]
                    return response

                send("initialize", {
                    "protocolVersion": "2025-06-18", "capabilities": {},
                    "clientInfo": {"name": "stdio-smoke", "version": "0.1"},
                }, 1)
                assert read()["result"]["serverInfo"]["name"] == "bus-station"
                send("notifications/initialized", {})
                send("tools/list", {}, 2)
                assert "broadcast" in {tool["name"] for tool in read()["result"]["tools"]}
                send("tools/call", {"name": "wait_messages", "arguments": {"timeout_ms": 500}}, 3)
                send("tools/call", {"name": "broadcast", "arguments": {
                    "request_id": "stdio-smoke", "body": "Wake the pending reader",
                }}, 4)
                responses = [read(), read()]
                values = {response["id"]: response["result"]["structuredContent"] for response in responses}
                assert values[3]["messages"] == [values[4]] and not values[3]["timed_out"], values
            proc.stdin.close()
            assert proc.wait(timeout=5) == 0
        finally:
            if proc.poll() is None:
                proc.terminate()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    options = parser.parse_args()
    if not options.command:
        parser.error("supply the compiled binary and its arguments")
    run_checks(options.command)
    print("Native stdio MCP smoke tests passed")


if __name__ == "__main__":
    main()
