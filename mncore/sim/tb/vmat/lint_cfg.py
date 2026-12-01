#!/usr/bin/env python3
"""Verilator lint (-Wall) of the WP46 RTL (the matrix on the virtual PEs, VMAT) in its configurations.

    python mncore/sim/tb/vmat/lint_cfg.py

mn_core with VPE = 1 and VMAT = 1: N_MAB 16 / 1, UX 3 / 0, M2 0 / 1, LM_AW 11 / 8; MAT with UX (VPE N_MAB 1);
mn_vpe, mn_mab and mn_mab_mat (VMAT / RUX) on their own. The configurations without VMAT are those of the earlier
WPs (mncore/sim/tb/{mab,mat,vpe,ux}/lint_cfg.py). Prints one line per configuration and PASS / FAIL.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "mncore" / "sim" / "tb" / "mab"))
import lint_cfg as l30  # noqa: E402  (rtl(), lint(); PATH and VERILATOR_ROOT)

M3 = dict(N_PE=4, VPE=1, N_MAB=16, LM_AW=11, FPALU=1, MAU=1, BFN=1, M2=1, SDCLR=1, UX=3)


def main() -> int:
    files, inc = l30.rtl(HERE / "files.txt")
    # the separate units too (UX = 0): the vpe unit's list has them
    vfiles, _ = l30.rtl(ROOT / "mncore" / "sim" / "tb" / "vpe" / "files.txt")
    files = files + [f for f in vfiles if f not in files]
    cfgs = [
        ("mn_core", dict(M3, VMAT=1)),
        ("mn_core", dict(M3, VMAT=1, LM_AW=8)),
        ("mn_core", dict(M3, VMAT=1, M2=0)),
        ("mn_core", dict(M3, VMAT=1, N_MAB=1)),
        ("mn_core", dict(M3, VMAT=1, UX=0)),
        ("mn_core", dict(M3, VMAT=1, UX=0, FPALU=0, BFN=0)),
        ("mn_core", dict(M3, MAT=1, N_MAB=1)),
        ("mn_core", dict(M3)),
        ("mn_vpe", dict(N_MAB=16, LM_AW=11, FPALU=1, MAU=1, BFN=1, BM=1, UX=3, VMAT=1)),
        ("mn_mab", dict(N_PE=4, LM_AW=11, MAT=1, BM=1, VPE=1, LBS=1, UX=3, VMAT=1)),
        ("mn_mab_mat", dict(VMAT=1, RUX=1)),
        ("mn_mab_mat", dict(VMAT=1)),
        ("mn_mab_mat", {}),
    ]
    ok_all = True
    for top, prm in cfgs:
        ok, msg = l30.lint(top, prm, files, inc)
        ok_all &= ok
        print(f"{'PASS' if ok else 'FAIL'} {top} {' '.join(f'{k}={v}' for k, v in prm.items())}", flush=True)
        if not ok:
            print(msg[:3000])
    print("PASS" if ok_all else "FAIL")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
