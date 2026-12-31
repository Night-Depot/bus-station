#!/usr/bin/env python3
"""Exercise connect --start: detached start, reuse, occupied ports and start races."""
import argparse
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import tempfile
import time
from urllib.request import ProxyHandler, build_opener

# Port 1 is closed: a test never writes to the real session log.
os.environ["BUS_STATION_LOG_PORT"] = "1"


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def stop(pid):
    os.kill(pid, signal.SIGTERM)
    deadline = time.monotonic() + 5
    while alive(pid):
        assert time.monotonic() < deadline, f"station {pid} did not stop"
        time.sleep(0.05)


def verify(portable_binary):
    binary = Path(portable_binary).resolve()
    with tempfile.TemporaryDirectory(prefix="bus-station-autostart-") as directory:
        home, work = Path(directory, "home"), Path(directory, "work")
        home.mkdir()
        work.mkdir()
        env = {**os.environ, "HOME": str(home), "TMPDIR": str(home)}

        def launch(port, **options):
            return subprocess.Popen(
                [binary, "connect", "--start", "--port", str(port)],
                cwd=work, env=env, text=True, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, **options,
            )

        def connect(port, **options):
            # communicate() also waits for EOF, so a station holding either pipe times out here.
            with launch(port, **options) as client:
                try:
                    out, err = client.communicate(timeout=20)
                except subprocess.TimeoutExpired:
                    client.kill()
                    raise
                return client.returncode, out, err

        def servers(port):
            rows = subprocess.run(["ps", "-axo", "pid=,args="], capture_output=True, text=True, check=True).stdout
            suffix = f"{binary} serve --no-dashboard --port {port}"
            return [int(row.split(None, 1)[0]) for row in rows.splitlines() if row.rstrip().endswith(suffix)]

        def station_id(port, identity):
            url = f"http://127.0.0.1:{port}/events/worker/{identity}"
            with build_opener(ProxyHandler({})).open(url, timeout=5) as reply:
                return json.load(reply)["station_id"]

        # Start, then reuse the same detached station.
        port = free_port()
        inherited, held = os.pipe()
        code, out, err = connect(port, pass_fds=[held])
        os.close(held)
        assert code == 0, err
        first = json.loads(out)
        pid = first["started_station_pid"]
        assert isinstance(pid, int) and pid > 0, first
        try:
            assert f"PID {pid}" in err and "Started manual" not in out
            assert servers(port) == [pid]
            assert os.getsid(pid) == pid
            os.set_blocking(inherited, False)
            assert os.read(inherited, 1) == b"", "station pinned an unrelated inherited descriptor"
            instance = station_id(port, first["identity"])
            code, out, err = connect(port)
            assert code == 0, err
            second = json.loads(out)
            assert second["started_station_pid"] is None and "Started" not in err
            assert second["identity"] != first["identity"]
            assert station_id(port, second["identity"]) == instance
            assert servers(port) == [pid]
        finally:
            os.close(inherited)
            stop(pid)

        # A foreign listener is neither replaced nor followed by a spawn.
        with socket.socket() as foreign:
            foreign.bind(("127.0.0.1", 0))
            foreign.listen()
            port = foreign.getsockname()[1]
            code, out, err = connect(port)
            assert code != 0 and out == "" and "Started" not in err and err, (code, out, err)
            assert servers(port) == []

        # A port that is bound without listening cannot be used or answered.
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            port = taken.getsockname()[1]
            code, out, err = connect(port)
            assert code != 0 and out == "" and "Started" not in err and err, (code, out, err)
            assert servers(port) == []

        # Simultaneous starts agree on one station.
        port = free_port()
        clients = [launch(port) for _ in range(4)]
        results = [(*client.communicate(timeout=20), client.returncode) for client in clients]
        started = [json.loads(out)["started_station_pid"] for out, _, code in results if code == 0]
        winners = [pid for pid in started if pid is not None]
        try:
            assert len(started) == 4, results
            assert len(winners) == 1 and servers(port) == winners, (winners, servers(port))
            assert len({json.loads(out)["identity"] for out, _, _ in results}) == 4
        finally:
            for pid in winners:
                stop(pid)

        assert not list(home.iterdir()) and not list(work.iterdir())
    print("Autostart, reuse, occupied-port, start-race and RAM-only smoke passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    verify(parser.parse_args().binary)
