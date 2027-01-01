#!/usr/bin/env python3
"""Run get.sh on packaged archives with a temporary HOME: install, update, refusals, rollback, uninstall."""
import argparse
import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tarfile
import tempfile

# Port 1 is closed: a test never writes to the real session log.
os.environ["BUS_STATION_LOG_PORT"] = "1"

PROJECT = Path(__file__).resolve().parent.parent
ARCHIVES = {("Darwin", "arm64"): "bus-station-macos-arm64.tar.gz", ("Linux", "x86_64"): "bus-station-linux-x86_64.tar.gz"}
LINKS = [".agents/skills/bus-station", ".claude/skills/bus-station", ".local/bin/bus-station"]
FILES = ["LICENSE", "LICENSE-UNICODE.txt", "build/bus-station", "install.sh", "skills/bus-station/SKILL.md"]
INSTALLED = sorted(LINKS + [f".local/lib/bus-station/{name}" for name in FILES])


def verify(binary):
    name = ARCHIVES.get((platform.system(), platform.machine()))
    if name is None:
        print(f"skipped: there is no release archive for {platform.system()} {platform.machine()}")
        return
    with tempfile.TemporaryDirectory(prefix="bus-station-get-") as folder:
        folder = Path(folder)
        root, release, home = folder / "project", folder / "release", folder / "home"
        (root / "tools").mkdir(parents=True)
        home.mkdir()
        for file in ("install.sh", "LICENSE", "tools/package.sh", "tools/LICENSE-UNICODE.txt"):
            shutil.copy(PROJECT / file, root / file)
        shutil.copytree(PROJECT / "skills", root / "skills")
        (root / "skills/bus-station/__pycache__").mkdir()
        (root / "skills/bus-station/__pycache__/left.pyc").write_text("not for users")
        environment = os.environ | {"HOME": str(home), "BUS_STATION_RELEASE": release.as_uri()}
        skill, lib = root / "skills/bus-station/SKILL.md", home / ".local/lib/bus-station"

        def run(*command, **options):
            return subprocess.run(command, env=options.pop("env", environment), capture_output=True, text=True, timeout=60, **options)

        def package(program=binary):
            done = run("bash", root / "tools/package.sh", program, release)
            assert done.returncode == 0, done
            digest = hashlib.sha256((release / name).read_bytes()).hexdigest()
            (release / "SHA256SUMS").write_text(f"{'0' * 64}  another.tar.gz\n{digest}  {name}\n")

        def get(script=(PROJECT / "get.sh").read_text(), **options):
            return run("sh", input=script, **options)

        def state():
            """Every file and link below HOME, so that leftovers and changes both show."""
            return {str(path.relative_to(home)): os.readlink(path) if path.is_symlink() else path.read_bytes()
                for path in home.rglob("*") if path.is_symlink() or not path.is_dir()}

        def refused(message, **options):
            before = state()
            done = get(**options)
            assert done.returncode != 0 and message in done.stderr, done
            assert state() == before, sorted(state().keys() ^ before.keys())

        def other_platform(system, machine):
            fake = folder / "fake"
            fake.mkdir(exist_ok=True)
            (fake / "uname").write_text(f"#!/bin/sh\necho {system} {machine}\n")
            (fake / "uname").chmod(0o755)
            return environment | {"PATH": f"{fake}:{os.environ['PATH']}"}

        package()
        with tarfile.open(release / name) as archive:
            listing = sorted(member.name for member in archive if not member.isdir())
            tops = {member.name.split("/")[0] for member in archive}
        assert listing == [f"bus-station/{file}" for file in FILES] and tops == {"bus-station"}, listing
        unknown = other_platform("Linux", "aarch64")
        done = run("bash", root / "tools/package.sh", binary, folder / "none", env=unknown)
        assert done.returncode == 1 and "Linux aarch64" in done.stderr and not (folder / "none").exists(), done

        # Nothing is installed yet, and a refusal leaves it so.
        refused("Linux aarch64", env=unknown)
        sums = (release / "SHA256SUMS").read_text()
        (release / "SHA256SUMS").write_text(sums.splitlines()[0] + "\n")
        refused("no checksum")
        (release / "SHA256SUMS").write_text(f"{'0' * 64}  {name}\n")
        refused("checksum")
        (release / "SHA256SUMS").write_text(sums)
        whole = (PROJECT / "get.sh").read_text()
        done = get(whole[:whole.rstrip().rindex("\n")])
        assert done.returncode == 0 and state() == {}, done
        broken = folder / "broken"
        broken.write_text("#!/bin/sh\necho broken program >&2\nexit 1\n")
        broken.chmod(0o755)
        package(broken)
        refused("broken program")

        package()
        version = run(binary, "--version").stdout.strip()
        done = get()
        assert done.returncode == 0 and version in done.stdout, done
        assert sorted(state()) == INSTALLED, sorted(state())
        assert run(home / LINKS[2], "--version").stdout.strip() == version
        assert (home / LINKS[0]).samefile(lib / "skills/bus-station")

        # The same command updates. A running program keeps its file, since the folder is replaced by rename.
        skill.write_text(skill.read_text() + "changed\n")
        package()
        with open(lib / "build/bus-station", "rb") as running:
            done = get()
            assert done.returncode == 0 and sorted(state()) == INSTALLED, done
            assert os.fstat(running.fileno()).st_ino != (lib / "build/bus-station").stat().st_ino
        assert (home / LINKS[0] / "SKILL.md").read_text().endswith("changed\n")

        # An update that fails, before or after the folder is replaced, leaves the old version.
        skill.write_text(skill.read_text() + "changed again\n")
        package(broken)
        refused("broken program")
        package()
        (release / "SHA256SUMS").write_text(f"{'0' * 64}  {name}\n")
        refused("checksum")
        package()
        (home / LINKS[2]).unlink()
        (home / LINKS[2]).symlink_to("/somewhere/else/build/bus-station")
        refused("Not overwriting")
        done = run(lib / "install.sh", "--uninstall")
        assert done.returncode == 0 and sorted(state()) == sorted(set(INSTALLED) - set(LINKS[:2])), done
        shutil.rmtree(lib)
        refused("Not overwriting")
        (home / LINKS[2]).unlink()

        # A folder that get.sh did not make: no program inside, a checkout, or a link.
        lib.mkdir()
        (lib / "mine").write_text("mine")
        refused("did not make")
        shutil.rmtree(lib)
        assert get().returncode == 0
        (lib / ".git").mkdir()
        refused("did not make")
        (lib / ".git").rmdir()
        lib.rename(home / "elsewhere")
        lib.symlink_to(home / "elsewhere")
        refused("did not make")
        lib.unlink()
        (home / "elsewhere").rename(lib)

        assert run(lib / "install.sh", "--uninstall").returncode == 0
        shutil.rmtree(lib)
        assert state() == {}, sorted(state())
    print("get.sh installs, updates and uninstalls a packaged release, and a refused or failed run changes nothing.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    verify(parser.parse_args().binary.resolve())
