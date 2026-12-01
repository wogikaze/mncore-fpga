#!/usr/bin/env python3
"""Assemble the microcode of mn_ux (ucode.py) and write the ROM module mncore/rtl/fpu/mn_ux_rom.v (WP39).

  python mncore/rtl/fpu/ux/gen_rom.py [--check]   # --check: fail if the committed ROM is out of date

The ROM depth is the next power of two of the microcode length (mn_ux's ROM_AW must match: it is
written into the header of the module and checked by mn_ux at elaboration through ROM_AW).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE))
import ucode  # noqa: E402
from ux import rom_verilog  # noqa: E402

OUT = ROOT / "mncore" / "rtl" / "fpu" / "mn_ux_rom.v"


def build_text():
    g = ucode.build()
    rom = g.a.resolve()
    aw = max(1, (len(rom) - 1).bit_length())
    depth = 1 << aw
    text = rom_verilog(rom, depth, src=f"ROM_AW = {aw}")
    return text, len(rom), aw


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    text, n, aw = build_text()
    if a.check:
        old = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if old != text:
            print(f"FAIL {OUT.relative_to(ROOT)} is out of date (run gen_rom.py)")
            return 1
        print(f"OK {n} words, ROM_AW {aw}")
        return 0
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {OUT.relative_to(ROOT)}: {n} words, ROM_AW = {aw}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
