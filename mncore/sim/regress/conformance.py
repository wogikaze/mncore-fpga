#!/usr/bin/env python3
"""WP40: the conformance picture of every configuration (docs/conformance.md and docs/ja/conformance.md).

usage: python mncore/sim/regress/conformance.py [--check] [--hw NAME=TABLE ...]
       python mncore/sim/regress/conformance.py --collect [--config NAME,...]

Default: reads only committed files and writes the two documents.
  - the regression tables of the simulation configurations of all.py (mncore/sim/regress/results*.tsv) and the
    RTL tables of the board configurations (results_m2_board*.tsv, results_vpe16_v64*.tsv);
  - the hardware tables under mncore/fpga/*/logs/ (HW below; --hw NAME=TABLE replaces the table of one entry,
    e.g. --hw M3=mncore/fpga/top_m3/logs/<new run>.tsv after WP44), the nextpnr logs / summaries of their
    bitstreams and the demo logs mncore/demo/logs/*.log;
  - mncore/tools/golden/corpus.tsv (corpus groups, which programs the official tools ran);
  - conformance_evidence.tsv (next to this script): the E_RANGE causes and the per-long-word evidence of the
    mismatches, written by --collect.
  Every program of every table goes to exactly one class (CLASSES). A mismatch is "explained" only by a
  mechanical rule (classify()); otherwise it is "mismatch: unknown" and the documents list it.
--check: compares the documents with what the files give; exit 1 when they differ (nothing is written).
--collect: needs the run.py job directories (build/<configuration>/<program>/: official.ndmp, rust.ndmp,
  rust.log, rust.status, rtl<tag>.ndmp, official.asm), i.e. after `python mncore/sim/regress/all.py`. For the
  rows of the committed tables that stop with E_RANGE or mismatch, it writes conformance_evidence.tsv: the
  capacity that the reduced Rust names (or the decoded m word), and for mismatches the long words where the
  RTL differs from the official, from the reduced Rust, and the official from the reduced Rust.
"""
from __future__ import annotations

import argparse
import csv
import importlib
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
EVIDENCE = HERE / "conformance_evidence.tsv"
DOCS = {"en": ROOT / "docs" / "conformance.md", "ja": ROOT / "docs" / "ja" / "conformance.md"}
CORPUS = ROOT / "mncore" / "tools" / "golden" / "corpus.tsv"
DEVICE_LUT4 = 20736

# ------------------------------------------------------------------------------------------- configurations
# The 8 simulation configurations of all.py (the arguments must equal all.CONFIGS; checked in main()).
# rule: closed = the programs are selected so that their data stays in the implemented PEs (reference: the
# official); zero = the official cut to the implemented units, or the reduced-topology Rust run when the data
# crosses into missing units (contract 06 section 3); replica = REPLICA=1, the reference is the official.
SIM = [
    dict(name="pes1", table="results.tsv", args=[], rule="closed", wp="WP20, WP35", pes="1", lm="512",
         units={"en": "integer ALU, MAU, FP ALU (FPALU 1), bfn (needs 4 PEs)",
                "ja": "整数 ALU、MAU、FP ALU（FPALU 1）、bfn（4 PE が要る）"},
         sel={"en": "corpus `pe1 = yes`: PE-only programs, LM below 256 long words, no run-time LM address",
              "ja": "コーパスの `pe1 = yes`: PE だけ、LM 256 長語未満、実行時の LM 番地なし"},
         fit={"en": "fits: LUT4 71.1 % (WP35, the merged FPALU 1 design; its board log is not committed)",
              "ja": "載る: LUT4 71.1 %（WP35 の FPALU 1 の版。その実機のログはコミットされていない）"}),
    dict(name="pes4", table="results_mab.tsv", args=["--pes", "4"], rule="closed", wp="WP30", pes="4 (1 MAB)",
         lm="256",
         units={"en": "integer ALU, MAU, FP ALU, bfn", "ja": "整数 ALU、MAU、FP ALU、bfn"},
         sel={"en": "the same 260 programs as pes1", "ja": "pes1 と同じ 260 本"},
         fit={"en": "does not fit as one bitstream (yosys 105 %, WP30); boards A / B split the units",
              "ja": "1 本には載らない（yosys 105 %、WP30）。実機は A / B に分ける"}),
    dict(name="mat", table="results_mat.tsv", args=["--pes", "4", "--matrix", "--define", "TB_MAT=1"],
         rule="closed", wp="WP36", pes="4 (1 MAB)", lm="256",
         units={"en": "pes4 + matrix registers and matrix MAU (MAT 1)", "ja": "pes4 + 行列レジスタと行列 MAU（MAT 1）"},
         sel={"en": "programs left out of pe1 only for the matrix group",
              "ja": "行列の群だけの理由で pe1 から外された本"},
         fit={"en": "does not fit with MAU / FP ALU (WP36); board M1 has FPALU 0, MAU 0, BFN 1, MAT 1",
              "ja": "MAU / FP ALU と一緒には載らない（WP36）。実機 M1 は FPALU 0、MAU 0、BFN 1、MAT 1"}),
    dict(name="m2", table="results_m2.tsv", args=["--m2"], rule="zero", wp="WP37", pes="4 (1 MAB)", lm="256",
         units={"en": "pes4 + L1BM (1,024) + L2BM (2,048) + MV + PDM / DRAM",
                "ja": "pes4 + L1BM（1,024）+ L2BM（2,048）+ MV + PDM / DRAM"},
         sel={"en": "programs left out of pe1 for the L1BM / L2BM / MV groups (not matrix)",
              "ja": "L1BM / L2BM / MV の群の理由で pe1 から外された本（行列なし）"},
         fit={"en": "does not fit (with the MAU alone: yosys 95.6 %, WP37); boards M2a, mnrun set",
              "ja": "載らない（MAU だけでも yosys 95.6 %、WP37）。実機は M2a、mnrun の組"}),
    dict(name="m2rep", table="results_m2_replica.tsv", args=["--m2", "--define", "TB_REPLICA=1"], rule="replica",
         zero_of="m2", wp="WP37", pes="4 (1 MAB)", lm="256",
         units={"en": "m2 with the replica rule (REPLICA 1)", "ja": "m2 を複製規則（REPLICA 1）で"},
         sel={"en": "the m2 set", "ja": "m2 と同じ本"},
         fit={"en": "does not fit (as m2); board M2aR", "ja": "載らない（m2 と同じ）。実機は M2aR"}),
    dict(name="vpe1", table="results_vpe1.tsv", args=["--vpe", "1", "--m2"], rule="zero", wp="WP34",
         pes="4 (1 virtual MAB)", lm="2,048",
         units={"en": "virtual PEs (state in the SDRAM), all units of m2", "ja": "仮想 PE（状態は SDRAM）、m2 の全ユニット"},
         sel={"en": "the m2 set", "ja": "m2 と同じ本"},
         fit={"en": "does not fit (yosys 126.6 %, WP34)", "ja": "載らない（yosys 126.6 %、WP34）"}),
    dict(name="vpe16", table="results_vpe16.tsv", args=["--vpe", "16"], rule="zero", wp="WP34", pes="64 (16 MABs)",
         lm="2,048",
         units={"en": "virtual PEs, all units but the matrix (separate units)",
                "ja": "仮想 PE、行列を除く全ユニット（演算器は別々）"},
         sel={"en": "every program the official emulator ran", "ja": "公式エミュレータが実行できた全本"},
         fit={"en": "does not fit (yosys 130.7 %, WP39 with UX 0); boards V64 / V64L1 carry subsets",
              "ja": "載らない（yosys 130.7 %、WP39 の UX 0）。実機 V64 / V64L1 は一部のユニット"}),
    dict(name="m3", table="results_vpe16_ux3.tsv", args=["--vpe", "16", "--define", "TB_UX=3"], rule="zero",
         wp="WP39", pes="64 (16 MABs)", lm="2,048",
         units={"en": "vpe16 with the shared micro-coded unit mn_ux (UX 3): all units but the matrix",
                "ja": "vpe16 を共有の演算器 mn_ux（UX 3）で: 行列を除く全ユニット"},
         sel={"en": "every program the official emulator ran", "ja": "公式エミュレータが実行できた全本"},
         fit={"en": "fits: board M3, LUT4", "ja": "載る: 実機 M3、LUT4"},
         res=["mncore/fpga/top_m3/logs/nextpnr_m3h.log"]),
    dict(name="m4mat", table="results_m4mat.tsv",
         args=["--vpe", "16", "--matrix", "--define", "TB_UX=3", "--define", "TB_VMAT=1"], rule="zero",
         wp="WP46", pes="64 (16 MABs)", lm="2,048",
         units={"en": "m3 with the matrix registers of the 16 MABs in the SDRAM (VMAT 1)",
                "ja": "m3 に 16 MAB の行列レジスタ（SDRAM、VMAT 1）を足したもの"},
         sel={"en": "the programs the official emulator ran that have the matrix group",
              "ja": "公式エミュレータが実行できた本のうち行列の群を持つもの"},
         fit={"en": "M4 (WP47): not placed yet", "ja": "M4（WP47）: 配置はまだ"}),
    dict(name="m4l2", table="results_m4l2.tsv",
         args=["--vpe", "16", "--define", "TB_UX=3", "--define", "TB_L2SD=1", "--define", "TB_L1AW=11"], rule="zero",
         wp="WP45", pes="64 (16 MABs)", lm="2,048",
         units={"en": "m3 with the L2BM in the SDRAM (L2SD 1, the chip's 32,768 long words) and the L1BM of 2,048 "
                      "long words",
                "ja": "m3 の L2BM を SDRAM に（L2SD 1、チップと同じ 32,768 長語）、L1BM を 2,048 長語に"},
         sel={"en": "every program the official emulator ran", "ja": "公式エミュレータが実行できた全本"},
         fit={"en": "the memories of M4 (WP47's board design; yosys estimate in mncore/status/WP-45.md)",
              "ja": "M4 の記憶（実機は WP47。yosys の見積もりは mncore/status/WP-45.md）"}),
    dict(name="m4", table="results_m4.tsv",
         args=["--vpe", "16", "--define", "TB_UX=3", "--define", "TB_L2SD=1", "--define", "TB_L1AW=11",
               "--define", "TB_VMAT=1"], rule="zero",
         wp="WP47", pes="64 (16 MABs)", lm="2,048",
         units={"en": "M4: m4l2 (L2BM in the SDRAM, L1BM 2,048) with the matrix of the 16 MABs (VMAT 1): every unit",
                "ja": "M4: m4l2（L2BM を SDRAM に、L1BM 2,048）に 16 MAB の行列（VMAT 1）: 全ユニット"},
         sel={"en": "every program the official emulator ran", "ja": "公式エミュレータが実行できた全本"},
         fit={"en": "board M4 (WP47)", "ja": "実機 M4（WP47）"}),
]

