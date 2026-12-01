#!/usr/bin/env python3
"""Mutation check of the WP20 tests: each mutation must make the core unit test fail.

    python mncore/sim/tb/core/mutate.py [--only NAME,...] [-j 6] [--corpus] [--sim iverilog|verilator]

Every mutation changes one line of mn_pe_core.v or mn_core.v (a copy in build/mut/<name>/),
recompiles tb_core and runs mncore/sim/tb/core/fixed/all.scr. With --corpus the corpus
regression (mncore/sim/regress/run.py --skip-official --vvp ...) runs on the mutant too.
Prints one line per mutation: detected (with the number of failed checks) or NOT DETECTED.
--sim verilator (WP43): the mutants are built with Verilator (mncore/sim/verilator/vl.py) and the corpus
regression runs on that build (run.py --sim-bin).
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "mncore" / "tools"))
import simrun  # noqa: E402  (also puts OSS CAD Suite on PATH)
sys.path.insert(0, str(ROOT / "mncore" / "sim" / "verilator"))
import vl  # noqa: E402  (WP43)

SIM = {"sim": "iverilog", "jobs": None}

PE = "mncore/rtl/pe/mn_pe_core.v"
CORE = "mncore/rtl/core/mn_core.v"

# (name, file, old text, new text, what it breaks)
# (WP30 changed some of the lines of mn_pe_core.v; the mutations below follow the new text.)
MUTATIONS = [
    ("alu_result_bit", PE, "wire [127:0] alu_z  = xpe_q ? xz_z : alu_int ? int_z : fp_z;",
     "wire [127:0] alu_z  = (xpe_q ? xz_z : alu_int ? int_z : fp_z) ^ 128'h1;", "ALU result to the memories"),
    ("mau_result_bit", PE, ".clk(clk), .we(mau_ov), .waddr(mau_tag), .wdata({mau_f, mau_z}),",
     ".clk(clk), .we(mau_ov), .waddr(mau_tag), .wdata({mau_f, mau_z ^ {1'b1, 127'd0}}),",
     "MAU result to the memories"),
    ("alu_flags", PE, "wire [3:0]   alu_f  = xpe_q ? 4'd0 : alu_int ? int_f : fp_f;",
     "wire [3:0]   alu_f  = xpe_q ? 4'd0 : alu_int ? {int_f[0], int_f[3:1]} : fp_f;", "ALU flags to $omr"),
    ("mau_flags", PE, ".clk(clk), .we(mau_ov), .waddr(mau_tag), .wdata({mau_f, mau_z}),",
     ".clk(clk), .we(mau_ov), .waddr(mau_tag), .wdata({4'hf, mau_z}),", "MAU flags to $omr"),
    ("aluf_no_flush", PE, "wire [127:0] aluf_wd = (zf_en & (zf_sel == 2'b01)) ? (alu_z & zf_mask) : alu_z;",
     "wire [127:0] aluf_wd = alu_z;", "zero flush of $aluf"),
    ("mauf_no_flush", PE,
     "wire [127:0] mauf_wd = (zf_en & (zf_sel == 2'b00)) ? (maub_rd[127:0] & zf_mask) : maub_rd[127:0];",
     "wire [127:0] mauf_wd = maub_rd[127:0];", "zero flush of $mauf"),
    ("noforward_ignored", PE, "wire         fwd_on  = acc & ~unsup_q & ~rdo_q & ~d_noforward;",
     "wire         fwd_on  = acc & ~unsup_q & ~rdo_q;", "noforward"),
    ("aluf_cycle", PE, "assign f_wa = coll_c;", "assign f_wa = coll_c + 2'd1;", "$aluf entry per cycle"),
    ("alu_xy_swap", PE, ".imm32(d_imm32), .x(px), .y(py),", ".imm32(d_imm32), .x(py), .y(px),",
     "ALU operand ports"),
    ("mau_c_zero", PE, ".a_bus(pa), .b_bus(pb), .c_bus(pc),", ".a_bus(pa), .b_bus(pb), .c_bus(128'd0),",
     "MAU input c"),
    ("no_y_gather", PE, "alu_act & two_in, alu_act & ~d_is_imm};", "1'b0, alu_act & ~d_is_imm};",
     "gathering of ALU input y"),
    ("msb1", PE, "wire       fmsb = (gcode == 4'd8);", "wire       fmsb = 1'b0;", "$msb1"),
    ("peid", PE, "wire [5:0] v_peid = {v_mab, pos_p};", "wire [5:0] v_peid = 6'd1;", "$peid"),
    ("rd_use_lm1", PE, "(s == 4'd3) ? 4'b0100 : (s == 4'd4) ? 4'b1000 : 4'd0;",
     "(s == 4'd3) ? 4'b0100 : (s == 4'd4) ? 4'b0000 : 4'd0;", "rd_use of LM1"),
    ("l1bm_allowed", PE, "wire u_l1  = ~BX & d_grp[MN_J_GRP_L1BM];", "wire u_l1  = 1'b0;", "E_UNSUPPORTED of L1BM"),
    ("mask_not_checked", PE, "wire [425:0] jw_lsu = (ph == P_IDLE) ? jw_chk :",
     "wire [425:0] jw_lsu = (ph == P_IDLE) ? jw :", "E_RANGE of a write stopped by the mask"),
    ("unsup_executes", PE, "wire [425:0] jw_nul = {2'b00, jw[423:0]};", "wire [425:0] jw_nul = jw;",
     "no write by an unsupported word"),
    ("ll10_executed", CORE, "if (e_ll == 2'b10) begin", "if (1'b0) begin", "E_DECODE of ll = 10"),
    ("range_info", CORE, "info   <= (pe_st == 2'd1) ? pc : {9'd0, pe_field};\n                            s      <= S_IDLE;",
     "info   <= (pe_st == 2'd1) ? pc + 16'd1 : {9'd0, pe_field};\n                            s      <= S_IDLE;",
     "E_RANGE word number"),
    ("no_clear", CORE, "clr    <= (CLEAR != 0) && !VP;", "clr    <= 1'b0;", "clear of the PE state after reset"),
    ("run_lost_in_clear", CORE, "if (run_start) run_pend <= 1'b1;", "if (1'b0) run_pend <= 1'b1;",
     "RUN that arrives during the clear"),
]


def run_mutation(m, corpus: bool):
    name, path, old, new, what = m
    src = (ROOT / path).read_text(encoding="utf-8")
    if src.count(old) != 1:
        return name, what, f"BAD MUTATION (the text occurs {src.count(old)} times)"
    mdir = HERE / "build" / "mut" / name
    mdir.mkdir(parents=True, exist_ok=True)
    (mdir / Path(path).name).write_text(src.replace(old, new), encoding="utf-8", newline="\n")
    files, cfg = simrun.parse_files("core")
    files = [(mdir / Path(path).name).as_posix() if f == path else f for f in files]
    st, out, built = vl.compile_run(SIM["sim"], files, cfg, ["+quiet"], mdir, jobs=SIM["jobs"])
    if st != "ok":
        return name, what, "COMPILE ERROR " + out[-300:]
    last = [ln for ln in out.splitlines() if ln.startswith(("PASS", "FAIL"))]
    verdict = last[-1] if last else "no verdict"
    res = "NOT DETECTED" if verdict.startswith("PASS") else f"detected ({verdict})"
    if corpus:
        how = ["--vvp", built] if SIM["sim"] == "iverilog" else ["--sim-bin", built]
        r = subprocess.run([sys.executable, str(ROOT / "mncore" / "sim" / "regress" / "run.py"), "--skip-official"]
                           + how + ["-j", "4"], cwd=ROOT, capture_output=True, text=True)
        tail = [ln for ln in r.stdout.splitlines() if "pass" in ln.lower() and "/" in ln]
        res += f"; corpus: {tail[-1] if tail else '?'}"
    return name, what, res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--only")
    ap.add_argument("-j", "--jobs", type=int, default=6)
    ap.add_argument("--corpus", action="store_true")
    ap.add_argument("--sim", choices=("iverilog", "verilator"), default="iverilog")
    a = ap.parse_args(argv)
    SIM.update(sim=a.sim, jobs=max(1, (os.cpu_count() or 4) // a.jobs))
    only = set(a.only.split(",")) if a.only else None
    muts = [m for m in MUTATIONS if not only or m[0] in only]
    bad = 0
    with cf.ThreadPoolExecutor(max_workers=a.jobs) as ex:
        for name, what, res in ex.map(lambda m: run_mutation(m, a.corpus), muts):
            print(f"{name:<20} {what:<40} {res}", flush=True)
            bad += not res.startswith("detected")
    print(f"{len(muts) - bad}/{len(muts)} mutations detected")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
