#!/usr/bin/env python3
"""Check that src/README.md names every source file, and no file that is gone."""
from pathlib import Path
import re

SOURCE = Path(__file__).resolve().parent.parent / "src"


def verify():
    files = {str(path.relative_to(SOURCE)) for path in SOURCE.rglob("*.blood") if not path.name.endswith("_tests.blood")}
    named, folder = set(), ""
    for line in (SOURCE / "README.md").read_text().splitlines():
        if heading := re.match(r"### `([^`]+)`", line):
            folder = heading[1]
            if folder.endswith(".blood"):
                named.add(folder)
        elif line.startswith("- `") and folder.endswith("/"):
            # Only the names before the colon are entries.
            named.update(folder + name for name in re.findall(r"`([^`]+\.blood)`", line.split(":")[0]))
    assert named == files, f"missing in the map: {sorted(files - named)}; gone: {sorted(named - files)}"
    bare = [name for name in sorted(files) if not (SOURCE / name).read_text().startswith("//")]
    assert not bare, f"no first line that says what the file is for: {bare}"


if __name__ == "__main__":
    verify()