# The hardware runs (committed tables). rtl: the committed RTL table of the same configuration (the board's
# result is compared with it here); None: the table's own vs_rtl column (recorded at run time against the RTL
# table of that configuration, not committed). topo: the simulation configuration with the same topology
# (E_RANGE causes). zero_rtl: replica rule only, the zero-rule RTL table of the same units.
HW = [
    dict(name="1PE-F0", wp="WP21", table="mncore/fpga/top_1pe/logs/hw_stage1_FPALU0.tsv", rtl=None, topo="pes1",
         rule="closed", pes="1", lm="512", units={"en": "integer ALU, MAU", "ja": "整数 ALU、MAU"},
         res=["mncore/fpga/top_1pe/logs/nextpnr_FPALU0.log"]),
    dict(name="1PE-F3", wp="WP21", table="mncore/fpga/top_1pe/logs/hw_stage2_FPALU3.tsv", rtl=None, topo="pes1",
         rule="closed", pes="1", lm="512",
         units={"en": "integer ALU, MAU, FP ALU without floor / ftoi / fmax / fmin (FPALU 3)",
                "ja": "整数 ALU、MAU、floor / ftoi / fmax / fmin を除く FP ALU（FPALU 3）"},
         res=["mncore/fpga/top_1pe/logs/nextpnr_FPALU3.log"]),
    dict(name="MAB-A", wp="WP30", table="mncore/fpga/top_mab/logs/hw_A_FPALU0_MAU1_BFN0.tsv", rtl=None, topo="pes4",
         rule="closed", pes="4", lm="256", units={"en": "integer ALU, MAU", "ja": "整数 ALU、MAU"},
         res=["mncore/fpga/top_mab/logs/nextpnr_A_FPALU0_MAU1_BFN0.log"]),
    dict(name="MAB-A (WP37)", wp="WP37", table="mncore/fpga/top_m2/logs/hw_mabA_wp37_FPALU0_MAU1_BFN0.tsv",
         rtl=None, same_as="MAB-A", topo="pes4", rule="closed", pes="4", lm="256",
         units={"en": "integer ALU, MAU (the WP37 RTL)", "ja": "整数 ALU、MAU（WP37 の RTL）"},
         res=["mncore/fpga/top_m2/logs/nextpnr_mabA_wp37.log"]),
    dict(name="MAB-B", wp="WP30", table="mncore/fpga/top_mab/logs/hw_B_FPALU3_MAU0_BFN1.tsv", rtl=None, topo="pes4",
         rule="closed", pes="4", lm="256",
         units={"en": "integer ALU, FP ALU (FPALU 3), bfn", "ja": "整数 ALU、FP ALU（FPALU 3）、bfn"},
         res=["mncore/fpga/top_mab/logs/nextpnr_B_FPALU3_MAU0_BFN1.log"]),
    dict(name="M1", wp="WP36", table="mncore/fpga/top_mab/logs/hw_M1_FPALU0_MAU0_BFN1_MAT1.tsv", rtl=None,
         topo="pes4", rule="closed", pes="4", lm="256",
         units={"en": "integer ALU, bfn, matrix", "ja": "整数 ALU、bfn、行列"},
         res=["mncore/fpga/top_mab/logs/nextpnr_M1_FPALU0_MAU0_BFN1_MAT1.log"]),
    dict(name="M1 (matrix set)", wp="WP36", table="mncore/fpga/top_mab/logs/hw_M1_FPALU0_MAU0_BFN1_MAT1_mat.tsv",
         rtl=None, topo="mat", rule="closed", pes="4", lm="256",
         units={"en": "as M1, on the mat programs", "ja": "M1 で mat の本"},
         res=["mncore/fpga/top_mab/logs/nextpnr_M1_FPALU0_MAU0_BFN1_MAT1.log"]),
    dict(name="M2a", wp="WP37", table="mncore/fpga/top_m2/logs/hw_M2a_FPALU0_MAU0_BFN0.tsv",
         rtl="results_m2_board.tsv", topo="m2", rule="zero", pes="4", lm="256",
         units={"en": "integer ALU, L1BM, L2BM, MV", "ja": "整数 ALU、L1BM、L2BM、MV"},
         res=["mncore/fpga/top_m2/logs/nextpnr_M2a_sdr54.log"]),
    dict(name="M2a (LED design)", wp="WP37", table="mncore/fpga/top_m2/logs/hw_M2a_final_list45.tsv",
         rtl="results_m2_board.tsv", topo="m2", rule="zero", pes="4", lm="256",
         units={"en": "as M2a (the final LED design), 45 programs", "ja": "M2a（LED の方針の最終版）で 45 本"},
         res=["mncore/fpga/top_m2/logs/nextpnr_M2a_led.log"]),
    dict(name="M2aR", wp="WP37", table="mncore/fpga/top_m2/logs/hw_M2aR_FPALU0_MAU0_BFN0_REPLICA1.tsv",
         rtl="results_m2_board_replica.tsv", zero_rtl="results_m2_board.tsv", topo="m2", rule="replica", pes="4",
         lm="256", units={"en": "M2a with the replica rule", "ja": "M2a の複製規則版"},
         res=["mncore/fpga/top_m2/logs/nextpnr_M2aR_led.log"]),
    dict(name="V64", wp="WP34", table="mncore/fpga/top_vpe/logs/hw_V64.tsv", rtl="results_vpe16_v64.tsv",
         topo="vpe16", rule="zero", pes="64", lm="2,048",
         units={"en": "virtual PEs, integer ALU only", "ja": "仮想 PE、整数 ALU だけ"},
         res=["mncore/fpga/top_vpe/logs/nextpnr_V64.log"]),
    dict(name="V64L1", wp="WP34", table="mncore/fpga/top_vpe/logs/hw_V64L1.tsv", rtl="results_vpe16_v64l1.tsv",
         topo="vpe16", rule="zero", pes="64", lm="2,048",
         units={"en": "V64 + L1BM (16 MABs)", "ja": "V64 + L1BM（16 MAB）"},
         res=["mncore/fpga/top_vpe/logs/nextpnr_V64L1.log"]),
    dict(name="mnrun set", wp="WP38", table="mncore/fpga/multi/logs/hw_regress_zero.tsv", rtl="results_m2.tsv",
         topo="m2", rule="zero", pes="4", lm="256", planned=True,
         units={"en": "members M2a / MAU / MAUF3 / L1MAU, switched by mnrun.py",
                "ja": "メンバー M2a / MAU / MAUF3 / L1MAU を mnrun.py が切り替える"},
         res=["mncore/fpga/multi/logs/summary_M2a.txt", "mncore/fpga/multi/logs/summary_MAU.txt",
              "mncore/fpga/multi/logs/summary_MAUF3.txt", "mncore/fpga/multi/logs/summary_L1MAU.txt"]),
    dict(name="mnrun set (d get check)", wp="WP38", table="mncore/fpga/multi/logs/hw_gets_check.tsv",
         rtl="results_m2.tsv", topo="m2", rule="zero", pes="4", lm="256", planned=True,
         units={"en": "the mnrun set after the d get change, 10 programs",
                "ja": "d get の変更の後の mnrun の組で 10 本"},
         res=[]),
    dict(name="M3", wp="WP39, WP44", table="mncore/fpga/top_m3/logs/hw_m3h_m2_all.tsv", rtl="results_vpe16_ux3.tsv",
         topo="m3", rule="zero", pes="64", lm="2,048",
         units={"en": "64 virtual PEs, all units but the matrix (shared unit); HASH_MEM (WP44)",
                "ja": "仮想 PE 64、行列を除く全ユニット（共有の演算器）。HASH_MEM（WP44）"},
         res=["mncore/fpga/top_m3/logs/nextpnr_m3h.log"]),
    dict(name="M3 (64-PE set)", wp="WP44", table="mncore/fpga/top_m3/logs/hw_m3h_vpe16_all.tsv",
         rtl="results_vpe16_ux3.tsv", topo="m3", rule="zero", pes="64", lm="2,048",
         units={"en": "M3, every program of the 64-PE regression (results_vpe16_ux3.tsv)",
                "ja": "M3 で 64 PE の回帰の全本（results_vpe16_ux3.tsv）"},
         res=["mncore/fpga/top_m3/logs/nextpnr_m3h.log"]),
    dict(name="M3 (FizzBuzz)", wp="WP39", table="mncore/fpga/top_m3/logs/hw_m3_fizzbuzz.tsv",
         rtl="results_vpe16_ux3.tsv", topo="m3", rule="zero", pes="64", lm="2,048",
         units={"en": "M3, problems/challenge/20.fizzbuzz/answer.vsm", "ja": "M3 で problems/challenge/20.fizzbuzz/answer.vsm"},
         res=["mncore/fpga/top_m3/logs/nextpnr_m3.log"]),
    dict(name="M4", wp="WP47", table="mncore/fpga/top_m4/logs/hw_m4_m2_all.tsv", rtl="results_m4.tsv",
         topo="m4", rule="zero", pes="64", lm="2,048",
         units={"en": "64 virtual PEs, every unit with the matrix (VMAT), L2BM in the SDRAM, L1BM 2,048; one 27 MHz clock",
                "ja": "仮想 PE 64、行列（VMAT）を含む全ユニット、L2BM を SDRAM に、L1BM 2,048。27 MHz の 1 クロック"},
         res=["mncore/fpga/top_m4/logs/nextpnr_m4.log"]),
    dict(name="M4 (mnist_train_step)", wp="WP47", table="mncore/fpga/top_m4/logs/hw_m4_mnist.tsv", rtl="results_m4.tsv",
         topo="m4", rule="zero", pes="64", lm="2,048",
         units={"en": "M4, viz/core/benchmarks/mnist_train_step.vsm (1,395 words)",
                "ja": "M4 で viz/core/benchmarks/mnist_train_step.vsm（1,395 語）"},
         res=["mncore/fpga/top_m4/logs/nextpnr_m4.log"]),
]
# Committed hardware logs that are not counted (superseded runs, partial runs merged into another table).
HW_NOT_COUNTED = [
    ("mncore/fpga/top_1pe/logs/hw_stage1_FPALU0_wp20rtl.tsv",
     {"en": "the first 1PE-F0 run (WP20 RTL); superseded by hw_stage1_FPALU0.tsv",
      "ja": "1PE-F0 の最初の実行（WP20 の RTL）。hw_stage1_FPALU0.tsv で置き換え"}),
    ("mncore/fpga/top_m3/logs/hw_m3_m2_c.tsv",
     {"en": "the last part of the M3 run; merged into hw_m3_m2_all.tsv",
      "ja": "M3 の実行の最後の部分。hw_m3_m2_all.tsv にまとめた"}),
    ("mncore/fpga/top_m3/logs/hw_m3a_fizzbuzz.tsv",
     {"en": "the 11-26 M3 (LUT4 79.6 %), superseded by the final M3",
      "ja": "11-26 の M3（LUT4 79.6 %）。最終版で置き換え"}),
    ("mncore/fpga/top_m3/logs/hw_m3_m2_all.tsv",
     {"en": "the WP39 run of the M2 set (M3 without HASH_MEM, every d get read, 9,074 s); superseded by "
            "hw_m3h_m2_all.tsv (WP44, the same classes on every program)",
      "ja": "WP39 の M2 の本の実行（HASH_MEM のない M3、d get をすべて読む、9,074 秒）。hw_m3h_m2_all.tsv"
            "（WP44、全本で同じ分類）で置き換え"}),
    ("mncore/fpga/top_m3/logs/hw_m3h_quick.tsv",
     {"en": "WP44: hwrun.py --quick (15 programs of the M2 set); the same rows as hw_m3h_m2_all.tsv",
      "ja": "WP44: hwrun.py --quick（M2 の本の 15 本）。hw_m3h_m2_all.tsv と同じ行"}),
    ("mncore/fpga/top_m3/logs/hw_m3h_m2_cold.tsv",
     {"en": "WP44: the M2 set again without the plan caches (the time of a first run); the same rows as "
            "hw_m3h_m2_all.tsv",
      "ja": "WP44: M2 の本を計画のキャッシュなしでもう一度（最初の回の時間）。hw_m3h_m2_all.tsv と同じ行"}),
    ("mncore/fpga/top_m3/logs/hw_m3h_fullread25.tsv",
     {"en": "WP44: hwrun.py --full-read on 25 programs (every d get read); the same rows as hw_m3h_m2_all.tsv",
      "ja": "WP44: 25 本を hwrun.py --full-read で（d get をすべて読む）。hw_m3h_m2_all.tsv と同じ行"}),
    ("mncore/fpga/top_m3/logs/hw_m3_quick15_before_w0.tsv",
     {"en": "WP44 timing: the 15 programs of --quick on the WP39 M3 with the host tools of before WP44",
      "ja": "WP44 の時間の測定: --quick の 15 本を WP39 の M3 で、WP44 の前のホストのツールで"}),
    ("mncore/fpga/top_m3/logs/hw_m3_quick15_before_wp43w4096.tsv",
     {"en": "WP44 timing: as hw_m3_quick15_before_w0.tsv with WP43's --window 4096",
      "ja": "WP44 の時間の測定: hw_m3_quick15_before_w0.tsv を WP43 の --window 4096 で"}),
    ("mncore/fpga/top_m3/logs/hw_m3_quick15_batched.tsv",
     {"en": "WP44 timing: the 15 programs on the WP39 M3 (no HASH_MEM) with WP44's batches (full read)",
      "ja": "WP44 の時間の測定: 15 本を WP39 の M3（HASH_MEM なし）で、WP44 のまとめ送り（全読み出し）で"}),
]

