#!/usr/bin/env python3
"""Run corpus programs on the board with M4 (mn_top_m4, design 0x08) and compare them (WP47).

usage: python mncore/fpga/top_m4/hwrun.py [--list FILE | PROGRAM ...] [--only TEXT] [--quick] [--baud 2000000]
           [--port COMx] [-o results.tsv] [--log FILE] [--no-lock-check] [--window N] [--full-read] [-j N]
           [--rtl-tag TAG] [--build DIR] [--times]

mncore/fpga/top_vpe/hwrun.py (WP34, WP44) for M4: the configuration comes from INFO (topology 1/1/1/N_MAB/4, the
LM depth, the units), the programs are the runs of the regression configuration of M4 (`python
mncore/sim/regress/run.py --vpe 16 --define TB_UX=3 ...`: the official run with the 64-PE probe and the zero-rule
Rust run in build/<configuration>/), and "as rtl" compares with that RTL table. The WP45 memories in INFO (L1BM
2,048, L2BM 32,768) choose the probe and the cache directory (top_vpe/hwrun.py and hwcheck.py call run.py's
configure_unit_depths: build/vpe16_lm11_l1aw11_l2aw15, or vpe1_lm11_l1aw11_l2aw15 for the N_MAB = 1 M4).
--rtl-tag sets the RTL table's tag (default "": simexec.COMMITTED gives the table of the configuration with all the
units, results_m4l2.tsv for the WP45 memories) and --build the build directory of the configuration (default the one
made from INFO). The board must be locked first (contract 06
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
RTL_TAG = [None]               # --rtl-tag; None: from INFO (below)
BUILD = [None]
INFO = [None]                  # the device's last INFO (Device.info, wrapped below)
_info = mnhost.Device.info


def _keep_info(self, *a, **k):
    inf = _info(self, *a, **k)
    INFO[0] = inf
    return inf


mnhost.Device.info = _keep_info


def rtl_tag(units: int, fpalu: int, mau: int, bfn: int, replica: int) -> str:
    """the run.py table of the M4 configuration: the VPE tag and RTL_TAG (--rtl-tag). Without --rtl-tag: "" for a
    device without the matrix (simexec.COMMITTED: results_m4l2.tsv with the WP45 memories, results_vpe16.tsv for
    M3's), and for one with the matrix (INFO flag bit 6) the tag of the regression configuration m4 (WP47:
    --vpe 16 --define TB_UX=3 --define TB_L2SD=1 --define TB_L1AW=11 --define TB_VMAT=1, results_m4.tsv)."""
    tag = RTL_TAG[0]
    if tag is None:
        inf = INFO[0]
        mat = inf is not None and (inf.flags >> 6) & 1
        tag = ""
        if mat:
            mem = regress.unit_depth_defines(inf.space_depth.get(mnhost.SPACES["L1BM"], 0),
                                             inf.space_depth.get(mnhost.SPACES["L2BM"], 0)) \
                if hasattr(regress, "unit_depth_defines") else []
            # the order of all.py's m4 configuration: TB_UX, TB_L2SD, TB_L1AW, TB_VMAT
            order = {"TB_L2SD": 0, "TB_L1AW": 1, "TB_L2AW": 2}
            mem = sorted(mem, key=lambda d: order.get(d.split("=", 1)[0], 9))
            tag = "_TB_UX3" + "".join(f"_{d.replace('=', '')}" for d in mem) + "_TB_VMAT1"
    return _vpe_tag(units, fpalu, mau, bfn, replica) + tag


hv.rtl_tag = rtl_tag
_configure_unit_depths = getattr(regress, "configure_unit_depths", None)


def configure_unit_depths(defines):
    """run.py's (WP45), then --build (the directory of another configuration) when it is given."""
    if _configure_unit_depths:
        _configure_unit_depths(defines)
    if BUILD[0]:
        regress.BUILD = Path(BUILD[0]).resolve()


regress.configure_unit_depths = configure_unit_depths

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
