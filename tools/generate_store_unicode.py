#!/usr/bin/env python3
"""Emit the Blood station's canonical normalization tables from the Unicode UCD.

Usage: python3 tools/generate_store_unicode.py /path/to/18.0.0/ucd > src/store/unicode_data.blood
Inputs: https://www.unicode.org/Public/18.0.0/ucd/UnicodeData.txt
        https://www.unicode.org/Public/18.0.0/ucd/DerivedNormalizationProps.txt
Unicode Data Files are distributed under the Unicode License v3.
"""

import argparse
from functools import cache
from pathlib import Path

UNICODE_VERSION = "18.0.0"
SCALAR_RANGE = 0x110000


def unicode_tables(ucd: Path):
    classes = {}
    raw_decomp = {}
    for line in (ucd / "UnicodeData.txt").read_text(encoding="utf-8").splitlines():
        codepoint, _, _, combining, _, mapping, *_ = line.split(";")
        codepoint = int(codepoint, 16)
        if combining != "0":
            classes[codepoint] = int(combining)
        if mapping and not mapping.startswith("<"):
            raw_decomp[codepoint] = tuple(int(part, 16) for part in mapping.split())

    normalization = (ucd / "DerivedNormalizationProps.txt").read_text(encoding="utf-8")
    if f"DerivedNormalizationProps-{UNICODE_VERSION}.txt" not in normalization.splitlines()[0]:
        raise ValueError(f"Expected Unicode {UNICODE_VERSION}")

    excluded = set()
    for line in normalization.splitlines():
        parts = line.split("#", 1)[0].split(";")
        if len(parts) < 2 or parts[1].strip() != "Full_Composition_Exclusion":
            continue
        limits = parts[0].strip().split("..")
        excluded.update(range(int(limits[0], 16), int(limits[-1], 16) + 1))

    @cache
    def flatten(codepoint):
        if codepoint not in raw_decomp:
            return (codepoint,)
        return tuple(item for part in raw_decomp[codepoint] for item in flatten(part))

    comp = {
        parts[0] * SCALAR_RANGE + parts[1]: codepoint
        for codepoint, parts in raw_decomp.items()
        if len(parts) == 2 and codepoint not in excluded
    }
    return classes, {codepoint: flatten(codepoint) for codepoint in raw_decomp}, comp


def emit_array(name, element_type, values):
    values = list(values)
    print(f"priv const {name}: [{element_type}; {len(values)}] = [")
    for start in range(0, len(values), 10):
        row = ", ".join(f"0x{item:X}" for item in values[start : start + 10])
        print(f"    {row},")
    print("]\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ucd_dir", type=Path)
    args = parser.parse_args()
    classes, decomp, comp = unicode_tables(args.ucd_dir)

    print(f"// Generated from Unicode {UNICODE_VERSION} by tools/generate_store_unicode.py.")
    print("// Unicode Data Files license: tools/LICENSE-UNICODE.txt.")
    print("namespace bus_station.store_unicode\n")

    class_keys = sorted(classes)
    emit_array("CLASS_KEYS", "u32", class_keys)
    emit_array("CLASS_VALUES", "u32", (classes[key] for key in class_keys))

    decomp_keys = sorted(decomp)
    offsets = [0]
    values = []
    for key in decomp_keys:
        values.extend(decomp[key])
        offsets.append(len(values))
    emit_array("DECOMP_KEYS", "u32", decomp_keys)
    emit_array("DECOMP_OFFSETS", "u32", offsets)
    emit_array("DECOMP_VALUES", "u32", values)

    comp_keys = sorted(comp)
    emit_array("COMP_KEYS", "u64", comp_keys)
    emit_array("COMP_VALUES", "u32", (comp[key] for key in comp_keys))


if __name__ == "__main__":
    main()
