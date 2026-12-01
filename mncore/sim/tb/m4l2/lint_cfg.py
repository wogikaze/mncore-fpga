#!/usr/bin/env python3
"""Verilator lint (-Wall) of the WP45 RTL (the L2BM in the SDRAM, the L1BM of 2,048 long words) in its configurations.

    python mncore/sim/tb/m4l2/lint_cfg.py [-j N]

mn_core through mn_m4l2_harness (M3's parameters with L2SD = 1, L2_AW = 15, L1_AW = 11) and its variants: DAR,
SDCLR = 0, one MAB (also with L1BS = 1: the L1BM buffers in BSRAM), the separate units (UX 0 / 1), L2SD = 0 with
L1_AW 11 (M3 + the L1BM of 2,048 long words); mn_core with one MAB and L1BS (also with MAT, and L1BS without VPE);
mn_core directly (the BSRAM M2 with L1_AW 11); mn_l2bm on its own with SD = 1 / 0 (AW 15 / 11, RRN 0 / 1 / 2 / 3,
DAR 0 / 1, N_L1B 8 with SD). Prints one line per configuration and PASS / FAIL at the end. The configurations
of WP34 / WP37: mncore/sim/tb/vpe/lint_cfg.py, mncore/sim/tb/m2/lint_cfg.py.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "mncore" / "sim" / "tb" / "vpe"))
from lint_cfg import lint, rtl  # noqa: E402  (WP34's helpers; they put OSS CAD Suite on PATH)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("-j", "--jobs", type=int, default=6)
    a = ap.parse_args()
    files, inc = rtl(HERE / "files.txt")
    vfiles, vinc = rtl(ROOT / "mncore" / "sim" / "tb" / "vpe" / "files.txt")      # the separate units (UX 0)
    l2files = [f for f in files if "/l2bm/" in f or "/recipes/" in f or "/l1bm/" in f or "mn_ux" in f]
    l2files.append("mncore/rtl/l1bm/mn_l1bm_rrn.v")
    cfgs = [("mn_m4l2_harness", {}, files, inc),
            ("mn_m4l2_harness", dict(L2_DAR=1), files, inc),
            ("mn_m4l2_harness", dict(SDCLR=0), files, inc),
            ("mn_m4l2_harness", dict(N_MAB=1), files, inc),
            ("mn_m4l2_harness", dict(N_MAB=1, L1BS=1), files, inc),
            ("mn_m4l2_harness", dict(N_MAB=1, L1BS=1, L2SD=0, L2_AW=11, L1_AW=10), files, inc),
            ("mn_m4l2_harness", dict(L1BS=1), files, inc),
            ("mn_m4l2_harness", dict(L2SD=0, L2_AW=11), files, inc),
            ("mn_m4l2_harness", dict(L2SD=0, L2_AW=11, L1_AW=10), files, inc),
            ("mn_m4l2_harness", dict(L2_AW=11), files, inc),
            ("mn_m4l2_harness", dict(UX=1), vfiles + ["mncore/rtl/fpu/mn_ux_rom.v", "mncore/rtl/fpu/mn_ux.v",
                                                      "mncore/sim/tb/m4l2/mn_m4l2_harness.v"], vinc),
            ("mn_core", dict(N_PE=4, VPE=1, M2=1, N_MAB=16, LM_AW=11, L2SD=1, L2_AW=15, L1_AW=11, SDCLR=1),
             vfiles, vinc),
            ("mn_core", dict(N_PE=4, VPE=1, M2=1, N_MAB=1, LM_AW=11, L2SD=1, L2_AW=15, L1_AW=11, L2_DAR=1),
             vfiles, vinc),
            ("mn_core", dict(N_PE=4, VPE=1, M2=1, N_MAB=16, LM_AW=11, L1_AW=11), vfiles, vinc),
            ("mn_core", dict(N_PE=4, VPE=1, M2=1, N_MAB=1, LM_AW=11, L1_AW=11, L2SD=1, L2_AW=15, L1BS=1), vfiles, vinc),
            ("mn_core", dict(N_PE=4, VPE=1, M2=1, N_MAB=1, LM_AW=11, MAT=1, L1BS=1), vfiles, vinc),
            ("mn_core", dict(N_PE=4, VPE=0, M2=1, LM_AW=8, L1BS=1), vfiles, vinc),
            ("mn_vpe", dict(N_MAB=1, BM=1, L1BS=1), vfiles, vinc)]
    for sd, aw in ((1, 15), (0, 11)):
        for rrn, dar in ((2, 0), (2, 1), (1, 0), (0, 0), (3, 0)):
            cfgs.append(("mn_l2bm", dict(N_L1B=1, AW=aw, L1AW=11, RRN=rrn, DAR=dar, SD=sd), l2files, inc))
    cfgs.append(("mn_l2bm", dict(N_L1B=8, AW=15, L1AW=11, RRN=1, DAR=1, SD=1), l2files, inc))
    cfgs.append(("mn_l2bm", dict(N_L1B=1, AW=12, L1AW=10, RRN=2, DAR=0, SD=1), l2files, inc))
    cfgs.append(("mn_l1bm", dict(N_MAB=16, AW=11, RRN=3, BS=1), l2files, inc))
    cfgs.append(("mn_l1bm", dict(N_MAB=16, AW=11, RRN=1, BS=1), l2files, inc))
    cfgs.append(("mn_l1bm", dict(N_MAB=1, AW=11, RRN=2), l2files, inc))
    ok_all = True
    with cf.ThreadPoolExecutor(max_workers=a.jobs) as ex:
        outs = list(ex.map(lambda c: lint(c[0], c[1], c[2], c[3]), cfgs))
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
