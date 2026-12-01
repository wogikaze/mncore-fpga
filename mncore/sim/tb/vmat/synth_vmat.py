#!/usr/bin/env python3
"""WP46: the resources of the M3 core with and without the matrix on the virtual PEs (VMAT).

  python mncore/sim/tb/vmat/synth_vmat.py [--vmat 0,1] [--param K=V ...] [--top mn_core]

yosys `synth_gowin -family gw2a -nowidelut` (contract 06 section 6) of mn_core with the parameters of mn_top_m3
(fpga/top_m3: VPE 1, N_MAB 16, LM_AW 11, UX 3, M2 1, SDCLR 1, ...) and VMAT = 0 / 1; the RTL files are those of
mncore/fpga/top_m3/files.txt (the board files are read but not used). Prints the cells and the LUT equivalent
(LUT + ALU + 8 x SSRAM, contract 06), and the difference to VMAT = 0. Logs: mncore/sim/tb/vmat/build/.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "mncore" / "tools"))
import simrun  # noqa: E402,F401  (puts OSS CAD Suite on PATH)
import subprocess  # noqa: E402

M3 = {"IMEM_AW": "9", "IMEM_RD": "0", "LM_AW": "11", "GRF_AW": "8", "CLEAR": "1", "FPALU": "1", "MAU": "1",
      "N_PE": "4", "BFN": "1", "MAT": "0", "M2": "1", "L1_RRN": "2", "L2_RRN": "2", "L2_DAR": "0", "REPLICA": "0",
      "L1_AW": "10", "L2_AW": "11", "PDM_AW": "17", "DRAM_AW": "19", "SDCLR": "1", "VPE": "1", "N_MAB": "16",
      "L2MV": "1", "UX": "3"}


def files():
    out, inc = [], []
    for raw in (ROOT / "mncore" / "fpga" / "top_m3" / "files.txt").read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("incdir:"):
            inc.append(line.split(":", 1)[1].strip())
            continue
        if ":" in line:
            continue
        if "/board/" in line or "/sdram/" in line or "top_m3" in line:
            continue
        out.append(line)
    return out, inc


def cells(log: str, top: str = "mn_core") -> dict:
    # the statistics of the top (with its hierarchy), as mncore/fpga/top_m2/build.py synth_cells
    blk = log[log.rfind(f"=== {top} ==="):]
    if "=== design hierarchy ===" in blk:
        blk = blk[blk.find("=== design hierarchy ==="):]
    cnt: dict = {}
    for m in re.finditer(r"^\s+(\d+)\s+(?:[\d.]+\s+)?(\S+)\s*$", blk, flags=re.MULTILINE):
        cnt[m.group(2)] = cnt.get(m.group(2), 0) + int(m.group(1))
    kinds = {"LUT": r"^LUT[1-4]$", "ALU": r"^ALU$", "FF": r"^DFF", "SSRAM": r"^RAM16S",
             "BSRAM": r"^(SDP|DP|SP|ROM)", "DSP": r"^(MULT|PADD|ALU54)"}
    out = {k: 0 for k in kinds}
    for cell, n in cnt.items():
        for k, rx in kinds.items():
            if re.match(rx, cell):
                out[k] += n
    out["LUT_eq"] = out["LUT"] + out["ALU"] + 8 * out["SSRAM"]
    return out


def synth(vmat: str, extra: dict, top: str, reparse: bool = False):
    d = HERE / "build" / (f"{top}_vmat{vmat}" + "".join(f"_{k}{v}" for k, v in extra.items()))
    d.mkdir(parents=True, exist_ok=True)
    if reparse:
        return vmat, cells((d / "yosys.log").read_text(encoding="utf-8"), top), ""
    fl, inc = files()
    incs = " ".join(f"-I{(ROOT / i).as_posix()}" for i in inc)
    reads = " ".join(f"read_verilog {incs} {(ROOT / f).as_posix()};" for f in fl)
    prm = dict(M3, VMAT=vmat, **extra)
    chp = "".join(f" chparam -set {k} {v} {top};" for k, v in prm.items())
    cmd = ["yosys", "-p", f"{reads}{chp} synth_gowin -family gw2a -top {top} -nowidelut; stat"]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    (d / "yosys.log").write_text(r.stdout + r.stderr, encoding="utf-8")
    if r.returncode:
        return vmat, None, (r.stdout + r.stderr)[-2000:]
    return vmat, cells(r.stdout, top), ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vmat", default="0,1")
    ap.add_argument("--param", action="append", default=[])
    ap.add_argument("--top", default="mn_core")
    ap.add_argument("--reparse", action="store_true", help="only read the logs of the last run")
    a = ap.parse_args()
    extra = dict(p.split("=", 1) for p in a.param)
    res = {}
    with cf.ThreadPoolExecutor(max_workers=2) as ex:
        for vmat, c, err in ex.map(lambda v: synth(v, extra, a.top, a.reparse), a.vmat.split(",")):
            if c is None:
                print(f"VMAT {vmat}: yosys failed\n{err}")
                return 1
            res[vmat] = c
            print(f"VMAT {vmat}: " + ", ".join(f"{k} {v}" for k, v in c.items()) +
                  f"  ({100 * c['LUT_eq'] / 20736:.1f} % of 20736)", flush=True)
    if "0" in res and "1" in res:
        print("VMAT 1 - VMAT 0: " + ", ".join(f"{k} {res['1'][k] - res['0'][k]:+d}" for k in res["0"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
