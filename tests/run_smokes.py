#!/usr/bin/env python3
"""Run every smoke against one built binary, a few at a time, and sum them up."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

# Port 1 is closed: a test never writes to the real session log.
os.environ["BUS_STATION_LOG_PORT"] = "1"

PROJECT = Path(__file__).resolve().parent.parent
# What each smoke takes: the binary, the compiler, or a server command.
# The CI runs each group on a machine of its own; a new group also belongs in .github/workflows/platform.yml.
GROUPS = {
    "install": {
        "tests/source_map_smoke.py": "",
        "tests/install_smoke.py": "binary",
        "tests/get_smoke.py": "binary",
    },
    "station": {
        "tests/ordinary_station_smoke.py": "binary",
        "tests/autostart_smoke.py": "binary",
        "tests/manual_cli_smoke.py": "binary",
        "tools/transport_smoke.py": "binary serve --port 0 --no-dashboard",
        "tools/stdio_smoke.py": "binary stdio --agent SmokeAgent",
        "tools/guarded_smoke.py": "binary serve --port 0 --no-dashboard --integration-root",
    },
    "dashboard": {
        "tests/dashboard_smoke.py": "compiler",
        "tests/launch_menu_smoke.py": "compiler",
        "tests/lab_smoke.py": "binary",
    },
    "agents": {
        "tests/managed_approval_smoke.py": "binary compiler",
        "tests/codex_approval_smoke.py": "binary compiler",
        "tests/managed_spawn_smoke.py": "compiler",
        "tests/managed_review_smoke.py": "binary compiler",
        "tools/managed_provider_smoke.py": "compiler",
        "tools/approval_smoke.py": "compiler",
    },
    "watch": {
        "tests/managed_watch_smoke.py": "binary compiler",
        "tests/watch_station_smoke.py": "binary compiler",
        "tests/watch_menu_smoke.py": "binary compiler",
        "tests/watch_handover_smoke.py": "binary compiler",
        "tests/session_log_smoke.py": "binary compiler",
    },
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--blood", type=Path, default=Path(shutil.which("blood") or Path.home() / ".blood/bin/blood"))
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--group", choices=GROUPS, help="run only this group")
    parser.add_argument("--only", default="", help="run only smokes whose name contains this")
    args = parser.parse_args()

    def run(entry):
        name, needs = entry
        command = [sys.executable, "-B", PROJECT / name]
        for word in needs.split():
            command += {"binary": [args.binary.resolve()], "compiler": ["--blood", args.blood.absolute()]}.get(word, [word])
        started = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="bus-station-smoke-config-") as config:
            try:
                done = subprocess.run(command, cwd=PROJECT, env=os.environ | {"XDG_CONFIG_HOME": config},
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", timeout=300)
                failed, output = done.returncode != 0, done.stdout
            except subprocess.TimeoutExpired as error:
                failed, output = True, f"{error.stdout or ''}\ntimed out"
        print(f"{'FAILED' if failed else 'passed'} {name} in {time.monotonic() - started:.0f}s", flush=True)
        return output if failed else ""

    groups = [GROUPS[args.group]] if args.group else GROUPS.values()
    chosen = [entry for group in groups for entry in group.items() if args.only in entry[0]]
    with ThreadPoolExecutor(args.jobs) as pool:
        failures = [(entry[0], output) for entry, output in zip(chosen, pool.map(run, chosen)) if output]
    for name, output in failures:
        print(f"\n--- {name}\n{output[-6000:]}")
    print(f"\n{len(chosen) - len(failures)} of {len(chosen)} smokes passed")
    sys.exit(bool(failures))


if __name__ == "__main__":
    main()