# Value pairs (RTL / reduced Rust, 64-bit long words) of known divergences of the reduced-topology Rust run.
KNOWN_RUST = {
    ("ceb145a2cec7ef10", "ceb145a3cec7ef10"): {
        "en": "fvfma with e on y: the reduced Rust is 1 ULP off (divergences.md entry 27; contract 06 §1, WP34)",
        "ja": "y に e を付けた fvfma: 縮小 Rust が 1 ULP ずれる（divergences.md の 27、契約 §1、WP34）"},
}

# What an E_UNSUPPORTED field means when the table's detail does not say (j_flat.yaml / m.yaml names).
FIELD_WHAT = {
    "pe_mauc_enfma": {"en": "vector MAU (no MAU in the bitstream)", "ja": "ベクトル MAU（ビットストリームに MAU なし）"},
    "pe_mauc_mw": {"en": "?mwrite (no matrix registers)", "ja": "?mwrite（行列レジスタなし）"},
    "pe_mauc_mmode": {"en": "matrix MAU", "ja": "行列 MAU"},
    "pe_mauc_dmode": {"en": "d matrix MAU (not implemented)", "ja": "d の行列 MAU（未実装）"},
    "l1bm_bmode": {"en": "L1BM word (no L1BM in the member)", "ja": "L1BM の語（メンバーに L1BM なし）"},
    "l2bm_lwrite": {"en": "L2BM word (no L2BM)", "ja": "L2BM の語（L2BM なし）"},
    "pe_aluc_aluop": {"en": "FP ALU / bfn operation", "ja": "FP ALU / bfn の演算"},
    "wd": {"en": "wait on a tag with two completions", "ja": "完了が 2 つあるタグの wait"},
}
MMODE = {0: "p2d", 1: "p2c", 2: "d2c", 3: "p2p", 4: "d2p", 5: "c2p", 6: "c2d", 7: "none"}
TMODE = {0: "single", 1: "parallel", 2: "b2", 3: "b4", 4: "b", 5: "d", 6: "none6", 7: "none7"}

# Classes: (key, English, Japanese). Every program of every table is in exactly one.
CLASSES = [
    ("official", "official", "公式と一致"),
    ("official_replica", "official (replica rule)", "公式と一致（複製規則）"),
    ("official_rustdiff", "official, Rust differs", "公式と一致（Rust は違う）"),
    ("reduced", "reduced Rust", "縮小 Rust と一致"),
    ("mm_rule", "mismatch: replica rule", "不一致: 複製規則"),
    ("mm_rust", "mismatch: zero rule + Rust divergence", "不一致: ゼロ規則 + Rust の食い違い"),
    ("mm_zero", "mismatch: zero rule, no reduced Rust", "不一致: ゼロ規則（縮小 Rust なし）"),
    ("mm_unknown", "mismatch: unknown", "不一致: 未知"),
    ("unsup", "E_UNSUPPORTED", "E_UNSUPPORTED"),
    ("range_rust", "E_RANGE as Rust", "E_RANGE（Rust と同じ）"),
    ("range", "E_RANGE, other", "E_RANGE（その他）"),
    ("decode", "E_DECODE", "E_DECODE"),
    ("timeout", "timeout", "timeout"),
    ("error", "error", "error"),
]
CLASS_KEYS = [c[0] for c in CLASSES]
PASS = {"official", "official_replica", "official_rustdiff", "reduced"}
OFFICIAL = {"official", "official_replica", "official_rustdiff"}
EXPLAINED_MM = {"mm_rule", "mm_rust", "mm_zero"}


# ------------------------------------------------------------------------------------------- reading
def read_tsv(path: Path) -> list:
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def by_path(rows) -> dict:
    return {r["path"]: r for r in rows}


def shown(r: dict) -> str:
    """The class run.py shows: cls (M2 / VPE tables) or result."""
    c = r.get("cls")
    return c if c and c != "-" else r.get("result", "")


def same_row(a: dict, b: dict) -> bool:
    """Whether the board row a gives the same result as the reference row b: the result (and the class when a
    has its own: M2 / VPE tables), the step count and the compared long words. Tables without a result column
    (merged M3 table) compare the class."""
    if a.get("steps") != b.get("steps"):
        return False
    if a.get("compared") not in (None, "") and b.get("compared") not in (None, "") and \
            a["compared"] != b["compared"]:
        return False
    if a.get("result") and b.get("result"):
        if a["result"] != b["result"]:
            return False
        ca, cb = a.get("cls"), b.get("cls")
        if ca and cb and ca not in ("-", a["result"]) and cb != "-":
            return ca == cb
        return True
    return shown(a) == shown(b)


def word_of(detail: str):
    m = re.search(r"at word (\d+)", detail or "")
    return int(m.group(1)) if m else None


def read_evidence() -> dict:
    if not EVIDENCE.exists():
        return {}
    return {(r["config"], r["path"]): r for r in read_tsv(EVIDENCE)}


def classify(r: dict, rule: str, ev: dict, zero_cls) -> tuple:
    """(class key, reason text {en, ja} or None). ev: the evidence row of the program (or None); zero_cls: the
    class of the same program in the zero-rule table of the same units (replica rule only)."""
    c = shown(r)
    if c in ("pass", "pass b") or c.startswith("pass (official"):
        return "official", None
    if c == "pass b (rust differs)":
        return ("official_replica" if rule == "replica" else "official_rustdiff"), None
    if c == "pass c":
        return "reduced", None
    if c.startswith("mismatch"):
        if rule == "replica" and zero_cls == "pass c":
            return "mm_rule", {"en": "the zero-rule run of the program equals the reduced Rust (pass c): the "
                                     "official result depends on the missing MABs / L1Bs, which do not hold "
                                     "copies of the implemented one (not SPMD)",
                               "ja": "同じ本のゼロ規則の実行は縮小 Rust と一致する（pass c）。公式の結果は存在しない "
                                     "MAB / L1B に依存し、それらは実装したものの複製ではない（SPMD でない）"}
        if rule == "zero" and ev and ev.get("n_off_only") == "0" and ev.get("rust_pairs"):
            pairs = [tuple(p.split("/")) for p in ev["rust_pairs"].split(";")]
            if all(p in KNOWN_RUST for p in pairs):
                return "mm_rust", {k: "; ".join(sorted({KNOWN_RUST[p][k] for p in pairs})) for k in ("en", "ja")}
        if rule == "zero" and ev and ev.get("cause") == ZERO_ONLY:
            # WP45: no reduced-Rust reference (the Rust simulator cannot parse the program)
            return "mm_zero", {"en": "no reduced-Rust run (the Rust simulator cannot parse the program); every long "
                                     "word where the RTL differs from the official is 0 in the RTL and not 0 in the "
                                     "official, in the DRAM / L2BM / L1BM: the data of the missing units (zero rule)",
                               "ja": "縮小 Rust の実行がない（Rust Sim が .vsm を読めない）。RTL が公式と違う長語はすべて "
                                     "DRAM / L2BM / L1BM で、RTL が 0、公式が 0 以外: 存在しないユニットのデータ（ゼロ規則）"}
        return "mm_unknown", None
    if c.startswith("E_UNSUPPORTED"):
        return "unsup", None
    if c == "E_RANGE as rust":
        return "range_rust", None
    if c.startswith("E_RANGE"):
        return "range", None
    if c.startswith("E_DECODE"):
        return "decode", None
    if c.startswith("timeout"):
        return "timeout", None
    return "error", None


def unsup_key(r: dict, lang: str) -> str:
    """`field`: instruction (from the table's detail, else what the field means); for mnrun tables also the
    reason of the plan (mnplan.py), without the word numbers."""
    c = shown(r)
    field = c.split(None, 1)[1] if " " in c else c
    det = (r.get("detail") or "").split(" at word")[0].strip()
    if det.startswith("at word") or det.startswith("word "):
        det = ""
    what = det or FIELD_WHAT.get(field.replace("m.", ""), {}).get(lang, "") or \
        ({"en": "MV word", "ja": "MV の語"}[lang] if field.startswith("m.") else "")
    out = f"`{field}`" + (f": {what}" if what else "")
    plan = (r.get("plan") or "").strip()
    if plan and plan != "complete":
        out += " — " + ("計画: " if lang == "ja" else "plan: ") + re.sub(r"word \d+", "word N", plan)
    return out


# ------------------------------------------------------------------------------------------- resources
LUT4_RE = re.compile(r"LUT4[:\s]+(\d+)\s*/\s*" + str(DEVICE_LUT4))
CORE_RE = [re.compile(r"Max frequency for clock '(?:u_core\.clk|g_sdr\.u_pll\.clkin)':\s+([\d.]+) MHz"),
           re.compile(r"u_core\.clk ([\d.]+) MHz"), re.compile(r"\(the core clock\) ([\d.]+) MHz")]


def resources(paths) -> list:
    """[(file name, LUT4, core Fmax MHz or None)] from nextpnr logs or build.py summaries (the last values)."""
    out = []
    for p in paths:
        f = ROOT / p
        if not f.exists():
            out.append((Path(p).name, None, None))
            continue
        text = f.read_text(encoding="utf-8", errors="replace")
        luts = LUT4_RE.findall(text)
        fmax = None
        for rx in CORE_RE:
            m = rx.findall(text)
            if m:
                fmax = m[-1]
                break
        out.append((Path(p).name, int(luts[-1]) if luts else None, fmax))
    return out


def lut_text(res) -> str:
    parts = []
    for name, lut, fmax in res:
        if lut is None:
            continue
        s = f"{lut:,} ({100 * lut / DEVICE_LUT4:.1f} %)"
        if fmax:
            s += f", {float(fmax):.1f} MHz"
        if len(res) > 1:
            s = f"{name.replace('summary_', '').replace('.txt', '')} {s}"
        parts.append(s)
    return "; ".join(parts) if parts else "-"


# ------------------------------------------------------------------------------------------- the model
def family(groups: str) -> str:
    g = set(filter(None, (groups or "").replace("-", "").split(",")))
    if "matrix" in g:
        return "matrix"
    if g & {"l2bm", "mv"}:
        return "l2mv"
    if "l1bm" in g:
        return "l1bm"
    if not g:
        return "donly"
    return "pe"


FAMILIES = [("pe", "PE only (ALU / FP / MAU)", "PE だけ（ALU / FP / MAU）"),
            ("donly", "d set / get only", "d set / get だけ"),
            ("l1bm", "L1BM", "L1BM"),
            ("l2mv", "L2BM / MV", "L2BM / MV"),
            ("matrix", "matrix", "行列")]


def build_model(hw_override: dict) -> dict:
    corpus = read_tsv(CORPUS)
    groups_of = {r["path"]: r["groups"] for r in corpus}
    ev = read_evidence()
    tables = {}
    for c in SIM:
        tables[c["name"]] = read_tsv(HERE / c["table"])
    sims = []
    for c in SIM:
        zt = by_path(tables[c["zero_of"]]) if c.get("zero_of") else {}
        rows = []
        for r in tables[c["name"]]:
            e = ev.get((c["name"], r["path"]))
            if e and e["result"] != shown(r):
                e = None        # stale evidence (the table changed after --collect)
            k, why = classify(r, c["rule"], e, shown(zt[r["path"]]) if r["path"] in zt else None)
            rows.append(dict(path=r["path"], groups=r.get("groups", groups_of.get(r["path"], "")), cls=k, why=why,
                             row=r, ev=e))
        sims.append(dict(cfg=c, rows=rows))
    hws = []
    hw_by_name = {}
    for h in HW:
        table = hw_override.get(h["name"], h["table"])
        f = ROOT / table
        if not f.exists():
            hws.append(dict(cfg=h, table=table, rows=[], missing=True))
            continue
        hrows = read_tsv(f)
        rtl = by_path(read_tsv(HERE / h["rtl"])) if h.get("rtl") else None
        zt = by_path(read_tsv(HERE / h["zero_rtl"])) if h.get("zero_rtl") else {}
        rows = []
        for r in hrows:
            p = r["path"]
            topo_ev = ev.get((h["topo"], p))
            k, why = classify(r, h["rule"], topo_ev, shown(zt[p]) if p in zt else None)
            if rtl is not None:
                same = p in rtl and same_row(r, rtl[p])
                # a board run without the reduced-Rust comparison (the replica-rule hwrun.py) that stops at the
                # same word as the RTL: the reduced Rust stops there too when the RTL row says so
                if same and k == "range" and shown(rtl[p]) == "E_RANGE as rust":
                    k = "range_rust"
            elif h.get("same_as"):
                ref = by_path(hw_by_name[h["same_as"]]["raw"])
                same = p in ref and same_row(r, ref[p]) and ref[p].get("vs_rtl") == "as rtl"
            else:
                same = r.get("vs_rtl") == "as rtl"
            rows.append(dict(path=p, groups=r.get("groups") or groups_of.get(p, ""), cls=k, why=why, row=r,
                             ev=topo_ev, same=same, planned=r.get("as_expect") == "yes"))
        d = dict(cfg=h, table=table, rows=rows, raw=hrows, missing=False)
        hws.append(d)
        hw_by_name[h["name"]] = d
    official_status = Counter(r["official"] for r in corpus)
    # checks: every simulated program is a corpus program that the official ran; every row has one class
    ok_paths = {r["path"] for r in corpus if r["official"] == "ok"}
    for sm in sims:
        extra = [r["path"] for r in sm["rows"] if r["path"] not in ok_paths]
        if extra:
            raise SystemExit(f"{sm['cfg']['table']}: not corpus programs with official = ok: {extra[:3]}")
        assert sum(counts(sm["rows"]).values()) == len(sm["rows"]) and all(r["cls"] in CLASS_KEYS for r in sm["rows"])
    return dict(sims=sims, hws=hws, corpus=corpus, groups_of=groups_of, ev=ev, official_status=official_status,
                demos=read_demos())


