#!/usr/bin/env python3
"""Drive the operator dashboard on a real PTY with a synthetic snapshot."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import pty
import re
import selectors
import shutil
import struct
import subprocess
import tempfile
import termios
import time

# Port 1 is closed: a test never writes to the real session log.
os.environ["BUS_STATION_LOG_PORT"] = "1"

# Reads its snapshot from a file, so no station starts and no port is opened.
HOST = r'''
namespace dashboard_fixture

pub fn main() -> u8 needs { std.sys.Host, std.os.Libc } {
    try {
        let args = std.os.args()
        let haiku = bus_station.dashboard.ModelChoice { provider: "Claude", id: "haiku", label: "Haiku" }
        let settings = bus_station.dashboard.ModelSettings { saved: true, roles: [.{ role: "Dispatcher", model: haiku.clone(), warning: "" }], catalog: [haiku.clone()], note: "" }
        let screen = bus_station.dashboard.Screen.new(true, "127.0.0.1:1", settings,
            bus_station.dashboard.color_enabled(), 200_000_000)
        let terminal = bus_station.dashboard.Terminal.open()?
        defer { terminal.close() }
        let last = ""
        let deadline = std.sys.Clock.now() + 40_000_000_000
        while std.sys.Clock.now() < deadline {
            let approvals: Vec<bus_station.operator_ui.Approval> = []
            for line in std.sys.Fs.read_text(args[1])?.lines() {
                let part = line.split("|")
                approvals.push(.{ id: std.num.parse_u64(part[0])?, agent: "Express", tool: "Bash", task: "", lines: part.slice(1, part.len()) })
            }
            screen.set_approvals(move approvals)
            let now = std.sys.Clock.now()
            if screen.due(now) { screen.load(std.sys.Fs.read_text(args[0])?, now) }
            screen.input(terminal.read()?, now)
            for event in screen.take_events() {
                screen.status = match event {
                    .Submit { text } => "submitted $text",
                    .Copy { text } => "copied $text",
                    .PasteImage => {
                        screen.attach_image("fixture-image")
                        "pasted image"
                    },
                    .SubmitImage { text, images, .. } => "submitted $text with ${images.len()} images",
                    .FollowUp { task, text } => "updated $task with $text",
                    .Answer { seq, text } => "answered $seq with $text",
                    .Choose { seq, choice } => "chose $choice for $seq",
                    .Decide { id, allow } => "allow $id is $allow",
                    .Approve { .. } | .RequestChanges { .. } | .ArchiveFinished | .SelectModel { .. } | .SetLimit { .. } => "not in this fixture",
                    .Quit => return 0,
                }
                if event is .Submit { text } && text == "undeliverable" { screen.failed(event, "no room") }
            }
            let (cols, lines) = terminal.size()
            let shown = screen.draw(cols, lines, now)
            if shown != last {
                std.sys.Stdio.write_out(shown)?
                last = move shown
            }
            std.sys.Clock.sleep(std.time.millis(30))
        }
        2
    } catch {
        _ => 1,
    }
}
'''
MODES = (b"\x1b[?1049", b"\x1b[?1002", b"\x1b[?1006", b"\x1b[?2004", b"\x1b[?7")


def snapshot(chat, questions=()):
    agents = [{"id": name, "role": role, "online": True, "active": True, "managed": True}
              for name, role in (("You", "operator"), ("DispatchDesk", "dispatcher"), ("Express", "orchestrator"))]
    return json.dumps({
        "public": {"captured_at": 100.0, "agents": agents, "reservations": [], "global_messages": []},
        "private_messages": [], "reviews": [], "questions": list(questions),
        "tasks": [{"id": "T1", "title": "Fix the bell", "owner": "Express", "status": "started",
                   "agents_active": 1, "agents_launched": 2}],
        "chat": [{"seq": seq, "sender": sender, "request_id": "r", "body": body, "created": 1.0}
                 for seq, (sender, body) in enumerate(chat, 1)],
    })


def resize(fd, rows, cols):
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


def text_of(output):
    """The last frame as plain rows."""
    frame = bytes(output).rsplit(b"\x1b[2J", 1)[1].decode(errors="replace")
    return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", re.sub(r"\x1b\[\d+;\d+H", "\n", frame))


def verify(project, compiler):
    with tempfile.TemporaryDirectory(prefix="bus-station-dashboard-") as directory:
        fixture = Path(directory)
        for folder in ("dashboard", "store"):
            shutil.copytree(project / "src" / folder, fixture / "src" / folder, ignore=shutil.ignore_patterns("*_tests.blood"))
        (fixture / "package.blood").write_text(
            'Package { name: "dashboard_fixture", toolchain: "0.0.30", ffi: Ffi {}, entry: "dashboard_fixture.main" }\n')
        (fixture / "main.blood").write_text(HOST)
        binary = fixture / "dashboard"
        subprocess.run([compiler, "--db", str(fixture / "compiler-db"), "--frozen", "build", "-o", binary],
                       cwd=fixture, check=True, timeout=90)
        state, cards = fixture / "state", fixture / "cards"

        def show(path, text):
            # Replace the file whole, so the host never reads half of it.
            draft = path.with_suffix(".new")
            draft.write_text(text)
            draft.rename(path)

        chat = [("You", "Please fix it"), ("DispatchDesk", "RESULT | Use `make`\x1b[2J now")]
        show(state, snapshot(chat))
        show(cards, "")
        master, slave = pty.openpty()
        resize(slave, 34, 130)
        initial = termios.tcgetattr(slave)
        env = {**{key: value for key, value in os.environ.items() if key != "NO_COLOR"}, "TERM": "xterm-256color"}
        host = subprocess.Popen([binary, state, cards], env=env, stdin=slave, stdout=slave, stderr=slave)
        events = selectors.DefaultSelector()
        events.register(master, selectors.EVENT_READ)
        output = bytearray()

        def quiet(seconds):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                for fd, _ in events.select(0.02):
                    output.extend(os.read(fd.fd, 65536))

        def expect(*marks):
            deadline = time.monotonic() + 5
            while b"\x1b[2J" not in output or any(mark not in text_of(output) for mark in marks):
                assert time.monotonic() < deadline and host.poll() is None, (marks, text_of(output))
                quiet(0.05)

        def press(keys, *marks):
            os.write(master, keys if isinstance(keys, bytes) else keys.encode())
            expect(*marks)
            quiet(0.15)

        indent = " " * len("To dispatcher › ")
        try:
            expect("Chat with Dispatcher", "Use `make`\\u{1b}[2J now", "Fix the bell · In progress", "To dispatcher ›")
            assert b"\x1b[38;2;248;215;141m`make`" in output
            assert termios.tcgetattr(slave) != initial
            press(b"inspect", "› inspect")
            frame = bytes(output).rsplit(b"\x1b[?2026h", 1)[1]
            assert frame.startswith(b"\x1b[?25l\x1b[2J")
            assert frame.endswith(b"\x1b[?25h\x1b[?2026l")
            press(b"\x16", "[image]", "› inspect")
            press(b"\x16\x16", "[image] [image2] [image3]")
            press(b"\r", "submitted inspect with 3 images")
            # A drag marks chat text; the draft and the station stay as they are.
            rows = text_of(output).split("\n")
            row = next(line for line in rows if "Use `make`" in line)
            found = [m for m in re.finditer(rb"\x1b\[(\d+);(\d+)H((?:(?!\x1b\[\d+;\d+H).)*)", bytes(output).rsplit(b"\x1b[2J", 1)[1], re.S)
                     if b"Use " in m[3]]
            y, x = int(found[0][1]), int(found[0][2]) + row.index("Use")
            press(f"\x1b[<0;{x};{y}M\x1b[<32;{x + 9};{y}M\x1b[<0;{x + 9};{y}m", "copied Use `make`", "Copied")
            assert b"\x1b[7mUse " in output
            press(b"\x1b[27u", "Enter send · Ctrl+V image")
            # The draft survives new messages, a resize and another view.
            press("draft 💡\x1b[D", "› draft 💡")
            show(state, snapshot([*chat, ("DispatchDesk", "Second report")]))
            expect("Second report", "› draft 💡")
            resize(slave, 24, 80)
            expect("Second report", "› draft 💡", "Settings · Haiku")
            press(b"\x1b[97;10u", "Back to station")
            press(b"\x1b", "› draft 💡")
            press(b"\x1b[3~\x1b[200~a\rb\x1b[201~", f"› draft a\n{indent}b")
            press(b"\r", "submitted draft a\\nb")
            # Shift+Return as Ghostty and kitty, xterm and a plain LF send it.
            press(b"one\x1b[13;2utwo\x1b[27;2;13~three\nfour", f"› one\n{indent}two\n{indent}three\n{indent}four")
            press(b"\r", "submitted one\\ntwo\\nthree\\nfour", "Enter send · Ctrl+V image")
            # Tab completes the inline preview without submitting the draft.
            press(b"ask exp", "› ask express")
            assert b"\x1b[38;2;108;118;132mress" in output and "Tab: Express" not in text_of(output)
            press(b"\t", "› ask Express", "⇧Return newline")
            press(b"\r", "submitted ask Express")
            # A paste whose end marker never comes joins the draft after a quiet second.
            sent = time.monotonic()
            press(b"\x1b[200~lost\rend\x1b[20", f"› lost\n{indent}end")
            assert time.monotonic() - sent >= 0.9 and "submitted lost" not in text_of(output)
            press(b"\x1b", "Enter send · Ctrl+V image")
            # An arrow key and the letters around it do not disturb each other.
            press(b"dis\x1b[Ame", "› disme")
            press(b"\x1b", "Enter send · Ctrl+V image")
            press(b"undeliverable\r", "Not sent: no room", "› undeliverable")
            press(b"\x1b", "Enter send · Ctrl+V image")

            # Keys sent while a card appears belong to the old screen.
            show(cards, "1|command: ls\n2|command: rm\n")
            expect("Approval needed", "command: ls", "▸ Allow once", "Settings · Haiku")
            assert "command: rm" not in text_of(output)
            quiet(0.9)
            press(b"\t", "Enter allows Bash for Express once")
            press(b"\t", "Enter denies Bash for Express")
            press(b"\r", "allow 1 is false")
            show(cards, "2|command: rm\n")
            expect("command: rm", "Settings · Haiku")
            assert "command: ls" not in text_of(output)
            press(b"\x1b[97;10u", "Back to station")
            press(b"\x1b[112;10u", "command: rm")
            show(cards, "")

            question = {"seq": 2, "task_id": "T1", "asker": "Express", "body": "QUESTION | Which?", "choices": ["Red", "Blue"]}
            show(state, snapshot(chat, [question]))
            expect("Your input needed · Fix the bell", "▸ Blue")
            quiet(0.9)
            # The question's rows also lead to a typed answer, so Tab reaches them first.
            press(b"\t\r", "Answering: Fix the bell", "Answer ›")
            press(b"green\r", "answered 2 with green")
            press(b"\t", "")
            press(b"\t", "")
            # The answer moved the buttons, which then do nothing for 0.7 seconds.
            quiet(0.9)
            press(b"\r", "chose Red for 2")

            os.write(master, b"\x03")
            # Restoring modes waits on Darwin until the PTY master has read all output.
            deadline = time.monotonic() + 5
            while host.poll() is None and time.monotonic() < deadline:
                quiet(0.05)
            quiet(0.1)
            assert host.poll() == 0, bytes(output[-500:])
            assert termios.tcgetattr(slave) == initial
            for mode in MODES:
                assert output.count(mode + b"h") == output.count(mode + b"l") == 1, mode
            assert output.rstrip().endswith(b"\x1b[?1049l")
        finally:
            if host.poll() is None:
                host.kill()
                host.wait(timeout=5)
            events.close()
            os.close(slave)
            os.close(master)
    print("Dashboard PTY kept the draft across messages, resize and views, decided only drawn buttons, and restored the terminal.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blood", default=shutil.which("blood") or str(Path.home() / ".blood/bin/blood"))
    args = parser.parse_args()
    verify(Path(__file__).resolve().parent.parent, str(Path(args.blood).resolve()))
