#!/usr/bin/env python3
"""Verilator lint (-Wall) of the WP39 RTL (the shared unit mn_ux) in its configurations.

    python mncore/sim/tb/ux/lint_cfg.py [-j N]

mn_ux (EXT 0 / 1); mn_core with UX = 1 / 2 / 3: one PE, one MAB (4 PEs, M2 = 0 / 1), the virtual PEs with
16 MABs and 1 MAB (the M3 set; UX = 3 puts the L1BM reductions on the unit, mn_l1bm RRN = 3); mn_l1bm RRN = 3;
the board top mn_top_m3 (mncore/fpga/top_m3) with its defaults and without the L2BM / MV units. The other
configurations (UX = 0) are linted by mncore/sim/tb/vpe/lint_cfg.py, m2/, mab/, mat/. Prints one line per
configuration and PASS / FAIL at the end.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
_spec = importlib.util.spec_from_file_location("lint_vpe", ROOT / "mncore" / "sim" / "tb" / "vpe" / "lint_cfg.py")
lv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lv)

UX_FILES = ["mncore/rtl/fpu/mn_ux_rom.v", "mncore/rtl/fpu/mn_ux.v"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("-j", "--jobs", type=int, default=8)
    a = ap.parse_args()
    files, inc = lv.rtl(ROOT / "mncore" / "sim" / "tb" / "vpe" / "files.txt")
    files = UX_FILES + files
    top_files, top_inc = lv.rtl(ROOT / "mncore" / "fpga" / "top_m3" / "files.txt")
    units = dict(FPALU=1, MAU=1, BFN=1, MAT=0)
    cfgs = [("mn_ux", dict(EXT=0), files, inc), ("mn_ux", dict(EXT=1), files, inc)]
    for ux in (1, 2, 3):
        cfgs.append(("mn_core", dict(units, N_PE=1, UX=ux), files, inc))
        cfgs.append(("mn_core", dict(units, N_PE=4, M2=0, LM_AW=8, UX=ux), files, inc))
        cfgs.append(("mn_core", dict(units, N_PE=4, M2=1, LM_AW=8, UX=ux), files, inc))
        cfgs.append(("mn_core", dict(units, N_PE=4, VPE=1, M2=1, N_MAB=16, LM_AW=11, UX=ux), files, inc))
        cfgs.append(("mn_core", dict(units, N_PE=4, VPE=1, M2=1, N_MAB=1, LM_AW=11, UX=ux), files, inc))
    cfgs.append(("mn_core", dict(units, N_PE=4, VPE=1, M2=1, L2MV=0, N_MAB=16, LM_AW=11, UX=3), files, inc))
    cfgs.append(("mn_core", dict(units, N_PE=4, VPE=1, M2=0, N_MAB=16, LM_AW=11, UX=3), files, inc))
    cfgs.append(("mn_l1bm", dict(N_MAB=16, RRN=3, BS=1), files, inc))
    for prm in (dict(), dict(L2MV=0), dict(N_MAB=1)):
        cfgs.append(("mn_top_m3", prm, top_files, top_inc))
    ok_all = True
    with cf.ThreadPoolExecutor(max_workers=a.jobs) as ex:
        outs = list(ex.map(lambda c: lv.lint(c[0], c[1], c[2], c[3]), cfgs))
    for (top, prm, _, _), (ok, msg) in zip(cfgs, outs):
        ok_all &= ok
        print(f"{'PASS' if ok else 'FAIL'} {top} {' '.join(f'{k}={v}' for k, v in prm.items())}", flush=True)
        if not ok:
            print(msg[:3000])
    print(f"{len(cfgs)} configurations")
    print("PASS" if ok_all else "FAIL")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