def read_demos() -> list:
    out = []
    for f in sorted((ROOT / "mncore" / "demo" / "logs").glob("*.log")):
        text = f.read_text(encoding="utf-8", errors="replace").splitlines()
        prog = next((ln.split(None, 1)[1] for ln in text if ln.startswith("program ")), "")
        board = next((ln.split(None, 1)[1] for ln in text if ln.startswith("board ")), "")
        result = next((ln[len("RESULT: "):] for ln in text if ln.startswith("RESULT: ")), "-")
        out.append(dict(log=f"mncore/demo/logs/{f.name}", program=prog, board=board, result=result))
    return out


# ------------------------------------------------------------------------------------------- rendering
L = {
    "title": ("Conformance with the official emulator", "公式エミュレータとの適合"),
    "generated": ("This page is generated by `python mncore/sim/regress/conformance.py` from committed tables and "
                  "logs (WP40). Do not edit it by hand; change the tables or the script and run it again. "
                  "Japanese: [ja/conformance.md](ja/conformance.md).",
                  "このページは `python mncore/sim/regress/conformance.py` が、コミット済みの表とログから生成する"
                  "（WP40）。手で直さない。表かスクリプトを直して、もう一度実行する。English: "
                  "[../conformance.md](../conformance.md)。"),
    "toc": ("Contents", "目次"),
    "s_ref": ("1. How the reference is decided", "1. 正解の決め方"),
    "s_cfg": ("2. Configurations", "2. 構成"),
    "s_sim": ("3. Simulation: results per configuration", "3. シミュレーション: 構成ごとの結果"),
    "s_hw": ("4. Hardware: results per bitstream", "4. 実機: ビットストリームごとの結果"),
    "s_grp": ("5. Results per corpus group", "5. コーパスの群ごとの結果"),
    "s_uns": ("6. What does not run yet", "6. まだ動かないもの"),
    "s_mm": ("7. Mismatches", "7. 不一致"),
    "s_rep": ("8. Reproduce", "8. 再現"),
}


def t(key, lang):
    return L[key][0 if lang == "en" else 1]


def cl(key, lang):
    for k, en, ja in CLASSES:
        if k == key:
            return en if lang == "en" else ja
    raise KeyError(key)


def n(x) -> str:
    return f"{x:,}"


def pct(a, b) -> str:
    return f"{100 * a / b:.1f} %" if b else "-"


def table(head, rows) -> list:
    out = ["| " + " | ".join(head) + " |", "| " + " | ".join("---" if i == 0 else "---:" if _num(rows, i) else "---"
                                                        for i in range(len(head))) + " |"]
    out += ["| " + " | ".join(str(c).replace("|", "\\|") for c in r) + " |" for r in rows]
    return out


def _num(rows, i) -> bool:
    vals = [str(r[i]) for r in rows if str(r[i]) not in ("", "-")]
    return bool(vals) and all(re.fullmatch(r"[\d,.]+( %)?|[\d,]+ / [\d,]+|[\d,]+ \([\d.]+ %\)", v) for v in vals)


def details(summary, lines) -> list:
    return ["<details>", f"<summary>{summary}</summary>", ""] + lines + ["", "</details>", ""]


def cause_of(ev, lang) -> str:
    """The E_RANGE cause of the evidence row ("<space> beyond <capacity> <unit>" or the decoded m word)."""
    if not ev or not ev.get("cause"):
        return {"en": "cause not collected", "ja": "原因は未収集"}[lang]
    c = ev["cause"]
    m = re.fullmatch(r"(\S+) beyond ([\d,]+) (long words|words)", c)
    if m:
        sp, cap, unit = m.groups()
        lw = int(cap.replace(",", "")) // 2 if unit == "words" else None
        if lang == "ja":
            return f"{sp} の {cap} {'長語' if lw is None else f'語（{lw:,} 長語）'}を超える"
        return c + (f" ({lw:,} long words)" if lw is not None else "")
    m = re.fullmatch(r"(MV .*) beyond (.*)", c)
    if m and lang == "ja":
        return f"{m.group(1)} が {m.group(2)} を超える"
    return c


RUST_NOTE = {"parse_error": {"en": "the reduced Rust cannot parse the program, divergences.md entry 9",
                             "ja": "縮小 Rust がこの本を読めない。divergences.md の 9"}}


def jtext(s: str, lang: str) -> str:
    """Brackets and plural forms of the short English cells in the Japanese document."""
    if lang != "ja":
        return s
    return s.replace(" (", "（").replace(")", "）").replace("MABs", "MAB").replace("virtual MAB", "仮想 MAB")


def render(model: dict, lang: str) -> str:
    J = lang == "ja"
    sims, hws = model["sims"], model["hws"]
    out = [f"# {t('title', lang)}", "", t("generated", lang), ""]
    out += [f"## {t('toc', lang)}", ""] + [f"- [{t(k, lang)}](#{_anchor(t(k, lang))})"
                                            for k in ("s_ref", "s_cfg", "s_sim", "s_hw", "s_grp", "s_uns", "s_mm",
                                                      "s_rep")] + [""]
    out += render_headline(model, lang)
    out += render_reference(lang)
    out += render_configs(model, lang)
    out += render_sim(model, lang)
    out += render_hw(model, lang)
    out += render_groups(model, lang)
    out += render_unsupported(model, lang)
    out += render_mismatches(model, lang)
    out += render_repro(lang)
    return "\n".join(out).rstrip() + "\n"


def _anchor(s: str) -> str:
    s = s.strip().lower()
    s = re.sub(r"[^\w\- ]", "", s)
    return s.replace(" ", "-")


def counts(rows) -> Counter:
    return Counter(r["cls"] for r in rows)


def render_headline(model, lang) -> list:
    J = lang == "ja"
    sims = model["sims"]
    total = sum(len(s["rows"]) for s in sims)
    c = Counter()
    for s in sims:
        c.update(counts(s["rows"]))
    unknown = c["mm_unknown"]
    ok = sum(c[k] for k in PASS)
    best = best_per_program(model)
    n_ok = len(best)
    n_pass = sum(1 for k in best.values() if k in PASS)
    hw_rows = sum(len(h["rows"]) for h in model["hws"])
    hw_same = sum(1 for h in model["hws"] for r in h["rows"] if r["same"])
    hw_unknown = sum(1 for h in model["hws"] for r in h["rows"] if r["cls"] == "mm_unknown")
    hw_progs = len({r["path"] for h in model["hws"] for r in h["rows"] if r["cls"] in PASS})
    nmm = c["mm_rule"] + c["mm_rust"] + c["mm_zero"] + unknown
    # board runs that differ from the RTL only because the RTL compared is the all-unit one (mnrun set):
    # the board stops where mnplan.py predicted (no member of the set has the unit combination)
    differ = [(h, r) for h in model["hws"] for r in h["rows"] if not r["same"]]
    planned = sum(1 for h, r in differ if h["cfg"].get("planned") and r["planned"] and r["cls"] == "unsup")
    if J:
        lines = ["**要約**", "",
                 f"- シミュレーション: {len(SIM)} 構成で計 {n(total)} 本（構成ごとの本の数の和）。そのうち {n(ok)} 本"
                 f"（{pct(ok, total)}）が正解（公式、または存在しないユニットが関わるときは縮小トポロジの Rust Sim）と一致した。"
                 f"不一致は {n(nmm)} 本で、" + ("すべて既知の理由で説明できる。" if not unknown else
                                           f"そのうち {unknown} 本は既知の理由で説明できない。") +
                 f"**未知の不一致は {unknown} 本**。ほかは E_UNSUPPORTED {n(c['unsup'])} 本と E_RANGE "
                 f"{n(c['range'] + c['range_rust'])} 本。",
                 f"- 公式エミュレータが実行できたコーパスの {n(n_ok)} 本のうち、どれかの構成で正解と一致するものは {n(n_pass)} 本"
                 f"（{pct(n_pass, n_ok)}）。残りは 6.3 節の「どこでも動かないもの」。",
                 f"- 実機: {len(model['hws'])} 個の表で計 {n(hw_rows)} 本。そのうち {n(hw_same)} 本が同じ構成の RTL "
                 f"シミュレーションと同じ結果" + ((f"（残る {n(len(differ))} 本は" if planned == len(differ) else f"（残る {n(len(differ))} 本のうち {n(planned)} 本は") + "、mnrun が計画（`mnplan.py`）の予想どおり E_UNSUPPORTED で"
                                          "止まる本。組のどのメンバーも持たないユニットの組み合わせか、どの境目でも隠れた状態が生きている。"
                                          "比べた RTL は全ユニット入り）" if differ else "") +
                 f"。実機で正解と一致した本は、重複を除いて {n(hw_progs)} 本。未知の不一致は {hw_unknown} 本。"]
    else:
        lines = ["**Summary**", "",
                 f"- Simulation: {n(total)} program runs over the {len(SIM)} configurations (the sum of the per-configuration "
                 f"sets). {n(ok)} ({pct(ok, total)}) match their reference (the official emulator, or the "
                 f"reduced-topology Rust simulator when missing units are involved). {n(nmm)} mismatch, " +
                 ("all for known reasons. " if not unknown else f"{unknown} of them without a known reason. ") +
                 f"**Unknown mismatches: {unknown}.** The others stop with E_UNSUPPORTED ({n(c['unsup'])}) or "
                 f"E_RANGE ({n(c['range'] + c['range_rust'])}).",
                 f"- Of the {n(n_ok)} corpus programs that the official emulator ran, {n(n_pass)} ({pct(n_pass, n_ok)}) "
                 f"match their reference in at least one configuration. The rest are listed in section 6.3 "
                 f"(\"nowhere\").",
                 f"- Hardware: {n(hw_rows)} program runs in {len(model['hws'])} tables; {n(hw_same)} give the same "
                 f"result as the RTL simulation of the same configuration" +
                 ((f" (the other {n(len(differ))} are" if planned == len(differ) else
                   f" (of the other {n(len(differ))}, {n(planned)} are") +
                  f" mnrun runs that stop with E_UNSUPPORTED as `mnplan.py` predicted: no member of the set has the "
                  f"unit combination, or hidden state is live at every switch point; the RTL compared has every unit)"
                  if differ else "") +
                 f". {n(hw_progs)} distinct programs matched their reference on the board. Unknown mismatches: "
                 f"{hw_unknown}."]
    return lines + [""]


