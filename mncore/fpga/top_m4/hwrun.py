#!/usr/bin/env python3
"""Run corpus programs on the board with M4 (mn_top_m4, design 0x08) and compare them (WP47).

usage: python mncore/fpga/top_m4/hwrun.py [--list FILE | PROGRAM ...] [--only TEXT] [--quick] [--baud 2000000]
           [--port COMx] [-o results.tsv] [--log FILE] [--no-lock-check] [--window N] [--full-read] [-j N]
           [--rtl-tag TAG] [--build DIR] [--defines TB_L2SD=1,TB_L1AW=11] [--times]

mncore/fpga/top_vpe/hwrun.py (WP34, WP44) for M4: the configuration comes from INFO (topology 1/1/1/N_MAB/4, the
LM depth, the units), the programs are the runs of the regression configuration of M4 (`python
mncore/sim/regress/run.py --vpe 16 --define TB_UX=3 ...`: the official run with the 64-PE probe and the zero-rule
Rust run in build/<configuration>/), and "as rtl" compares with that RTL table. --rtl-tag sets the table's tag
(default `_TB_UX3`, the M3 configuration that M4 is before WP45 / WP46) and --build the build directory of the
configuration (default the one configure_vpe() makes from INFO). --defines gives the configuration's memory defines
(WP45: TB_L1AW / TB_L2SD / TB_L2AW, run.py configure_unit_depths: the L1BM / L2BM probe and the cache directory,
e.g. build/vpe16_lm11_l1aw11_l2aw15). The board must be locked first (contract 06
section 9): mncore/.board.lock of the main checkout (or $NANO20K_BOARD_LOCK).

The time of each program is split (WP47) into: reset (RESET and its wait), imem (WR_IMEM batches: the
instruction memory windows), dset (WR_MEM: the d set / r lines), exec (RUN and the STATUS polls until idle),
check (HASH_MEM / RD_MEM: the d gets), other. They are printed per program (--times) and summed at the end.
  python mncore/fpga/top_m4/hwrun.py viz/core/benchmarks/mnist_train_step.vsm --port COM6 --times
  python mncore/fpga/top_m4/hwrun.py --list mncore/fpga/top_m3/list_m2.txt --port COM6          # 247, M2 set
  python mncore/fpga/top_m4/hwrun.py --list mncore/fpga/top_m3/list_m2.txt --quick --port COM6  # 15
"""
from __future__ import annotations

import importlib.util
import sys
import time
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("hwrun_vpe", HERE.parent / "top_vpe" / "hwrun.py")
hv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hv)
mnhost = hv.mnhost
regress = hv.regress

hv.DESIGN_ID = 0x08            # mn_top_m4
hv.__doc__ = __doc__
_vpe_tag = hv.rtl_tag
RTL_TAG = ["_TB_UX3"]
BUILD = [None]


def rtl_tag(units: int, fpalu: int, mau: int, bfn: int, replica: int) -> str:
    """the run.py table of the M4 configuration: the VPE tag and RTL_TAG (--rtl-tag)"""
    return _vpe_tag(units, fpalu, mau, bfn, replica) + RTL_TAG[0]


hv.rtl_tag = rtl_tag
_configure_vpe = regress.configure_vpe
MEM_DEFINES: list = []          # --defines: the regression's TB_L1AW / TB_L2SD / TB_L2AW of the configuration (WP45)


def configure_vpe(*args, **kw):
    _configure_vpe(*args, **kw)
    if MEM_DEFINES and hasattr(regress, "configure_unit_depths"):
        regress.configure_unit_depths(MEM_DEFINES)      # WP45: the L1BM / L2BM probe and the cache directory
    if BUILD[0]:
        regress.BUILD = Path(BUILD[0]).resolve()


regress.configure_vpe = configure_vpe

# ------------------------------------------------------------------ the time breakdown (WP47)
TIMES: dict = defaultdict(float)
_CAT = {mnhost.CMD["WR_IMEM"]: "imem", mnhost.CMD["WR_MEM"]: "dset", mnhost.CMD["RD_MEM"]: "check"}
if "HASH_MEM" in mnhost.CMD:
    _CAT[mnhost.CMD["HASH_MEM"]] = "check"
_batch = mnhost.Device.batch
_run = mnhost.Device.run
_wait = mnhost.Device.wait_idle
_reset = mnhost.Device.reset


def _timed_batch(self, reqs, window=4096):
    """Device.batch in runs of one kind (the order of the requests is kept), each timed."""
    out: list = []
    i = 0
    while i < len(reqs):
        cat = _CAT.get(reqs[i][0], "other")
        j = i
        while j < len(reqs) and _CAT.get(reqs[j][0], "other") == cat:
            j += 1
        t0 = time.monotonic()
        out += _batch(self, reqs[i:j], window)
        TIMES[cat] += time.monotonic() - t0
        i = j
    return out


def _timed(fn, cat):
    def w(self, *a, **k):
        t0 = time.monotonic()
        try:
            return fn(self, *a, **k)
        finally:
            TIMES[cat] += time.monotonic() - t0
    return w


mnhost.Device.batch = _timed_batch
mnhost.Device.run = _timed(_run, "exec")
mnhost.Device.wait_idle = _timed(_wait, "exec")
mnhost.Device.reset = _timed(_reset, "reset")
_board_run = hv.board_run
SHOW = [False]
SUMS: dict = defaultdict(float)


def board_run(dev, prep, row, replica, plan):
    TIMES.clear()
    t0 = time.monotonic()
    res = _board_run(dev, prep, row, replica, plan)
    tot = time.monotonic() - t0
    TIMES["other"] += max(0.0, tot - sum(TIMES.values()))
    for k, v in TIMES.items():
        SUMS[k] += v
    if SHOW[0]:
        print("  times: " + ", ".join(f"{k} {TIMES.get(k, 0.0):.2f} s" for k in
                                     ("reset", "imem", "dset", "exec", "check", "other")) +
              f" (total {tot:.2f} s; {prep['path']})", flush=True)
    return res


hv.board_run = board_run


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    for opt, ref in (("--rtl-tag", RTL_TAG), ("--build", BUILD)):
        if opt in argv:
            i = argv.index(opt)
            ref[0] = argv[i + 1]
            del argv[i:i + 2]
    if "--defines" in argv:
        i = argv.index("--defines")
        MEM_DEFINES[:] = [d for d in argv[i + 1].split(",") if d]
        del argv[i:i + 2]
    if "--times" in argv:
        argv.remove("--times")
        SHOW[0] = True
    rc = hv.main(argv)
    print("# time breakdown (all programs): " + ", ".join(f"{k} {SUMS.get(k, 0.0):.1f} s" for k in
                                                          ("reset", "imem", "dset", "exec", "check", "other")),
          flush=True)
    return rc


if __name__ == "__main__":
    sys.exit(main())
