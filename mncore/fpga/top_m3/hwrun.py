#!/usr/bin/env python3
"""Run corpus programs on the board with M3 (mn_top_m3, design 0x07) and compare them (WP39, WP44).

usage: python mncore/fpga/top_m3/hwrun.py [--list FILE | PROGRAM ...] [--only TEXT] [--quick] [--baud 2000000]
           [--port COMx] [-o results.tsv] [--log FILE] [--no-lock-check] [--window N] [--full-read] [-j N]

mncore/fpga/top_vpe/hwrun.py (WP34) for M3: the configuration comes from INFO (topology 1/1/1/N_MAB/4, the
LM depth, the units), the programs are the runs of `python mncore/sim/regress/run.py --vpe N_MAB --define
TB_UX=3` (build/vpe<N_MAB>_lm<LM_AW>/: the official run with the 64-PE probe and the zero-rule Rust run),
and "as rtl" compares with that RTL table (results_TB_UX3.tsv; with L2MV = 0 results_TB_L2MV0_TB_UX3.tsv).
The board must be locked first (contract 06 section 9): mncore/.board.lock of the main checkout (or
$NANO20K_BOARD_LOCK).

WP44: M3 with HASH = 1 (the default of build.py) has HASH_MEM: the probe is compared on the board by the
CRC-64 of each range (only the ranges that differ from both the official and the Rust run are read), the
commands between RUNs go out in batches (--window, default 4096), and the plans and comparisons run in -j
worker processes. --full-read reads everything (as before; also on WP39's M3 without HASH_MEM). --quick:
the shortest program per corpus group and RTL class of the list (as all.py --quick).
  python mncore/fpga/top_m3/hwrun.py --list mncore/fpga/top_m3/list_m2.txt --port COM6            # 247, M2 set
  python mncore/fpga/top_m3/hwrun.py --list mncore/fpga/top_m3/list_m2.txt --quick --port COM6    # 15
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("hwrun_vpe", HERE.parent / "top_vpe" / "hwrun.py")
hv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hv)

hv.DESIGN_ID = 0x07            # mn_top_m3: the units on the shared unit, mn_core UX = 3
hv.__doc__ = __doc__
_vpe_tag = hv.rtl_tag


def rtl_tag(units: int, fpalu: int, mau: int, bfn: int, replica: int) -> str:
    """the run.py table of the same configuration: the VPE tag and TB_UX=3"""
    return _vpe_tag(units, fpalu, mau, bfn, replica) + "_TB_UX3"


hv.rtl_tag = rtl_tag

if __name__ == "__main__":
    sys.exit(hv.main())