def render_reference(lang) -> list:
    J = lang == "ja"
    out = [f"## {t('s_ref', lang)}", ""]
    if J:
        out += [
            "- **正解は公式エミュレータ `gpfn3_package_main`**（judge 同梱の v20240826）。Rust Sim（`third_party/mncore/viz/core`）"
            "は次点で、公式と食い違ったら公式に合わせる（契約 §1、[divergences.md](../divergences.md)）。",
            "- 公式は常にチップ全体（4096 PE）を実行し、そのダンプから実装したユニットの状態を切り出して比べる（契約 §3 の (b)）。"
            "比べるのはプローブ（実装した PE の最後の全状態と、M2 以降は L1BM、L2BM、DRAM）とプログラム自身の `d get`。PDM は比べない"
            "（公式の `d get $p` は DRAM を出す）。",
            "- データが存在しないユニット（ほかの MAB / L1B / L2B / グループ）に出入りするときは、規則で正解が変わる（契約 §3）。",
            "  - **ゼロ規則**（既定）: 存在しないユニットへの転送は捨て、そこからの縮約・結合の入力は 0 とする。正解は、同じ縮小トポロジで"
            "実行した Rust Sim（`mncore/sim/regress/topo_rs` の `topo_dump`、契約 §3 の (a)）。",
            "  - **複製規則**（`REPLICA=1`）: 存在しない MAB / L1B を実装したものの複製とみなす。正解は公式で、全ユニットが同じデータを持つ"
            "（SPMD 的な）本だけが一致しうる。L2B とグループはゼロ規則のまま。",
            "  - データの移動が実装したユニットの中で閉じる本は、どちらの規則でも公式と一致する。",
            "- 分類（どの本もどれか 1 つに入る）:",
        ]
        rows = [
            (cl("official", lang), "RTL = 公式（切り出し）。M2 以降では縮小 Rust とも一致（データが閉じる）", "pass、pass b"),
            (cl("official_replica", lang), "複製規則で RTL = 公式。ゼロ規則の縮小 Rust は違う（SPMD 的な本）", "複製規則の pass b (rust differs)"),
            (cl("official_rustdiff", lang), "ゼロ規則で RTL = 公式 ≠ 縮小 Rust（Rust の既知の食い違い）", "ゼロ規則の pass b (rust differs)"),
            (cl("reduced", lang), "RTL = 縮小 Rust ≠ 公式（存在しないユニットが関わる。ゼロ規則）", "pass c"),
            (cl("mm_rule", lang), "複製規則で RTL ≠ 公式。同じ本のゼロ規則の実行は pass c（公式は存在しないユニットのデータに依存し、それが複製でない）", "mismatch"),
            (cl("mm_rust", lang), "ゼロ規則で RTL ≠ 公式・縮小 Rust。RTL が公式と違う長語は公式 ≠ 縮小 Rust の長語だけ（ゼロ規則）、縮小 Rust と違う長語は既知の食い違いの値の組だけ", "mismatch"),
            (cl("mm_zero", lang), "ゼロ規則で RTL ≠ 公式、縮小 Rust の実行がない（Rust Sim が読めない）。違う長語はすべて DRAM / L2BM / L1BM で、RTL が 0、公式が 0 以外（存在しないユニットのデータ）", "mismatch (rust parse_error)"),
            (cl("mm_unknown", lang), "上のどれでも説明できない不一致", "mismatch"),
            (cl("unsup", lang), "その構成にない命令・欄・使い方で止まった（欄の名前は `j_flat.yaml` / `m.yaml`）", "E_UNSUPPORTED <欄>"),
            (cl("range_rust", lang), "縮小した容量の外へのアクセスで止まった。縮小 Rust も同じ語で範囲外", "E_RANGE as rust"),
            (cl("range", lang), "E_RANGE で、縮小 Rust と突き合わせられないもの", "E_RANGE"),
            ("E_DECODE / timeout / error", "ll = 10 の語 / 時間切れ / 試験台の誤り", ""),
        ]
        out += [""] + table(["分類", "意味", "表の値（run.py）"], rows) + [""]
        out += ["- 「正解と一致」は、公式と一致する 3 つと「縮小 Rust と一致」の和。"]
    else:
        out += [
            "- **The reference is the official emulator `gpfn3_package_main`** (judge v20240826). The Rust simulator "
            "(`third_party/mncore/viz/core`) comes second; where the two differ, the official wins (contract §1, "
            "[divergences.md](divergences.md)).",
            "- The official emulator always runs the whole chip (4096 PEs). The state of the implemented units is cut out "
            "of its dump and compared (contract §3 (b)): the probe (the whole final state of the implemented PEs, plus "
            "L1BM, L2BM and DRAM from M2 on) and the program's own `d get` output. PDM is not compared (the official "
            "`d get $p` prints DRAM).",
            "- When data moves into or out of units that do not exist (the other MABs / L1Bs / L2Bs / groups), the rule "
            "decides the reference (contract §3):",
            "  - **Zero rule** (default): transfers to a missing unit are dropped, and reduction / gather inputs from it "
            "are zero. The reference is the Rust simulator run on the same reduced topology (`topo_dump` in "
            "`mncore/sim/regress/topo_rs`, contract §3 (a)).",
            "  - **Replica rule** (`REPLICA=1`): a missing MAB / L1B is a copy of the implemented one. The reference is "
            "the official emulator; only SPMD-like programs (every unit holds the same data) can match. L2Bs and "
            "groups keep the zero rule.",
            "  - Programs whose data stays inside the implemented units match the official emulator under both rules.",
            "- Classes (every program is in exactly one):",
        ]
        rows = [
            (cl("official", lang), "RTL = official (cut out). From M2 on, also = reduced Rust (the data stays inside)",
             "pass, pass b"),
            (cl("official_replica", lang), "replica rule: RTL = official; the zero-rule reduced Rust differs "
             "(SPMD-like programs)", "pass b (rust differs), replica"),
            (cl("official_rustdiff", lang), "zero rule: RTL = official ≠ reduced Rust (a known Rust divergence)",
             "pass b (rust differs), zero rule"),
            (cl("reduced", lang), "RTL = reduced Rust ≠ official (missing units are involved; zero rule)", "pass c"),
            (cl("mm_rule", lang), "replica rule: RTL ≠ official, and the zero-rule run of the same program is pass "
             "c (the official depends on the data of missing units, which are not copies)", "mismatch"),
            (cl("mm_rust", lang), "zero rule: RTL ≠ official and ≠ reduced Rust; the RTL differs from the official "
             "only where the official differs from the reduced Rust (zero rule), and from the reduced Rust only in "
             "known divergence value pairs", "mismatch"),
            (cl("mm_zero", lang), "zero rule: RTL ≠ official, no reduced-Rust run (the Rust simulator cannot parse "
             "the program); every differing long word is in the DRAM / L2BM / L1BM, 0 in the RTL and not 0 in the "
             "official (the data of the missing units)", "mismatch (rust parse_error)"),
            (cl("mm_unknown", lang), "a mismatch that none of the above explains", "mismatch"),
            (cl("unsup", lang), "stopped at an instruction, field or form that the configuration lacks (field names "
             "of `j_flat.yaml` / `m.yaml`)", "E_UNSUPPORTED <field>"),
            (cl("range_rust", lang), "stopped at an access beyond a reduced capacity; the reduced Rust stops at the "
             "same word", "E_RANGE as rust"),
            (cl("range", lang), "E_RANGE that cannot be checked against the reduced Rust", "E_RANGE"),
            ("E_DECODE / timeout / error", "ll = 10 word / time limit / testbench error", ""),
        ]
        out += [""] + table(["Class", "Meaning", "Table value (run.py)"], rows) + [""]
        out += ["- \"Matches its reference\" is the sum of the three official classes and \"reduced Rust\"."]
    return out + [""]


def render_configs(model, lang) -> list:
    J = lang == "ja"
    out = [f"## {t('s_cfg', lang)}", ""]
    out += [f"**シミュレーション**（`mncore/sim/regress/all.py` の {len(SIM)} 構成。RTL のテストベンチ `tb_core`）" if J else
            f"**Simulation** (the {len(SIM)} configurations of `mncore/sim/regress/all.py`; RTL testbench `tb_core`)", ""]
    rows = []
    for s in model["sims"]:
        c = s["cfg"]
        rule = {"closed": ("closed", "閉じた本だけ"), "zero": ("zero", "ゼロ"), "replica": ("replica", "複製")}[c["rule"]]
        fit = c["fit"][lang]
        if c.get("res"):
            fit += " " + lut_text(resources(c["res"]))
        rows.append((f"`{c['name']}`", c["wp"], " ".join(["run.py"] + c["args"]), jtext(c["pes"], lang), c["lm"],
                     c["units"][lang], rule[1 if J else 0], c["sel"][lang], n(len(s["rows"])), fit))
    head = (["構成", "WP", "コマンド", "PE", "LM（長語）", "ユニット", "規則", "本の選び方", "本", "デバイス"] if J else
            ["Config", "WP", "Command", "PEs", "LM (long words)", "Units", "Rule", "Programs", "Count", "Device"])
    out += table(head, rows) + [""]
    out += ["- どの構成も GRF 256 長語、T 8 長語。M2 以降は L1BM 1,024、L2BM 2,048、PDM 2^17、DRAM 2^19 長語。"
            if J else "- Every configuration has GRF 256 long words and T 8 long words; from M2 on L1BM 1,024, "
                      "L2BM 2,048, PDM 2^17 and DRAM 2^19 long words.",
            "- シミュレーションの構成は RTL の機能の範囲を示す。載るかどうかは「デバイス」の列（LUT4 は nextpnr の値、"
            "上限の目安は 75 %）。" if J else "- The simulation configurations show what the RTL can do; the Device "
            "column says whether it fits the GW2AR-18 (LUT4 from nextpnr; the working limit is 75 %).", ""]
    out += ["**実機**（Tang Nano 20K、コア 27 MHz。表は `mncore/fpga/*/logs/`）" if J else
            "**Hardware** (Tang Nano 20K, core at 27 MHz; tables in `mncore/fpga/*/logs/`)", ""]
    rows = []
    for h in model["hws"]:
        c = h["cfg"]
        rows.append((c["name"], c["wp"], c["pes"], c["lm"], c["units"][lang], lut_text(resources(c["res"])),
                     f"`{h['table']}`" + (" (missing)" if h["missing"] else "")))
    head = (["実機", "WP", "PE", "LM", "ユニット", "LUT4、コアの Fmax", "表"] if J else
            ["Board", "WP", "PEs", "LM", "Units", "LUT4, core Fmax", "Table"])
    out += table(head, rows) + [""]
    return out


def present_classes(rowsets) -> list:
    seen = set()
    for rows in rowsets:
        seen |= {r["cls"] for r in rows}
    return [k for k in CLASS_KEYS if k in seen]


def render_sim(model, lang) -> list:
    J = lang == "ja"
    out = [f"## {t('s_sim', lang)}", ""]
    sims = model["sims"]
    ks = present_classes([s["rows"] for s in sims])
    head = (["構成", "本"] if J else ["Config", "Programs"]) + [cl(k, lang) for k in ks] + \
        (["正解と一致", "説明できない"] if J else ["Matches its reference", "Unexplained"])
    rows = []
    tot = Counter()
    ntot = 0
    for s in sims:
        c = counts(s["rows"])
        tot.update(c)
        ntot += len(s["rows"])
        ok = sum(c[k] for k in PASS)
        rows.append([f"`{s['cfg']['name']}`", n(len(s["rows"]))] + [n(c[k]) for k in ks] +
                    [f"{n(ok)} ({pct(ok, len(s['rows']))})", n(c["mm_unknown"])])
    ok = sum(tot[k] for k in PASS)
    rows.append(["**計**" if J else "**all**", n(ntot)] + [n(tot[k]) for k in ks] +
                [f"{n(ok)} ({pct(ok, ntot)})", n(tot["mm_unknown"])])
    out += table(head, rows) + [""]
    rep_ = next(x for x in sims if x["cfg"]["name"] == "m2rep")
    zero_ = {r["path"]: r["cls"] for r in next(x for x in sims if x["cfg"]["name"] == "m2")["rows"]}
    red = [r for r in rep_["rows"] if r["cls"] == "reduced"]
    zc = sum(1 for r in red if zero_.get(r["path"]) == "reduced")
    zt = ((f"どれも" if zc == len(red) else f"{len(red)} 本のうち {zc} 本で、") if J else
          ("each of them" if zc == len(red) else f"{zc} of the {len(red)}"))
    out += ["- 表はコミット済みの `mncore/sim/regress/results*.tsv`（2 章の構成の行の表）から数える。"
            if J else "- Counted from the committed tables `mncore/sim/regress/results*.tsv` (one per configuration, "
                      "section 2).",
            "- `m2rep` の「縮小 Rust と一致」は、複製規則でも結果がゼロ規則と同じになった本（たとえば、複製規則の対象でない "
            "L2B / グループの段の転送や、`l1bmrsor` のように複製しても値が変わらない縮約）。" + zt + "同じ本のゼロ規則の実行"
            "（`m2`）は pass c。複製規則の正解（公式）とは違うが、規則で説明できる。"
            if J else "- In `m2rep`, \"reduced Rust\" means that the replica rule gave the same result as the zero rule "
                      "(for example transfers at the L2B / group level, which the replica rule does not cover, or "
                      "reductions such as `l1bmrsor` whose result does not change with copies); the zero-rule run of "
                      f"{zt} (`m2`) is pass c. It is not the replica rule's reference (the official), but the "
                      "rule explains it.", ""]
    return out


