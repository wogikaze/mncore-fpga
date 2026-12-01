#!/usr/bin/env python3
"""Resources of the M3 board design with the WP45 memories (yosys only): synth_gowin -family gw2a -nowidelut.

usage: python mncore/sim/tb/m4l2/synth_m4l2.py [--param K=V ...] [--base]

mncore/fpga/top_m3 (mn_top_m3: brd_host_if HASH 1 + mn_core M3 + sdr_bus64) with the L2BM in the SDRAM (mn_core
L2SD = 1, L2_AW = 15) and the L1BM of 2,048 long words (L1_AW = 11). mn_top_m3 has no L2SD / L1BS parameters, so
this script writes a copy of it with them (build/mn_top_m3_l2sd.v: the mn_core instance gets .L2SD(L2SD),
.L1BS(L1BS); L1BS is 0 unless --param L1BS=1, e.g. with --param N_MAB=1: one MAB with the L1BM buffers in BSRAM) and
builds that; WP47's board top (mncore/fpga/top_m4) passes the parameters itself. --base: M3 as it is (L2SD 0, L1_AW 10,
L2_AW 11) with the same script, for the difference. Prints the cells (LUT, ALU, FF, SSRAM = RAM16SDP4, BSRAM, DSP)
and LUT_eq = LUT + ALU + 8 * SSRAM; the log is build/yosys_<tag>.log.
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "mncore" / "fpga" / "top_m2"))
sys.path.insert(0, str(ROOT / "mncore" / "tools"))
import simrun  # noqa: E402,F401  (PATH)
import build as m2build  # noqa: E402  (WP37: run, synth_cells)

TOP = "mn_top_m3"
M3 = ROOT / "mncore" / "fpga" / "top_m3"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--param", action="append", default=[], help=f"{TOP} parameter K=V")
    ap.add_argument("--base", action="store_true", help="M3 as it is (L2SD 0, L1_AW 10, L2_AW 11)")
    ap.add_argument("--hier", action="store_true",
                    help="synth_gowin -noflatten: also the cells of the memory units' modules (attribution; the totals "
                         "are larger than a flat build's)")
    a = ap.parse_args(argv)
    build = HERE / "build"
    build.mkdir(exist_ok=True)
    src = (M3 / "mn_top_m3.v").read_text(encoding="utf-8")
    top = src.replace("    parameter HASH          = 1,",
                      "    parameter L2SD          = 0,            // WP45 (this copy only): the L2BM in the SDRAM\n"
                      "    parameter L1BS          = 0,            // WP45 (this copy only): the L1BM buffers in BSRAM\n"
                      "    parameter HASH          = 1,", 1)
    top = top.replace(".UX(UX), .PE_LOC(16'h0000)", ".UX(UX), .L2SD(L2SD), .L1BS(L1BS), .PE_LOC(16'h0000)", 1)
    if top.count("L2SD") != 3 or top.count("L1BS") != 3:
        raise SystemExit("mn_top_m3.v changed: cannot add the L2SD / L1BS parameters")
    topf = build / "mn_top_m3_l2sd.v"
    topf.write_text(top, encoding="utf-8", newline="\n")
    files, inc = [], []
    for raw in (M3 / "files.txt").read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith("rtl_top:"):
            continue
        if line.startswith("incdir:"):
            inc.append(line.split(":", 1)[1].strip())
            continue
        files.append(topf.relative_to(ROOT).as_posix() if line.endswith("/mn_top_m3.v") else line)
    prm = {"FPALU": "1", "MAU": "1", "BFN": "1", "M2": "1", "L2MV": "1", "N_MAB": "16", "LM_AW": "11",
           "REPLICA": "0", "UX": "3", "HASH": "1"}
    prm.update({"L2SD": "0", "L1_AW": "10", "L2_AW": "11"} if a.base else {"L2SD": "1", "L1_AW": "11", "L2_AW": "15"})
    prm.update(dict(kv.split("=", 1) for kv in a.param))
    tag = "_".join(f"{k}{v}" for k, v in sorted(prm.items())) + ("_hier" if a.hier else "")
    incs = " ".join(f"-I{x}" for x in inc)
    reads = " ".join(f"read_verilog {incs} {f};" for f in files)
    chp = "".join(f" chparam -set {k} {v} {TOP};" for k, v in prm.items())
    log = build / f"yosys_{tag}.log"
    opts = "-nowidelut" + (" -noflatten" if a.hier else "")
    print(f"== yosys {TOP} {prm} {opts}", flush=True)
    t0 = time.time()
    m2build.TOP = TOP
    rc, out = m2build.run(["yosys", "-p", f"{reads}{chp} synth_gowin -family gw2a -top {TOP} {opts}; stat"], log)
    if rc:
        print(out[-3000:])
        return 1
    if a.hier:
        sys.path.insert(0, str(ROOT / "mncore" / "sim" / "tb" / "core"))
        from synth_stat import KINDS, parse_stat  # noqa: E402  (WP20's parser)
        mods = parse_stat(out[out.rfind("Printing statistics"):])
        cols = [k for k, _ in KINDS]
        print("module".ljust(60) + "".join(c.rjust(7) for c in cols) + "  LUT_eq")
        for name, cnt in mods.items():
            if name == "__hier__" or not re.search(r"l2bm|l1bm|mn_mv|vpe_arb", name) or not any(cnt.values()):
                continue
            eq = cnt.get("LUT", 0) + cnt.get("ALU", 0) + 8 * cnt.get("SSRAM", 0)
            print(name[:60].ljust(60) + "".join(str(cnt.get(c, 0)).rjust(7) for c in cols) + f"  {eq:6d}")
    cells = m2build.synth_cells(out)
    print(f"  yosys {time.time() - t0:.0f} s; log {log.relative_to(ROOT).as_posix()}")
    print("yosys: " + ", ".join(f"{k} {v}" for k, v in cells.items()) +
          f"  (LUT_eq = LUT + ALU + 8 * SSRAM = {cells['LUT_eq']}, {100 * cells['LUT_eq'] / 20736:.1f} % of 20736)")
    for m in re.finditer(r"^\s+(\d+)\s+(SDPB|SDPX9B|DPB|DPX9B|SPX9|SP|pROM\S*)\s*$", out[out.rfind(f"=== {TOP} ==="):],
                         flags=re.MULTILINE):
        print(f"  {m.group(2)} {m.group(1)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
