#!/usr/bin/env python3
"""Run the managed Dispatcher against disposable Claude and Codex fixtures."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

# Port 1 is closed: a test never writes to the real session log.
os.environ["BUS_STATION_LOG_PORT"] = "1"


FIXTURE = '''#!/usr/bin/env python3
import json
import os
import pathlib
import subprocess
import sys

name = pathlib.Path(sys.argv[0]).name
args = sys.argv[1:]
mode = args[args.index("--model") + 1]
assert "Fixture task" in args[-1], args
assert os.getcwd() == str(pathlib.Path(sys.argv[0]).resolve().parent.parent / "workspace")
assert sys.stdin.read() == ""
if name == "claude":
    assert args[args.index("--output-format") + 1] == "json" and "--verbose" not in args, args
    assert "--strict-mcp-config" in args and "--no-session-persistence" in args, args
    assert args[args.index("--mcp-config") + 1] == '{"mcpServers":{}}' and "--json-schema" in args, args
    assert args[args.index("--tools") + 1] == args[args.index("--setting-sources") + 1] == "", args
else:
    assert args[0] == "exec" and "--json" in args and 'sandbox_mode="read-only"' in args and "mcp_servers" not in " ".join(args[:-1]), args
if mode == "max-turns":
    print(json.dumps({"is_error": True, "subtype": "error_max_turns"}))
    sys.exit(1)
if mode == "silent":
    sys.exit(3)
if mode == "noisy":
    sys.stderr.write("progress " * 100_000)
if mode == "descendant":
    # Keeps the inherited stdout open after its parent is gone.
    child = subprocess.Popen(["/bin/sleep", "60"])
    pathlib.Path("descendant.pid").write_text(str(child.pid))
if name == "claude":
    print(json.dumps({"is_error": False, "session_id": "fixture", "result": "", "structured_output": {"action": "reply", "text": "Claude fixture reply"}}))
else:
    for event in [
        {"type": "thread.started", "thread_id": "fixture"},
        {"type": "item.completed", "item": {"type": "agent_message", "text": json.dumps({"action": "reply", "text": "Codex fixture reply"})}},
        {"type": "turn.completed"},
    ]:
        print(json.dumps(event))
'''

DRIVER = '''namespace bus_station.managed_driver

pub fn main() -> u8 needs { std.sys.Env, std.sys.Fs, std.sys.Clock, bus_station.carried.Children, std.sys.Random, std.sys.Stdio } {
    try {
        let args = std.os.args()
        let provider = if args[1] == "claude" { bus_station.managed_provider.Provider.Claude } else { bus_station.managed_provider.Provider.Codex }
        let model = bus_station.model_config.Model { provider, id: args[2].clone() }
        let models = bus_station.model_config.Settings.of(bus_station.model_config.Models { dispatcher: model.clone(), manager: model.clone(), orchestrator: move model })
        let app = bus_station.protocol.StationApp.new("guide", "station", "session")
        let supervisor = bus_station.protocol.Coordinator.start(mut app, args[0], models, 1)?
        defer { bus_station.protocol.Coordinator.close(move supervisor) }
        let now = std.sys.Clock.wall().ns.to_f64() / 1_000_000_000.0
        let _ = app.operator_submit("Fixture task", now)?
        while app.operator_snapshot(now, 10)?.chat.len() < 2 {
            supervisor.step(mut app)?
            std.sys.Clock.sleep(std.time.millis(5))
        }
        for _ in 0..5 { supervisor.step(mut app)? }
        std.sys.Stdio.write_out(std.json.encode(app.operator_snapshot(now, 10)?))?
        0
    } catch {
        std.sys.IoError { path, .. } => { std.sys.Stdio.eprintln("I/O error: $path")
            1
        },
        bus_station.store.Error { message } => { std.sys.Stdio.eprintln(message)
            1
        },
    }
}
'''


def build_driver(project, compiler, root):
    source = root / "source"
    source.mkdir()
    shutil.copytree(project / "src", source / "src")
    for name in ("package.blood", "package.lock"):
        shutil.copyfile(project / name, source / name)
    (source / "managed_driver.blood").write_text(DRIVER)
    driver = root / "driver"
    subprocess.run(
        [compiler, "--db", root / "compiler-db", "--frozen", "build", "bus_station.managed_driver.main", "--dev", "-o", driver],
        cwd=source, check=True, timeout=180,
    )
    return driver


def gone(pid):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blood", default=shutil.which("blood") or str(Path.home() / ".blood/bin/blood"))
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="blood-managed-") as folder:
        root = Path(folder).resolve()
        driver = build_driver(Path(__file__).resolve().parent.parent, Path(options.blood).resolve(), root)
        bin_dir = root / "bin"
        bin_dir.mkdir()
        workspace = root / "workspace"
        workspace.mkdir()
        for provider in ("claude", "codex"):
            fake = bin_dir / provider
            fake.write_text(FIXTURE)
            fake.chmod(0o700)
        env = os.environ | {"PATH": os.pathsep.join([str(bin_dir), str(Path(sys.executable).parent), "/usr/bin", "/bin"])}
        failed = "I couldn't route that message with the configured Dispatcher model. No work was started."
        cases = [
            ("claude", "fixture", "Claude fixture reply"),
            ("codex", "fixture", "Codex fixture reply"),
            ("codex", "noisy", "Codex fixture reply"),
            ("claude", "descendant", "Claude fixture reply"),
            ("claude", "max-turns", failed),
            ("codex", "silent", failed),
        ]
        for provider, mode, reply in cases:
            result = subprocess.run(
                [driver, workspace, provider, mode], env=env, text=True, capture_output=True, timeout=8,
            )
            assert result.returncode == 0, (provider, mode, result.stderr)
            snapshot = json.loads(result.stdout)
            chat = snapshot["chat"]
            assert [row["sender"] for row in chat] == ["DispatchDesk", "You"], chat
            assert chat[0]["body"] == reply, chat
            assert chat[1]["body"] == "Fixture task" and chat[0]["task_id"] == chat[1]["task_id"], chat
            assert snapshot["public"]["global_messages"] == [], snapshot["public"]
        assert gone(int((workspace / "descendant.pid").read_text())), "a provider descendant outlived its turn"
    print("Managed Claude and Codex fixture turns passed")


if __name__ == "__main__":
    main()
