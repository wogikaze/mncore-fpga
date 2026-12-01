#!/usr/bin/env python3
"""Per-module resources of a board design (WP39): yosys synth_gowin -family gw2a -nowidelut -noflatten.

  python mncore/sim/tb/ux/synth_hier.py [--list mncore/fpga/top_m3/files.txt] [--top mn_top_m3] [--param K=V]

Prints every module (LUT_eq = LUT + ALU + 8 * RAM16SDP4, its own cells, not counting submodules) sorted by
size, and the instance counts of the design hierarchy. The hierarchical total is larger than the
flattened synthesis (no optimisation across module boundaries); use it for the proportions.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "mncore" / "tools"))
import simrun  # noqa: E402,F401  (PATH)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--list", default="mncore/fpga/top_m3/files.txt")
    ap.add_argument("--top", default="mn_top_m3")
    ap.add_argument("--param", action="append", default=[])
    ap.add_argument("-n", type=int, default=45)
    a = ap.parse_args(argv)
    files, inc = [], []
    for raw in (ROOT / a.list).read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith("rtl_top:"):
            continue
        if line.startswith("incdir:"):
            inc.append(line.split(":", 1)[1].strip())
            continue
        files.append(line)
    incs = " ".join(f"-I{d}" for d in inc)
    reads = " ".join(f"read_verilog {incs} {f};" for f in files)
    chp = "".join(f" chparam -set {kv.split('=', 1)[0]} {kv.split('=', 1)[1]} {a.top};" for kv in a.param)
    script = f"{reads}{chp} synth_gowin -family gw2a -top {a.top} -nowidelut -noflatten; stat"
    r = subprocess.run(["yosys", "-p", script], cwd=ROOT, capture_output=True, text=True)
    (HERE / "build").mkdir(exist_ok=True)
    (HERE / "build" / f"synth_hier_{a.top}.log").write_text(r.stdout + r.stderr, encoding="utf-8")
    if r.returncode:
        print((r.stdout + r.stderr)[-3000:])
        return 1
    out = r.stdout
    stat = out[out.rfind("Printing statistics"):]
    mods, cur = {}, None
    for line in stat.splitlines():
        m = re.match(r"^=== (.*) ===$", line)
        if m:
            cur = m.group(1)
            mods[cur] = {}
            continue
        m = re.match(r"^\s+(\d+)\s+(\S+)\s*$", line)
        if m and cur:
            mods[cur][m.group(2)] = int(m.group(1))
    rows = []
    for name, c in mods.items():
        if name == "design hierarchy":
            continue
        lut = sum(v for k, v in c.items() if k.startswith("LUT"))
        alu = c.get("ALU", 0)
        ss = c.get("RAM16SDP4", 0)
        ff = sum(v for k, v in c.items() if k.startswith("DFF"))
        short = name.split("\\")[-1]
        rows.append((lut + alu + 8 * ss, short, name, lut, alu, ss, ff))
    rows.sort(reverse=True)
    for eq, short, name, lut, alu, ss, ff in rows[:a.n]:
        tag = name[8:16] if name.startswith("$paramod$") else ""
        print(f"{eq:6d} {short:22s} {tag:8s} LUT {lut:5d} ALU {alu:5d} SS {ss:4d} FF {ff:5d}")
    hier = out[out.rfind("=== design hierarchy ==="):]
    print(hier[:hier.find("Number of wires") if "Number of wires" in hier else 4000][:6000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
