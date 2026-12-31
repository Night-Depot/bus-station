#!/usr/bin/env python3
"""Exercise the manual station via the built native CLI on an ephemeral port."""
import argparse
import json
from pathlib import Path
import os
import subprocess
import tempfile

# Port 1 is closed: a test never writes to the real session log.
os.environ["BUS_STATION_LOG_PORT"] = "1"


def verify(portable_binary):
    binary = Path(portable_binary).resolve()
    with tempfile.TemporaryDirectory(prefix="bus-station-cli-test-") as directory:
        with subprocess.Popen(
            [binary, "serve", "--port", "0", "--no-dashboard"],
            cwd=directory,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        ) as daemon:
            try:
                banner = daemon.stdout.readline()
                assert "127.0.0.1:" in banner, daemon.stderr.read()
                port = banner.split("127.0.0.1:", 1)[1].split()[0]

                def execute(*args, input=None):
                    result = subprocess.run(
                        [binary, *args, "--port", port],
                        cwd=directory,
                        text=True,
                        input=input,
                        capture_output=True,
                        timeout=12,
                    )
                    assert result.returncode == 0, (args, result.stdout, result.stderr)
                    return json.loads(result.stdout)

                alice = execute("connect")["identity"]
                bob = execute("connect")["identity"]
                assert (alice, bob) == ("Express", "Shuttle")
                body = "content read by agents"
                message = execute(
                    "call", "--agent", alice, "broadcast", "--args",
                    json.dumps({"request_id": "smoke", "body": body}),
                )
                notice = execute("watch", "--agent", bob)
                assert notice["messages"] == [{"seq": message["seq"], "sender": alice, "peer": None}]
                hook_input = json.dumps({"hook_event_name": "PostToolUse", "session_id": "hook-test"})
                hook = execute("hook", "--agent", bob, input=hook_input)
                assert alice in json.dumps(hook) and body not in json.dumps(hook)
                assert execute("hook", "--agent", bob, input=hook_input) == {}
                read = execute("call", "--agent", bob, "read_messages")
                assert read["messages"][0] == message
                execute("call", "--agent", bob, "ack_messages", "--args",
                        json.dumps({"seq": read["next_cursor"]}))
                result = execute("search", "--agent", bob, "--query", "content")
                assert result["messages"][0] == message
                assert execute("call", "--agent", bob, "read_messages")["messages"] == []
                assert len(execute("dashboard", "--json")["global_messages"]) == 1
                assert not list(Path(directory).iterdir())
            finally:
                daemon.terminate()
                daemon.wait(timeout=5)
    print("Manual connect, call, hook, watch, search, ACK, dashboard and RAM-only smoke passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    verify(parser.parse_args().binary)
