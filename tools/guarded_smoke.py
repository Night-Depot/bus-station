#!/usr/bin/env python3
"""Verify a guarded edit against a temporary integration tree."""

import argparse
import hashlib
import json
from pathlib import Path
import os
import stat
import subprocess
import tempfile

from transport_smoke import call, initialized, rpc

# Port 1 is closed: a test never writes to the real session log.
os.environ["BUS_STATION_LOG_PORT"] = "1"


def apply(port, endpoint, path, lease, base, content):
    args = {"path": path, "generation": lease, "base_sha256": base, "content": content}
    status, _, text = rpc(port, *endpoint, "tools/call", {"name": "apply_file", "arguments": args})
    assert status == 200, (status, text)
    if text.startswith(("event: ", "data: ")):
        text = "\n".join(line[6:] for line in text.splitlines() if line.startswith("data: "))
    return json.loads(text)["result"]


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def run_checks(port, tree, outside):
    endpoint = initialized(port, "worker", "GuardSmoke")
    original = "Original UTF-8: A\u030a\n"
    replacement = "Replacement content\n"
    target = tree / "one.txt"
    target.write_text(original)
    target.chmod(0o640)
    previous = digest(original)

    reserved = call(port, endpoint, "reserve_file", {"path": "one.txt"})
    generation = reserved["generation"]
    conflict = apply(port, endpoint, "one.txt", generation, "0" * 64, replacement)
    assert conflict["isError"] and "base file changed" in str(conflict), conflict
    wrong_case = apply(port, endpoint, "ONE.txt", generation, previous, replacement)
    assert wrong_case["isError"] and "exact" in str(wrong_case), wrong_case
    stale = apply(port, endpoint, "one.txt", generation + 1, previous, replacement)
    assert stale["isError"] and "stale" in str(stale), stale
    assert target.read_text() == original

    success = apply(port, endpoint, "./one.txt", generation, previous, replacement)
    assert not success.get("isError"), success
    assert success["structuredContent"] == {
        "path": "one.txt", "generation": generation, "sha256": digest(replacement),
    }, success
    assert target.read_text() == replacement
    assert stat.S_IMODE(target.stat().st_mode) == 0o640
    assert list(tree.glob(".bus-station-*.tmp")) == []

    source = outside / "protected.txt"
    source.write_text(original)
    (tree / "link.txt").symlink_to(source)
    (tree / "link-dir").symlink_to(outside, target_is_directory=True)
    for path in ("link.txt", "link-dir/protected.txt"):
        lease = call(port, endpoint, "reserve_file", {"path": path})
        error = apply(port, endpoint, path, lease["generation"], previous, replacement)
        assert error["isError"], error
    assert source.read_text() == original


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    options = parser.parse_args()
    if not options.command:
        parser.error("supply the compiled binary and its arguments; the fixture root is appended")
    with tempfile.TemporaryDirectory(prefix="blood-guarded-") as folder:
        tree = Path(folder) / "integration"
        tree.mkdir()
        outside = Path(folder) / "outside"
        outside.mkdir()
        with subprocess.Popen([*options.command, str(tree)], stdout=subprocess.PIPE, text=True) as child:
            try:
                banner = child.stdout.readline().strip()
                assert banner.startswith("Bus Station listening on http://127.0.0.1:"), banner
                run_checks(int(banner.rsplit(":", 1)[1]), tree, outside)
            finally:
                child.terminate()
    print("Guarded edit smoke tests passed")


if __name__ == "__main__":
    main()
