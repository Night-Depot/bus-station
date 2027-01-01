#!/usr/bin/env python3
"""Run install.sh with a temporary HOME: links, repeat, collision, uninstall, build."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

# Port 1 is closed: a test never writes to the real session log.
os.environ["BUS_STATION_LOG_PORT"] = "1"

PROJECT = Path(__file__).resolve().parent.parent
# The binary takes its version from src/main.blood, so this fails when the two files differ.
VERSION = re.search(r'^ +version: "(.+)"$', (PROJECT / "package.blood").read_text(), re.M)[1]


def verify(binary):
    with tempfile.TemporaryDirectory(prefix="bus-station-install-") as folder:
        root, home = Path(folder) / "project", Path(folder) / "home"
        (root / "build").mkdir(parents=True)
        home.mkdir()
        shutil.copy(PROJECT / "install.sh", root)
        shutil.copytree(PROJECT / "skills", root / "skills")
        shutil.copy(binary, root / "build/bus-station")
        environment = os.environ | {"HOME": str(home)}

        def install(*arguments):
            return subprocess.run([root / "install.sh", *arguments], env=environment, stdin=subprocess.DEVNULL,
                capture_output=True, text=True, timeout=30)

        def names():
            return sorted(str(path.relative_to(home)) for path in home.rglob("*") if not path.is_dir() or path.is_symlink())

        links = [".agents/skills/bus-station", ".claude/skills/bus-station", ".local/bin/bus-station"]
        for _ in range(2):
            done = install("--skip-build")
            assert done.returncode == 0 and f"bus-station {VERSION}" in done.stdout.splitlines(), done
            assert names() == links, names()
        assert (home / links[0] / "SKILL.md").read_text().startswith("---\nname: bus-station\n")
        assert install("--uninstall").returncode == 0 and names() == [], names()

        # A file that the installer did not make stays, and nothing else is linked.
        mine = home / links[2]
        mine.write_text("mine")
        refused = install("--skip-build")
        assert refused.returncode == 1 and "Not overwriting" in refused.stderr, refused
        assert names() == [links[2]] and mine.read_text() == "mine", names()
        assert install("--uninstall").returncode == 0 and mine.read_text() == "mine"
        assert install("--nonsense").returncode == 2
        mine.unlink()

        # A new machine has no package cache, and a frozen build does not fill it.
        compiler, calls = Path(folder) / "blood", Path(folder) / "calls"
        compiler.write_text(f"""#!/bin/sh
[ "$1" = --version ] && {{ echo "blood 0.0.30"; exit; }}
echo "$PWD $*" >> "{calls}"
""")
        compiler.chmod(0o755)
        environment["BLOOD_EXE"] = str(compiler)
        done = install()
        assert done.returncode == 0 and names() == links, done
        here = root.resolve()
        assert calls.read_text().splitlines() == [
            f"{here} pkg fetch", f"{here} --frozen build --release -o {here}/build/bus-station"], calls.read_text()
    print("install.sh links, repeats and uninstalls only its own names, overwrites nothing, and fetches the packages before it builds.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    verify(parser.parse_args().binary.resolve())