def render_hw(model, lang) -> list:
    J = lang == "ja"
    out = [f"## {t('s_hw', lang)}", ""]
    hws = model["hws"]
    ks = present_classes([h["rows"] for h in hws])
    head = (["実機", "本", "RTL と同じ"] if J else ["Board", "Programs", "Same as RTL"]) + [cl(k, lang) for k in ks] + \
        (["正解と一致"] if J else ["Matches its reference"])
    rows = []
    for h in hws:
        c = counts(h["rows"])
        nr = len(h["rows"])
        same = sum(1 for r in h["rows"] if r["same"])
        ok = sum(c[k] for k in PASS)
        rows.append([h["cfg"]["name"], n(nr), f"{n(same)} / {n(nr)}"] + [n(c[k]) for k in ks] +
                    [f"{n(ok)} ({pct(ok, nr)})"])
    out += table(head, rows) + [""]
    m3 = next(h for h in hws if h["cfg"]["name"] == "M3")
    m3t, m3n = m3["table"], len(m3["rows"])
    with_rtl = ", ".join(f"`{h['cfg']['name']}`" for h in hws if h["cfg"].get("rtl"))
    if J:
        out += [
            "- 「RTL と同じ」: 分類・ステップ数・比べた長語数が、同じ構成の RTL シミュレーションの表と同じ本の数。"
            f"RTL の表がコミットされている構成（{with_rtl}）はここで比べ直す。"
            "ほかは実行時に `hwrun.py` "
            "が記録した列（`vs_rtl`）による。`MAB-A (WP37)` は同じ構成の WP30 の実機の表（全本が RTL と同じ）と比べる。",
            "- `mnrun set` の RTL は全ユニット入りの `results_m2.tsv`。違う本は E_UNSUPPORTED で止まる本で、組のどのメンバーも"
            "持たないユニットの組み合わせか、手前のどの境目でも隠れた状態（`$aluf` など）が生きている（6.2 節の計画の理由）。"
            f"計画（`mnplan.py`）の予想どおりの本は {sum(1 for h in hws if h['cfg'].get('planned') and h['cfg']['name'] == 'mnrun set' for r in h['rows'] if r['planned'])} 本。",
            f"- M3 の行は `{m3t}`（{n(m3n)} 本）から作る。M3 の実機をもう一度回したら、`conformance.py` の `HW` の "
            "M3 の `table` をその表にするか、この表を置き換えて、もう一度実行する（`--hw M3=<表>` は書き換えずに試すとき）。",
        ]
    else:
        out += [
            "- \"Same as RTL\": programs whose class, step count and compared long words equal the RTL simulation of "
            f"the same configuration. Where that RTL table is committed ({with_rtl}) the comparison is "
            "made here; otherwise it is the `vs_rtl` column that `hwrun.py` recorded at run time. `MAB-A (WP37)` is "
            "compared with the WP30 board run of the same configuration (all of which equal the RTL).",
            "- For `mnrun set` the RTL is the all-unit `results_m2.tsv`; the programs that differ stop with "
            "E_UNSUPPORTED, at a unit combination that no member of the set has or where hidden state (`$aluf`, ...) "
            "is live at every earlier switch point (the plan reasons in section 6.2). As planned by `mnplan.py`: "
            f"{sum(1 for h in hws if h['cfg']['name'] == 'mnrun set' for r in h['rows'] if r['planned'])} programs.",
            f"- The M3 row comes from `{m3t}` ({n(m3n)} programs). After a new M3 board run, point the "
            "`table` of the M3 entry of `HW` in `conformance.py` at the new table (or replace this file) and run the "
            "script again; `--hw M3=<table>` tries a table without changing the script.",
        ]
    out += ["- 数えていない実機のログ:" if J else "- Hardware logs not counted:"]
    out += [f"  - `{p}`: {d[lang]}" for p, d in HW_NOT_COUNTED]
    out += [
            "- 1 PE の全部入り（FPALU 1、MAU 1）の実機の回帰（WP35、259 / 260 が公式と一致）は、ログがコミットされていない"
            "ので表にない。" if J else "- The all-unit 1-PE board run of WP35 (FPALU 1, MAU 1; 259 / 260 matched the "
                                        "official emulator) is not in the table: its log is not committed.", ""]
    out += ["**デモ**（`mncore/demo/logs/`、WP41）" if J else "**Demonstrations** (`mncore/demo/logs/`, WP41)", ""]
    rows = [(f"`{d['log']}`", d["program"], d["board"], d["result"]) for d in model["demos"]]
    out += table(["ログ", "プログラム", "実機", "結果"] if J else ["Log", "Program", "Board", "Result"], rows) + [""]
    return out


def render_groups(model, lang) -> list:
    J = lang == "ja"
    out = [f"## {t('s_grp', lang)}", ""]
    out += ["群はコーパスの `groups`（`mncore/tools/golden/corpus.tsv`）。セルは「正解と一致 / 本」。" if J else
            "Groups are the corpus `groups` column (`mncore/tools/golden/corpus.tsv`). Cells are \"matches its "
            "reference / programs\".", ""]
    head = ["構成" if J else "Config"] + [f[2] if J else f[1] for f in FAMILIES]
    rows = []
    for s in model["sims"]:
        cells = []
        for f in FAMILIES:
            rs = [r for r in s["rows"] if family(r["groups"]) == f[0]]
            ok = sum(1 for r in rs if r["cls"] in PASS)
            cells.append(f"{n(ok)} / {n(len(rs))}" if rs else "-")
        rows.append([f"`{s['cfg']['name']}`"] + cells)
    out += table(head, rows) + [""]
    for s in model["sims"]:
        ks = present_classes([s["rows"]])
        by = defaultdict(Counter)
        for r in s["rows"]:
            by[r["groups"] if r["groups"] not in ("", "-") else "(d set / get)"][r["cls"]] += 1
        rows = []
        for g in sorted(by):
            rows.append([f"`{g}`", n(sum(by[g].values()))] + [n(by[g][k]) for k in ks])
        lines = table(["群" if J else "Group", "本" if J else "Programs"] + [cl(k, lang) for k in ks], rows)
        out += details(f"<code>{s['cfg']['name']}</code>: " + ("群ごと" if J else "per group"), lines)
    return out


def best_per_program(model) -> dict:
    order = {k: i for i, k in enumerate(["official", "official_replica", "official_rustdiff", "reduced", "mm_rule",
                                          "mm_rust", "mm_zero", "mm_unknown", "unsup", "range_rust", "range", "decode",
                                          "timeout", "error"])}
    best = {}
    for s in model["sims"]:
        for r in s["rows"]:
            if r["path"] not in best or order[r["cls"]] < order[best[r["path"]]]:
                best[r["path"]] = r["cls"]
    return best


def stop_text(r, lang) -> str:
    if r["cls"] == "unsup":
        return "E_UNSUPPORTED " + unsup_key(r["row"], lang)
    if r["cls"] in ("range_rust", "range"):
        return "E_RANGE: " + cause_of(r["ev"], lang)
    return cl(r["cls"], lang)


