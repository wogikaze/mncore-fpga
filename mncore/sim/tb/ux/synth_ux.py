#!/usr/bin/env python3
"""Resources of mn_ux (WP39): yosys synth_gowin -family gw2a -nowidelut, flattened.

  python mncore/sim/tb/ux/synth_ux.py [--top mn_ux] [--files a.v b.v ...] [--param K=V ...]

Default: the files of the ux unit (mncore/sim/tb/ux/files.txt, no testbench). Prints the cells and
LUT_eq = LUT + ALU + 8 * RAM16SDP4. Log: mncore/sim/tb/ux/build/synth_<top>.log.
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


def unit_files(unit="ux"):
    files, cfg = simrun.parse_files(unit)
    return [f for f in files if not Path(f).name.startswith("tb_")], cfg


def cells(text):
    want = {"LUT1": 0, "LUT2": 0, "LUT3": 0, "LUT4": 0, "ALU": 0, "RAM16SDP4": 0, "DFF": 0, "MULT18X18": 0,
            "MUX2_LUT5": 0}
    stat = text[text.rfind("Printing statistics"):]
    out = {}
    for m in re.finditer(r"^\s+(\d+)\s+(\S+)\s*$", stat, re.M):
        n, c = int(m.group(1)), m.group(2)
        out[c] = out.get(c, 0) + n
    lut = sum(v for k, v in out.items() if k.startswith("LUT"))
    ff = sum(v for k, v in out.items() if k.startswith("DFF"))
    bsram = sum(v for k, v in out.items() if k in ("SDPB", "SDPX9B", "DPB", "DPX9B", "pROM", "pROMX9", "SP", "SPX9"))
    alu = out.get("ALU", 0)
    ss = out.get("RAM16SDP4", 0)
    del want
    return {"LUT": lut, "ALU": alu, "SSRAM": ss, "FF": ff, "BSRAM": bsram, "DSP": out.get("MULT18X18", 0),
            "LUT_eq": lut + alu + 8 * ss}, out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--top", default="mn_ux")
    ap.add_argument("--unit", default="ux")
    ap.add_argument("--files", nargs="*")
    ap.add_argument("--list", help="a files.txt (e.g. mncore/fpga/top_m3/files.txt)")
    ap.add_argument("--hier", action="store_true", help="keep the hierarchy (-noflatten) and print per module")
    ap.add_argument("--param", action="append", default=[])
    a = ap.parse_args(argv)
    if a.list:
        files, inc = [], []
        for raw in (ROOT / a.list).read_text(encoding="utf-8").splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line or line.startswith("rtl_top:"):
                continue
            if line.startswith("incdir:"):
                inc.append(line.split(":", 1)[1].strip())
                continue
            files.append(line)
    elif a.files:
        files, inc = a.files, []
    else:
        files, cfg = unit_files(a.unit)
        inc = cfg["incdir"]
    incs = " ".join(f"-I{d}" for d in inc)
    reads = " ".join(f"read_verilog {incs} {f};" for f in files)
    chp = "".join(f" chparam -set {kv.split('=', 1)[0]} {kv.split('=', 1)[1]} {a.top};" for kv in a.param)
    script = f"{reads}{chp} synth_gowin -family gw2a -top {a.top} -nowidelut{' -noflatten' if a.hier else ''}; stat"
    (HERE / "build").mkdir(exist_ok=True)
    tag = "".join(f"_{kv.replace('=', '')}" for kv in a.param) + ("_hier" if a.hier else "")
    log = HERE / "build" / f"synth_{a.top}{tag}.log"
    r = subprocess.run(["yosys", "-p", script], cwd=ROOT, capture_output=True, text=True)
    log.write_text(r.stdout + r.stderr, encoding="utf-8")
    if r.returncode:
        print((r.stdout + r.stderr)[-3000:])
        print("FAIL yosys")
        return 1
    s, raw = cells(r.stdout)
    print(f"{a.top}: " + ", ".join(f"{k} {v}" for k, v in s.items()))
    print("cells: " + ", ".join(f"{k} {v}" for k, v in sorted(raw.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