def render_unsupported(model, lang) -> list:
    J = lang == "ja"
    out = [f"## {t('s_uns', lang)}", ""]
    out += ["### 6.1 " + ("構成ごと（シミュレーション）" if J else "Per configuration (simulation)"), ""]
    out += ["E_UNSUPPORTED は止まった欄（`j_flat.yaml` / `m.yaml` の名前）と命令、E_RANGE は縮小 Rust が示す容量"
            "（`conformance_evidence.tsv`）。数は本の数。" if J else
            "E_UNSUPPORTED by the field that stopped the program (names of `j_flat.yaml` / `m.yaml`) and the "
            "instruction; E_RANGE by the capacity that the reduced Rust names (`conformance_evidence.tsv`). Counts "
            "are programs.", ""]
    for s in model["sims"]:
        out += _stops(s["cfg"]["name"], s["rows"], lang)
    m3s = next(s for s in model["sims"] if s["cfg"]["name"] == "m3")
    c = counts(m3s["rows"])
    fields = Counter(shown(r["row"]).split(None, 1)[1] for r in m3s["rows"] if r["cls"] == "unsup")
    causes = Counter(cause_of(r["ev"], lang) for r in m3s["rows"] if r["cls"] in ("range", "range_rust"))
    m3hw = next((h for h in model["hws"] if h["cfg"]["name"] == "M3"), None)
    nb = len(m3hw["rows"]) if m3hw else 0
    m3all = next((h for h in model["hws"] if h["cfg"]["name"] == "M3 (64-PE set)"), None)   # WP44
    na = len(m3all["rows"]) if m3all else 0
    ok = sum(c[k] for k in PASS)
    sep = "、" if J else ", "
    ftxt = sep.join(f"`{k}` {v}" for k, v in fields.most_common())
    ctxt = sep.join(f"{k} {v}" for k, v in causes.most_common())
    if J:
        out += [f"**M3 で残るもの**: `m3`（64 PE、行列を除く全ユニット）では {n(ok)} / {n(len(m3s['rows']))} 本が正解と一致する。"
                f"E_UNSUPPORTED は {n(c['unsup'])} 本（{ftxt}。M3 には行列レジスタがない）、E_RANGE は "
                f"{n(c['range'] + c['range_rust'])} 本（{ctxt}）。"
                + (f"実機の M3 では M2 の {nb} 本と、`m3` の全 {n(na)} 本を回した（4 章）。" if na else
                   f"実機の M3 で回したのは M2 の {nb} 本（4 章）で、ほかの本は M3 の RTL のシミュレーションだけ。"), ""]
    else:
        out += [f"**What remains on M3**: on `m3` (64 PEs, every unit but the matrix) {n(ok)} / "
                f"{n(len(m3s['rows']))} programs match. {n(c['unsup'])} stop at E_UNSUPPORTED ({ftxt}; M3 has no "
                f"matrix registers) and {n(c['range'] + c['range_rust'])} at E_RANGE ({ctxt}). "
                + (f"The M3 board ran the {nb} M2 programs and all {n(na)} programs of `m3` (section 4)." if na else
                   f"The M3 board ran the {nb} M2 programs (section 4); the other programs ran on the M3 RTL in "
                   "simulation only."), ""]
    out += ["- コーパスが通らない形で、設計で止める（E_UNSUPPORTED）ものは [divergences.md](../divergences.md) の"
            "「Where this FPGA implementation differs」にある（d の行列 MAU、`rsv_162` / `rsv_164` が 0 でない語、"
            "完了が 2 つあるタグの wait、公式が異常終了する MV の形など）。" if J else
            "- Forms that the design stops on by intent (E_UNSUPPORTED) but that the corpus does not reach are listed "
            "in [divergences.md](divergences.md), \"Where this FPGA implementation differs\" (the d matrix MAU, "
            "nonzero `rsv_162` / `rsv_164`, a wait on a tag with two completions, MV forms the official emulator "
            "aborts on, ...).", ""]
    out += ["### 6.2 " + ("実機" if J else "Hardware"), ""]
    for h in model["hws"]:
        out += _stops(h["cfg"]["name"], h["rows"], lang)
    out += ["### 6.3 " + ("どこでも動かないもの（シミュレーションの全構成を通して）" if J else
                          "Nowhere: programs that no simulation configuration runs to a match"), ""]
    best = best_per_program(model)
    m3 = {r["path"]: r for r in next(s for s in model["sims"] if s["cfg"]["name"] == "m3")["rows"]}
    nowhere = sorted(p for p, k in best.items() if k not in PASS)
    by = defaultdict(list)
    for p in nowhere:
        r = m3.get(p)
        by[stop_text(r, lang) if r else "-"].append(p)
    n_ok = len(best)
    if J:
        out += [f"公式エミュレータが実行できたコーパスの {n(n_ok)} 本のうち、{n(len(nowhere))} 本はどの構成でも正解と一致しない。"
                "理由はいちばん機能の多い `m3`（64 PE、行列を除く全ユニット）での止まり方で分けた。", ""]
    else:
        out += [f"Of the {n(n_ok)} corpus programs that the official emulator ran, {n(len(nowhere))} match their "
                "reference in no configuration. They are grouped by how they stop on `m3` (64 PEs, every unit but "
                "the matrix), the most capable configuration.", ""]
    rows = [(k, n(len(v)), ", ".join(f"`{p}`" for p in v[:3]) + (" …" if len(v) > 3 else ""))
            for k, v in sorted(by.items(), key=lambda kv: (-len(kv[1]), kv[0]))]
    out += table(["m3 での止まり方" if J else "Stop on m3", "本" if J else "Programs", "例" if J else "Examples"],
                 rows) + [""]
    mat = {r["path"] for r in next(s for s in model["sims"] if s["cfg"]["name"] == "mat")["rows"]}
    mw = [p for p in nowhere if m3.get(p) and m3[p]["cls"] == "unsup" and "pe_mauc_mw" in shown(m3[p]["row"])]
    reason_of = {r["path"]: r.get("pe1_reason", "") for r in model["corpus"]}
    with_m2 = [p for p in mw if set(model["groups_of"][p].split(",")) & {"l1bm", "l2bm", "mv"}]
    lm = Counter(x for p in mw if p not in with_m2 for x in reason_of[p].split(";") if x and not x.startswith("groups:"))
    lmt = ", ".join(f"`{k}` {v}" for k, v in sorted(lm.items()))
    if J:
        rest = (f"残りの {len(mw) - len(with_m2)} 本は行列だけを使うが、LM の使い方（`corpus.tsv` の `pe1_reason`: {lmt}）で "
                "`mat` の選び方（4 PE、LM 256 長語）に入らない。" if len(mw) > len(with_m2) else "")
        head_ = f"{len(mw)} 本はどれも" if len(mw) == len(with_m2) else f"{len(mw)} 本のうち {len(with_m2)} 本は"
        out += [f"- `?mwrite` で止まる {head_}行列と L1BM / L2BM / MV の両方を使う。行列と M2 の"
                f"ユニットを両方持つ構成は {len(SIM)} 構成にない（M3 にも行列はない。`run.py --m2 --matrix --define TB_MAT=1` は RTL にあるが "
                "`all.py` の構成ではなく、表もない）。" + rest,
                "- E_RANGE の本は、縮小した容量（L1BM 1,024 / L2BM 2,048 長語など。`m4l2` は L1BM 2,048、L2BM はチップと同じ "
                "32,768 長語）を超える。", ""]
    else:
        rest = (f" The other {len(mw) - len(with_m2)} use the matrix only, but their LM use (`pe1_reason` in "
                f"`corpus.tsv`: {lmt}) keeps them out of the `mat` set (4 PEs, LM 256 long words)."
                if len(mw) > len(with_m2) else "")
        head_ = (f"All {len(mw)} programs that stop at `?mwrite`" if len(mw) == len(with_m2) else
                 f"Of the {len(mw)} programs that stop at `?mwrite`, {len(with_m2)}")
        out += [f"- {head_} use the matrix together with "
                f"L1BM / L2BM / MV; none of the {len(SIM)} configurations has both the matrix and the M2 units (M3 has no matrix; "
                "`run.py --m2 --matrix --define TB_MAT=1` exists in the RTL flow but is not an `all.py` configuration "
                "and has no table)." + rest,
                "- The E_RANGE programs exceed a reduced capacity (L1BM 1,024 / L2BM 2,048 long words, ...; `m4l2` has "
                "L1BM 2,048 and the chip's L2BM of 32,768 long words).", ""]
    lines = []
    for k, v in sorted(by.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        lines += [f"- {k}: " + ", ".join(f"`{p}`" for p in v)]
    out += details("全部の本" if J else "All programs", lines)
    out += ["### 6.4 " + ("公式ツールが実行できないコーパスの本" if J else "Corpus programs the official tools do not run"),
            ""]
    st = model["official_status"]
    rows = [(f"`{k}`", n(v)) for k, v in sorted(st.items(), key=lambda kv: (-kv[1], kv[0]))]
    out += table(["`corpus.tsv` の official" if J else "`corpus.tsv` official", "本" if J else "Programs"], rows) + [""]
    out += ["`ok` 以外の本は正解がないので、どの構成でも回さない（assemble3 か公式エミュレータが失敗する）。" if J else
            "Programs other than `ok` have no reference and are run in no configuration (assemble3 or the official "
            "emulator fails on them).", ""]
    return out


def _stops(name, rows, lang) -> list:
    J = lang == "ja"
    uns = defaultdict(list)
    rng = defaultdict(list)
    other = defaultdict(list)
    for r in rows:
        if r["cls"] == "unsup":
            uns[unsup_key(r["row"], lang)].append(r["path"])
        elif r["cls"] in ("range_rust", "range"):
            rs = (r["ev"] or {}).get("rust", "")
            note = RUST_NOTE.get(rs, {}).get(lang) or (("縮小 Rust: " if J else "reduced Rust: ") + rs)
            tail = "" if r["cls"] == "range_rust" or not rs else (f"（{note}）" if J else f" ({note})")
            rng[cause_of(r["ev"], lang) + tail].append(r["path"])
        elif r["cls"] in ("decode", "timeout", "error"):
            other[cl(r["cls"], lang)].append(r["path"])
    if not (uns or rng or other):
        return [f"- `{name}`: " + ("止まる本はない。" if J else "no program stops."), ""]
    out = [f"**`{name}`**", ""]
    rows_ = []
    for kind, d in (("E_UNSUPPORTED", uns), ("E_RANGE", rng), ("other", other)):
        for k, v in sorted(d.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            rows_.append((kind, k, n(len(v)), ", ".join(f"`{p}`" for p in v[:2]) + (" …" if len(v) > 2 else "")))
    out += table(["停止" if J else "Stop", "欄・原因" if J else "Field / cause", "本" if J else "Programs",
                  "例" if J else "Examples"], rows_) + [""]
    return out


def render_mismatches(model, lang) -> list:
    J = lang == "ja"
    out = [f"## {t('s_mm', lang)}", ""]
    items = [("sim", s["cfg"]["name"], s["rows"]) for s in model["sims"]] + \
        [("hw", h["cfg"]["name"], h["rows"]) for h in model["hws"]]
    unknown = [(kind, name, r) for kind, name, rows in items for r in rows if r["cls"] == "mm_unknown"]
    if J:
        out += [f"未知の不一致: **{len(unknown)} 本**。" + ("" if unknown else "既知の理由で説明できない不一致はない。"), ""]
    else:
        out += [f"Unknown mismatches: **{len(unknown)}**." + ("" if unknown else " Every mismatch has a known reason."),
                ""]
    if unknown:
        rows = [(kind, name, f"`{r['path']}`", shown(r["row"]), (r["row"].get("detail") or "")[:80]) for kind, name, r in unknown]
        out += table(["", "構成" if J else "Config", "本" if J else "Program", "分類" if J else "Class",
                      "詳細" if J else "Detail"], rows) + [""]
    for kind, name, rows in items:
        mm = [r for r in rows if r["cls"] in EXPLAINED_MM]
        if not mm:
            continue
        reasons = Counter(r["why"][lang] for r in mm)
        lines = []
        for why, k in reasons.most_common():
            lines += [f"- {why}: {n(k)}"]
        lines += [""]
        trows = []
        for r in mm:
            e = r["ev"] or {}
            ev_txt = ""
            if e.get("n_off"):
                ev_txt = (f"公式と {e['n_off']}、縮小 Rust と {e['n_rust']}、公式と縮小 Rust が {e['n_off_rust']} 長語違う。"
                          f"公式 = 縮小 Rust なのに RTL ≠ 公式: {e['n_off_only']}" if J else
                          f"{e['n_off']} long words differ from the official, {e['n_rust']} from the reduced Rust; "
                          f"official ≠ reduced Rust in {e['n_off_rust']}; RTL ≠ official where official = reduced "
                          f"Rust: {e['n_off_only']}")
            if not ev_txt and kind == "hw":
                ev_txt = ("実機の表: " if J else "board table: ") + (r["row"].get("detail") or "").split(" rust ")[0].strip()
            trows.append((f"`{r['path']}`", cl(r["cls"], lang), ev_txt or "-"))
        lines += table(["本" if J else "Program", "分類" if J else "Class", "証拠（長語の数）" if J else "Evidence (long words)"],
                       trows)
        title = (f"<code>{name}</code>" + (f"（実機）" if J and kind == "hw" else " (hardware)" if kind == "hw" else "") +
                 f": {len(mm)} " + ("本" if J else "programs"))
        out += details(title, lines)
    out += mismatch_notes(model, lang)
    return out


def mismatch_notes(model, lang) -> list:
    """The notes under the mismatch lists, with the numbers taken from the tables."""
    J = lang == "ja"
    sims = {x["cfg"]["name"]: x for x in model["sims"]}
    out = []
    rust = [(name, r) for name, x in sims.items() for r in x["rows"] if r["cls"] == "mm_rust"]
    if rust:
        pairs = sorted({p for _, r in rust for p in r["ev"]["rust_pairs"].split(";")})
        ptxt = ", ".join(f"RTL `{p.split('/')[0]}` / {'縮小 Rust' if J else 'reduced Rust'} `{p.split('/')[1]}`"
                         for p in pairs)
        names = [f"`{k}` {v}" for k, v in sorted(Counter(nm for nm, _ in rust).items())]
        v16 = {r["path"]: r["cls"] for r in sims["vpe16"]["rows"]}
        m3 = {r["path"]: r["cls"] for r in sims["m3"]["rows"]}
        c16 = Counter(cl(v16.get(r["path"], "-"), lang) if r["path"] in v16 else "-" for _, r in rust)
        c3 = Counter(cl(m3.get(r["path"], "-"), lang) if r["path"] in m3 else "-" for _, r in rust)
        fmt = (lambda c: "、".join(f"「{k}」{v} 本" for k, v in c.most_common())) if J else             (lambda c: ", ".join(f"{k} {v}" for k, v in c.most_common()))
        t16, t3 = fmt(c16), fmt(c3)
        if J:
            out += [f"- 「不一致: ゼロ規則 + Rust の食い違い」の {len(rust)} 行（{'、'.join(names)}）: RTL が公式と"
                    "違う長語は、どれも公式と縮小 Rust が違う長語でもある（ゼロ規則）。RTL が縮小 Rust と違う長語の値の組は "
                    f"{ptxt} だけで、WP34 が公式で単独に確かめた fvfma の演算（公式 = RTL）の値。同じ本は 16 MAB では "
                    f"`vpe16` で {t16}、`m3` で {t3}。"]
        else:
            out += [f"- The {len(rust)} \"zero rule + Rust divergence\" rows ({', '.join(names)}): "
                    "every long word where the RTL differs from the official also differs between the official and the "
                    "reduced Rust (the zero rule). The only value pairs where the RTL differs from the reduced Rust are "
                    f"{ptxt}: the fvfma result that WP34 checked alone on the official emulator (official = RTL). With "
                    f"16 MABs the same programs are {t16} on `vpe16` and {t3} on `m3`."]
    rule = [(kind, nm, r) for kind, nm, rows in
            [("sim", x["cfg"]["name"], x["rows"]) for x in model["sims"]] + [("hw", h["cfg"]["name"], h["rows"])
                                                                            for h in model["hws"]]
            for r in rows if r["cls"] == "mm_rule"]
    if rule:
        names = [f"`{k}` {v}" for k, v in sorted(Counter(nm for _, nm, _ in rule).items())]
        part = [r for _, _, r in rule if r["ev"] and r["ev"].get("n_off_only") not in (None, "", "0")]
        ex = ", ".join(f"`{Path(r['path']).parent.name}/{Path(r['path']).name}`" for r in part[:3])
        njs = sum(1 for k, _, _ in rule if k == "sim")
        npass = sum(1 for r in sims["m2rep"]["rows"] if r["cls"] in OFFICIAL)
        if J:
            out += [f"- 「不一致: 複製規則」の {len(rule)} 行（{'、'.join(names)}）は、同じ本のゼロ規則の実行"
                    "（`m2` / `results_m2_board.tsv`）がどれも pass c（縮小 Rust と全長語一致）であることで説明する。RTL の各ユニットの"
                    "計算はゼロ規則で確かめられており、公式との違いは存在しないユニットのデータが複製でないことによる。"]
            if part:
                out += [f"  - 「公式 = 縮小 Rust なのに RTL ≠ 公式」が 0 でない {len(part)} 行（{ex} など）は、公式の実行で存在しない"
                        "ユニットが 0（または単位元）を出し、複製規則は実装したユニットの値の写しを出すところ。これも SPMD でないことによる。"]
            out += ["  - 複製規則の正解を作る道具はない（公式が正解になるのは SPMD の本だけ）。そのためこの行は規則で説明するもので、"
                    f"長語ごとに確かめたものではない。複製規則の RTL は、`m2rep` で公式と一致した {npass} 本、WP37 の直接試験 "
                    "`replica_forms`（1,536 長語）、実機の hello_world で確かめてある。"]
        else:
            out += [f"- The {len(rule)} \"replica rule\" rows ({', '.join(names)}) are explained "
                    "by the zero-rule run of the same program (`m2` / `results_m2_board.tsv`) being pass c (every long "
                    "word equals the reduced Rust): the RTL units compute correctly under the zero rule, and the "
                    "official differs because the missing units do not hold copies."]
            if part:
                out += [f"  - In the {len(part)} rows where \"RTL ≠ official where official = reduced Rust\" is "
                        f"not 0 ({ex}, ...), the missing units of the official run contribute zero (or the identity) "
                        "while the replica rule contributes copies of the implemented unit: again not SPMD."]
            out += ["  - No tool computes a replica-rule reference (the official is one only for SPMD programs), so "
                    "these rows are explained by the rule, not checked long word by long word. The replica RTL "
                    f"itself is checked by the {npass} `m2rep` programs that match the official, the WP37 directed "
                    "test `replica_forms` (1,536 long words) and hello_world on the board."]
    return out + [""]


def render_repro(lang) -> list:
    J = lang == "ja"
    out = [f"## {t('s_rep', lang)}", ""]
    lines = [
        ("# 全構成の回帰（Verilator、9 構成 3,816 本、約 25 分）。表は build/all/results_<構成>.tsv"
         if J else "# every configuration (Verilator, 9 configurations, 3,816 programs, about 25 min); tables in "
                   "build/all/results_<config>.tsv"),
        "python mncore/sim/regress/all.py",
        ("# コミット済みの表との比較（構成ごと）" if J else "# compare with a committed table (per configuration)"),
        "python mncore/sim/regress/cmp_tables.py mncore/sim/regress/results_vpe16_ux3.tsv mncore/sim/regress/build/all/results_m3.tsv",
        ("# 証拠（E_RANGE の原因と不一致の長語）を build/ のジョブから集める" if J else
         "# collect the evidence (E_RANGE causes, mismatch long words) from the build/ jobs"),
        "python mncore/sim/regress/conformance.py --collect",
        ("# この文書を作る / 最新か確かめる" if J else "# write these documents / check that they are up to date"),
        "python mncore/sim/regress/conformance.py",
        "python mncore/sim/regress/conformance.py --check",
        ("# 実機の M3 の表を差し替える（WP44 の後）" if J else "# use another M3 board table (after WP44)"),
        "python mncore/sim/regress/conformance.py --hw M3=mncore/fpga/top_m3/logs/<table>.tsv",
    ]
    out += ["```"] + lines + ["```", ""]
    if J:
        out += ["- 最初の回帰には公式（WSL の `assemble3` / `gpfn3_package_main`）と縮小 Rust（`topo_rs`）の結果のキャッシュが要る"
                "（`mncore/sim/regress/README.md`）。公式のバイナリはこのリポジトリに含まない。",
                "- 実機の表は各ビットストリームの `hwrun.py` / `mnrun.py regress` が書く（`mncore/fpga/*/`、"
                "`mncore/tools/host/mnrun.py`）。", ""]
    else:
        out += ["- The first regression needs the cached official results (WSL `assemble3` / `gpfn3_package_main`) and "
                "the reduced Rust results (`topo_rs`); see `mncore/sim/regress/README.md`. The official binaries are "
                "not part of this repository.",
                "- The hardware tables are written by each bitstream's `hwrun.py` or by `mnrun.py regress` "
                "(`mncore/fpga/*/`, `mncore/tools/host/mnrun.py`).", ""]
    return out


# ------------------------------------------------------------------------------------------- --collect
RANGE_RE = re.compile(r"E_RANGE: (\S+) (\S+) (long word|word) address (\d+)(?: \(\d+ words\))? is outside the "
                      r"capacity of (\d+) (long words|words)")
ZERO_ONLY = "rtl 0 where it differs (units)"   # WP45: see mismatch_evidence / classify
EV_COLS = ["config", "path", "result", "rust", "cause", "n_off", "n_rust", "n_off_rust", "n_off_only", "rust_pairs",
           "spaces"]


def collect(names) -> int:
    import run as rg   # noqa: E402  (the configuration globals: reloaded per configuration)
    out = []
    for c in SIM:
        if names and c["name"] not in names:
            continue
        rg = importlib.reload(rg)
        rg.setup(rg.parser().parse_args(c["args"]))
        defines = [c["args"][i + 1] for i, a in enumerate(c["args"]) if a == "--define"]
        ftag = "".join(f"_{d.replace('=', '')}" for d in defines)
        nrow = 0
        for r in read_tsv(HERE / c["table"]):
            res = shown(r)
            if not (res.startswith("E_RANGE") or res.startswith("mismatch")):
                continue
            job = rg.BUILD / rg.prog_name(r["path"])
            rust = (job / "rust.status").read_text().strip() if (job / "rust.status").exists() else ""
            e = dict(config=c["name"], path=r["path"], result=res, rust=rust, cause="", n_off="", n_rust="",
                     n_off_rust="", n_off_only="", rust_pairs="", spaces="")
            if res.startswith("E_RANGE"):
                e["cause"] = range_cause(rg, job, rust, word_of(r.get("detail", "")))
            else:
                mismatch_evidence(rg, job, ftag, e, pairs=c["rule"] == "zero")
            out.append(e)
            nrow += 1
        print(f"[collect] {c['name']}: {nrow} rows ({rg.BUILD})")
    if names and EVIDENCE.exists():
        keep = [r for r in read_tsv(EVIDENCE) if r["config"] not in names]
        out = keep + out
    order = {c["name"]: i for i, c in enumerate(SIM)}
    out.sort(key=lambda e: (order[e["config"]], e["path"]))
    text = "\t".join(EV_COLS) + "\n" + "".join("\t".join(e[k] for k in EV_COLS) + "\n" for e in out)
    EVIDENCE.write_text(text, encoding="utf-8", newline="\n")
    print(f"[collect] {len(out)} rows -> {EVIDENCE.relative_to(ROOT)}")
    return 0


def range_cause(rg, job: Path, rust: str, word) -> str:
    log = job / "rust.log"
    if rust.startswith("range") and log.exists():
        m = RANGE_RE.search(log.read_text(encoding="utf-8", errors="replace"))
        if m:
            space, _loc, _unit, _addr, cap, cunit = m.groups()
            return f"{space} beyond {int(cap):,} {cunit}"
    # no reduced-Rust message: decode the word that stopped
    asm = job / "official.asm"
    if word is None or not asm.exists():
        return ""
    entries, _, _ = rg.parse_official_asm(asm.read_text(encoding="utf-8"))
    if word >= len(entries):
        return ""
    tag, w = entries[word]
    if tag == "m":
        def mf(pos, width):
            return (w >> (82 - pos - width)) & ((1 << width) - 1)
        return f"MV {MMODE[mf(1, 3)]} {TMODE[mf(4, 3)]} /n{mf(69, 11) * 16} beyond L2BM / PDM / DRAM"
    return "j word (no reduced-Rust message)"


def mismatch_evidence(rg, job: Path, ftag: str, e: dict, pairs: bool) -> None:
    """Long-word counts of a mismatch; pairs: also the distinct RTL / reduced-Rust value pairs (zero rule, where
    the reduced Rust is a reference)."""
    f = job / f"rtl{ftag}.ndmp"
    if not f.exists() or not (job / "official.ndmp").exists():
        e["cause"] = "no RTL dump"
        return
    off = rg.keep_records(rg.ndmp.read(str(job / "official.ndmp"))[0])
    rtl = rg.keep_records(rg.ndmp.read(str(f))[0])
    rust = rg.keep_records(rg.ndmp.read(str(job / "rust.ndmp"))[0]) if (job / "rust.ndmp").exists() and \
        e["rust"] == "ok" else None
    keys = set(off) | set(rtl) | (set(rust) if rust is not None else set())
    d_off = {k for k in keys if off.get(k) != rtl.get(k)}
    e["n_off"] = str(len(d_off))
    e["spaces"] = ",".join(sorted({k[0] for k in d_off}))
    if rust is None:
        # WP45: the zero rule without a reduced-Rust run: the RTL has 0 where it differs, the official not, in the units
        if d_off and all(not rtl.get(k) and off.get(k) and k[0] in ("DRAM", "L2BM", "L1BM") for k in d_off):
            e["cause"] = ZERO_ONLY
        return
    d_rust = {k for k in keys if rust.get(k) != rtl.get(k)}
    d_or = {k for k in keys if off.get(k) != rust.get(k)}
    e["n_rust"] = str(len(d_rust))
    e["n_off_rust"] = str(len(d_or))
    e["n_off_only"] = str(len(d_off - d_or))
    if pairs:
        vals = sorted({f"{rtl.get(k, 0):016x}/{rust.get(k, 0):016x}" for k in d_rust})
        e["rust_pairs"] = ";".join(vals[:8]) + (";..." if len(vals) > 8 else "")


# ------------------------------------------------------------------------------------------- main
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="compare the documents with the tables; write nothing")
    ap.add_argument("--collect", action="store_true", help="write conformance_evidence.tsv from the build/ jobs")
    ap.add_argument("--config", help="--collect: only these configurations (comma separated)")
    ap.add_argument("--hw", action="append", default=[], help="NAME=TABLE: another table for a hardware entry")
    a = ap.parse_args(argv)
    import all as allpy   # noqa: E402
    want = {n_: args for n_, args in allpy.CONFIGS}
    have = {c["name"]: c["args"] for c in SIM}
    if want != have:
        diff = sorted({(k, tuple(v)) for k, v in want.items()} ^ {(k, tuple(v)) for k, v in have.items()})
        raise SystemExit(f"conformance.SIM differs from all.CONFIGS: {diff}")
    if a.collect:
        return collect(set(a.config.split(",")) if a.config else set())
    override = {}
    names = {h["name"] for h in HW}
    for item in a.hw:
        k, _, v = item.partition("=")
        if k not in names:
            raise SystemExit(f"--hw: no hardware entry {k!r} ({', '.join(sorted(names))})")
        override[k] = v
    model = build_model(override)
    missing = [(sm["cfg"]["name"], r["path"]) for sm in model["sims"] for r in sm["rows"]
               if r["cls"] in ("range", "range_rust", "mm_unknown") and not r["ev"]]
    if missing:
        print(f"[warn] {len(missing)} E_RANGE / mismatch rows without evidence (run --collect after all.py): "
              f"{missing[:3]}")
    bad = 0
    for lang, path in DOCS.items():
        text = render(model, lang)
        if a.check:
            cur = path.read_text(encoding="utf-8") if path.exists() else ""
            if cur != text:
                print(f"[check] {path.relative_to(ROOT)} is not up to date")
                bad = 1
            else:
                print(f"[check] {path.relative_to(ROOT)} up to date")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
            print(f"wrote {path.relative_to(ROOT)}")
    s = Counter()
    for sm in model["sims"]:
        s.update(counts(sm["rows"]))
    print("simulation: " + ", ".join(f"{k} {s[k]}" for k in CLASS_KEYS if s[k]))
    return bad


if __name__ == "__main__":
    sys.exit(main())
