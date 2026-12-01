# 公式エミュレータとの適合

このページは `python mncore/sim/regress/conformance.py` が、コミット済みの表とログから生成する（WP40）。手で直さない。表かスクリプトを直して、もう一度実行する。English: [../conformance.md](../conformance.md)。

## 目次

- [1. 正解の決め方](#1-正解の決め方)
- [2. 構成](#2-構成)
- [3. シミュレーション: 構成ごとの結果](#3-シミュレーション-構成ごとの結果)
- [4. 実機: ビットストリームごとの結果](#4-実機-ビットストリームごとの結果)
- [5. コーパスの群ごとの結果](#5-コーパスの群ごとの結果)
- [6. まだ動かないもの](#6-まだ動かないもの)
- [7. 不一致](#7-不一致)
- [8. 再現](#8-再現)

**要約**

- シミュレーション: 9 構成で計 3,816 本（構成ごとの本の数の和）。そのうち 2,690 本（70.5 %）が正解（公式、または存在しないユニットが関わるときは縮小トポロジの Rust Sim）と一致した。不一致は 84 本で、すべて既知の理由で説明できる。**未知の不一致は 0 本**。ほかは E_UNSUPPORTED 846 本と E_RANGE 196 本。
- 公式エミュレータが実行できたコーパスの 811 本のうち、どれかの構成で正解と一致するものは 642 本（79.2 %）。残りは 6.3 節の「どこでも動かないもの」。
- 実機: 17 個の表で計 3,637 本。そのうち 3,610 本が同じ構成の RTL シミュレーションと同じ結果（残る 27 本は、mnrun が計画（`mnplan.py`）の予想どおり E_UNSUPPORTED で止まる本。組のどのメンバーも持たないユニットの組み合わせか、どの境目でも隠れた状態が生きている。比べた RTL は全ユニット入り）。実機で正解と一致した本は、重複を除いて 609 本。未知の不一致は 0 本。

## 1. 正解の決め方

- **正解は公式エミュレータ `gpfn3_package_main`**（judge 同梱の v20240826）。Rust Sim（`third_party/mncore/viz/core`）は次点で、公式と食い違ったら公式に合わせる（契約 §1、[divergences.md](../divergences.md)）。
- 公式は常にチップ全体（4096 PE）を実行し、そのダンプから実装したユニットの状態を切り出して比べる（契約 §3 の (b)）。比べるのはプローブ（実装した PE の最後の全状態と、M2 以降は L1BM、L2BM、DRAM）とプログラム自身の `d get`。PDM は比べない（公式の `d get $p` は DRAM を出す）。
- データが存在しないユニット（ほかの MAB / L1B / L2B / グループ）に出入りするときは、規則で正解が変わる（契約 §3）。
  - **ゼロ規則**（既定）: 存在しないユニットへの転送は捨て、そこからの縮約・結合の入力は 0 とする。正解は、同じ縮小トポロジで実行した Rust Sim（`mncore/sim/regress/topo_rs` の `topo_dump`、契約 §3 の (a)）。
  - **複製規則**（`REPLICA=1`）: 存在しない MAB / L1B を実装したものの複製とみなす。正解は公式で、全ユニットが同じデータを持つ（SPMD 的な）本だけが一致しうる。L2B とグループはゼロ規則のまま。
  - データの移動が実装したユニットの中で閉じる本は、どちらの規則でも公式と一致する。
- 分類（どの本もどれか 1 つに入る）:

| 分類 | 意味 | 表の値（run.py） |
| --- | --- | --- |
| 公式と一致 | RTL = 公式（切り出し）。M2 以降では縮小 Rust とも一致（データが閉じる） | pass、pass b |
| 公式と一致（複製規則） | 複製規則で RTL = 公式。ゼロ規則の縮小 Rust は違う（SPMD 的な本） | 複製規則の pass b (rust differs) |
| 公式と一致（Rust は違う） | ゼロ規則で RTL = 公式 ≠ 縮小 Rust（Rust の既知の食い違い） | ゼロ規則の pass b (rust differs) |
| 縮小 Rust と一致 | RTL = 縮小 Rust ≠ 公式（存在しないユニットが関わる。ゼロ規則） | pass c |
| 不一致: 複製規則 | 複製規則で RTL ≠ 公式。同じ本のゼロ規則の実行は pass c（公式は存在しないユニットのデータに依存し、それが複製でない） | mismatch |
| 不一致: ゼロ規則 + Rust の食い違い | ゼロ規則で RTL ≠ 公式・縮小 Rust。RTL が公式と違う長語は公式 ≠ 縮小 Rust の長語だけ（ゼロ規則）、縮小 Rust と違う長語は既知の食い違いの値の組だけ | mismatch |
| 不一致: ゼロ規則（縮小 Rust なし） | ゼロ規則で RTL ≠ 公式、縮小 Rust の実行がない（Rust Sim が読めない）。違う長語はすべて DRAM / L2BM / L1BM で、RTL が 0、公式が 0 以外（存在しないユニットのデータ） | mismatch (rust parse_error) |
| 不一致: 未知 | 上のどれでも説明できない不一致 | mismatch |
| E_UNSUPPORTED | その構成にない命令・欄・使い方で止まった（欄の名前は `j_flat.yaml` / `m.yaml`） | E_UNSUPPORTED <欄> |
| E_RANGE（Rust と同じ） | 縮小した容量の外へのアクセスで止まった。縮小 Rust も同じ語で範囲外 | E_RANGE as rust |
| E_RANGE（その他） | E_RANGE で、縮小 Rust と突き合わせられないもの | E_RANGE |
| E_DECODE / timeout / error | ll = 10 の語 / 時間切れ / 試験台の誤り |  |

- 「正解と一致」は、公式と一致する 3 つと「縮小 Rust と一致」の和。

## 2. 構成

**シミュレーション**（`mncore/sim/regress/all.py` の 9 構成。RTL のテストベンチ `tb_core`）

| 構成 | WP | コマンド | PE | LM（長語） | ユニット | 規則 | 本の選び方 | 本 | デバイス |
| --- | --- | --- | --- | ---: | --- | --- | --- | ---: | --- |
| `pes1` | WP20, WP35 | run.py | 1 | 512 | 整数 ALU、MAU、FP ALU（FPALU 1）、bfn（4 PE が要る） | 閉じた本だけ | コーパスの `pe1 = yes`: PE だけ、LM 256 長語未満、実行時の LM 番地なし | 260 | 載る: LUT4 71.1 %（WP35 の FPALU 1 の版。その実機のログはコミットされていない） |
| `pes4` | WP30 | run.py --pes 4 | 4（1 MAB） | 256 | 整数 ALU、MAU、FP ALU、bfn | 閉じた本だけ | pes1 と同じ 260 本 | 260 | 1 本には載らない（yosys 105 %、WP30）。実機は A / B に分ける |
| `mat` | WP36 | run.py --pes 4 --matrix --define TB_MAT=1 | 4（1 MAB） | 256 | pes4 + 行列レジスタと行列 MAU（MAT 1） | 閉じた本だけ | 行列の群だけの理由で pe1 から外された本 | 122 | MAU / FP ALU と一緒には載らない（WP36）。実機 M1 は FPALU 0、MAU 0、BFN 1、MAT 1 |
| `m2` | WP37 | run.py --m2 | 4（1 MAB） | 256 | pes4 + L1BM（1,024）+ L2BM（2,048）+ MV + PDM / DRAM | ゼロ | L1BM / L2BM / MV の群の理由で pe1 から外された本（行列なし） | 247 | 載らない（MAU だけでも yosys 95.6 %、WP37）。実機は M2a、mnrun の組 |
| `m2rep` | WP37 | run.py --m2 --define TB_REPLICA=1 | 4（1 MAB） | 256 | m2 を複製規則（REPLICA 1）で | 複製 | m2 と同じ本 | 247 | 載らない（m2 と同じ）。実機は M2aR |
| `vpe1` | WP34 | run.py --vpe 1 --m2 | 4（1 仮想 MAB） | 2,048 | 仮想 PE（状態は SDRAM）、m2 の全ユニット | ゼロ | m2 と同じ本 | 247 | 載らない（yosys 126.6 %、WP34） |
| `vpe16` | WP34 | run.py --vpe 16 | 64（16 MAB） | 2,048 | 仮想 PE、行列を除く全ユニット（演算器は別々） | ゼロ | 公式エミュレータが実行できた全本 | 811 | 載らない（yosys 130.7 %、WP39 の UX 0）。実機 V64 / V64L1 は一部のユニット |
| `m3` | WP39 | run.py --vpe 16 --define TB_UX=3 | 64（16 MAB） | 2,048 | vpe16 を共有の演算器 mn_ux（UX 3）で: 行列を除く全ユニット | ゼロ | 公式エミュレータが実行できた全本 | 811 | 載る: 実機 M3、LUT4 15,428 (74.4 %), 36.8 MHz |
| `m4l2` | WP45 | run.py --vpe 16 --define TB_UX=3 --define TB_L2SD=1 --define TB_L1AW=11 | 64（16 MAB） | 2,048 | m3 の L2BM を SDRAM に（L2SD 1、チップと同じ 32,768 長語）、L1BM を 2,048 長語に | ゼロ | 公式エミュレータが実行できた全本 | 811 | M4 の記憶（実機は WP47。yosys の見積もりは mncore/status/WP-45.md） |

- どの構成も GRF 256 長語、T 8 長語。M2 以降は L1BM 1,024、L2BM 2,048、PDM 2^17、DRAM 2^19 長語。
- シミュレーションの構成は RTL の機能の範囲を示す。載るかどうかは「デバイス」の列（LUT4 は nextpnr の値、上限の目安は 75 %）。

**実機**（Tang Nano 20K、コア 27 MHz。表は `mncore/fpga/*/logs/`）

| 実機 | WP | PE | LM | ユニット | LUT4、コアの Fmax | 表 |
| --- | --- | ---: | ---: | --- | --- | --- |
| 1PE-F0 | WP21 | 1 | 512 | 整数 ALU、MAU | 14,872 (71.7 %), 56.0 MHz | `mncore/fpga/top_1pe/logs/hw_stage1_FPALU0.tsv` |
| 1PE-F3 | WP21 | 1 | 512 | 整数 ALU、MAU、floor / ftoi / fmax / fmin を除く FP ALU（FPALU 3） | 15,582 (75.1 %), 48.1 MHz | `mncore/fpga/top_1pe/logs/hw_stage2_FPALU3.tsv` |
| MAB-A | WP30 | 4 | 256 | 整数 ALU、MAU | 15,552 (75.0 %), 48.0 MHz | `mncore/fpga/top_mab/logs/hw_A_FPALU0_MAU1_BFN0.tsv` |
| MAB-A (WP37) | WP37 | 4 | 256 | 整数 ALU、MAU（WP37 の RTL） | 13,420 (64.7 %), 42.0 MHz | `mncore/fpga/top_m2/logs/hw_mabA_wp37_FPALU0_MAU1_BFN0.tsv` |
| MAB-B | WP30 | 4 | 256 | 整数 ALU、FP ALU（FPALU 3）、bfn | 14,737 (71.1 %), 49.4 MHz | `mncore/fpga/top_mab/logs/hw_B_FPALU3_MAU0_BFN1.tsv` |
| M1 | WP36 | 4 | 256 | 整数 ALU、bfn、行列 | 14,956 (72.1 %), 43.6 MHz | `mncore/fpga/top_mab/logs/hw_M1_FPALU0_MAU0_BFN1_MAT1.tsv` |
| M1 (matrix set) | WP36 | 4 | 256 | M1 で mat の本 | 14,956 (72.1 %), 43.6 MHz | `mncore/fpga/top_mab/logs/hw_M1_FPALU0_MAU0_BFN1_MAT1_mat.tsv` |
| M2a | WP37 | 4 | 256 | 整数 ALU、L1BM、L2BM、MV | 15,177 (73.2 %), 32.1 MHz | `mncore/fpga/top_m2/logs/hw_M2a_FPALU0_MAU0_BFN0.tsv` |
| M2a (LED design) | WP37 | 4 | 256 | M2a（LED の方針の最終版）で 45 本 | 14,928 (72.0 %), 32.9 MHz | `mncore/fpga/top_m2/logs/hw_M2a_final_list45.tsv` |
| M2aR | WP37 | 4 | 256 | M2a の複製規則版 | 15,493 (74.7 %), 27.8 MHz | `mncore/fpga/top_m2/logs/hw_M2aR_FPALU0_MAU0_BFN0_REPLICA1.tsv` |
| V64 | WP34 | 64 | 2,048 | 仮想 PE、整数 ALU だけ | 9,708 (46.8 %), 41.9 MHz | `mncore/fpga/top_vpe/logs/hw_V64.tsv` |
| V64L1 | WP34 | 64 | 2,048 | V64 + L1BM（16 MAB） | 13,588 (65.5 %), 40.0 MHz | `mncore/fpga/top_vpe/logs/hw_V64L1.tsv` |
| mnrun set | WP38 | 4 | 256 | メンバー M2a / MAU / MAUF3 / L1MAU を mnrun.py が切り替える | M2a 14,897 (71.8 %), 30.3 MHz; MAU 14,489 (69.9 %), 44.5 MHz; MAUF3 14,216 (68.6 %), 44.1 MHz; L1MAU 15,371 (74.1 %), 40.4 MHz | `mncore/fpga/multi/logs/hw_regress_zero.tsv` |
| mnrun set (d get check) | WP38 | 4 | 256 | d get の変更の後の mnrun の組で 10 本 | - | `mncore/fpga/multi/logs/hw_gets_check.tsv` |
| M3 | WP39, WP44 | 64 | 2,048 | 仮想 PE 64、行列を除く全ユニット（共有の演算器）。HASH_MEM（WP44） | 15,428 (74.4 %), 36.8 MHz | `mncore/fpga/top_m3/logs/hw_m3h_m2_all.tsv` |
| M3 (64-PE set) | WP44 | 64 | 2,048 | M3 で 64 PE の回帰の全本（results_vpe16_ux3.tsv） | 15,428 (74.4 %), 36.8 MHz | `mncore/fpga/top_m3/logs/hw_m3h_vpe16_all.tsv` |
| M3 (FizzBuzz) | WP39 | 64 | 2,048 | M3 で problems/challenge/20.fizzbuzz/answer.vsm | 15,419 (74.4 %), 38.0 MHz | `mncore/fpga/top_m3/logs/hw_m3_fizzbuzz.tsv` |

## 3. シミュレーション: 構成ごとの結果

| 構成 | 本 | 公式と一致 | 公式と一致（複製規則） | 縮小 Rust と一致 | 不一致: 複製規則 | 不一致: ゼロ規則 + Rust の食い違い | 不一致: ゼロ規則（縮小 Rust なし） | E_UNSUPPORTED | E_RANGE（Rust と同じ） | E_RANGE（その他） | 正解と一致 | 説明できない |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `pes1` | 260 | 259 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 259 (99.6 %) | 0 |
| `pes4` | 260 | 260 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 260 (100.0 %) | 0 |
| `mat` | 122 | 122 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 122 (100.0 %) | 0 |
| `m2` | 247 | 100 | 0 | 95 | 0 | 0 | 0 | 0 | 51 | 1 | 195 (78.9 %) | 0 |
| `m2rep` | 247 | 100 | 17 | 8 | 70 | 0 | 0 | 0 | 51 | 1 | 125 (50.6 %) | 0 |
| `vpe1` | 247 | 100 | 0 | 105 | 0 | 13 | 0 | 0 | 28 | 1 | 205 (83.0 %) | 0 |
| `vpe16` | 811 | 424 | 0 | 76 | 0 | 0 | 0 | 280 | 30 | 1 | 500 (61.7 %) | 0 |
| `m3` | 811 | 424 | 0 | 76 | 0 | 0 | 0 | 280 | 30 | 1 | 500 (61.7 %) | 0 |
| `m4l2` | 811 | 439 | 0 | 85 | 0 | 0 | 1 | 285 | 1 | 0 | 524 (64.6 %) | 0 |
| **計** | 3,816 | 2,228 | 17 | 445 | 70 | 13 | 1 | 846 | 191 | 5 | 2,690 (70.5 %) | 0 |

- 表はコミット済みの `mncore/sim/regress/results*.tsv`（2 章の構成の行の表）から数える。
- `m2rep` の「縮小 Rust と一致」は、複製規則でも結果がゼロ規則と同じになった本（たとえば、複製規則の対象でない L2B / グループの段の転送や、`l1bmrsor` のように複製しても値が変わらない縮約）。どれも同じ本のゼロ規則の実行（`m2`）は pass c。複製規則の正解（公式）とは違うが、規則で説明できる。

## 4. 実機: ビットストリームごとの結果

| 実機 | 本 | RTL と同じ | 公式と一致 | 縮小 Rust と一致 | 不一致: 複製規則 | E_UNSUPPORTED | E_RANGE（Rust と同じ） | E_RANGE（その他） | 正解と一致 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1PE-F0 | 260 | 260 / 260 | 242 | 0 | 0 | 18 | 0 | 0 | 242 (93.1 %) |
| 1PE-F3 | 260 | 260 / 260 | 256 | 0 | 0 | 4 | 0 | 0 | 256 (98.5 %) |
| MAB-A | 260 | 260 / 260 | 242 | 0 | 0 | 18 | 0 | 0 | 242 (93.1 %) |
| MAB-A (WP37) | 260 | 260 / 260 | 242 | 0 | 0 | 18 | 0 | 0 | 242 (93.1 %) |
| MAB-B | 260 | 260 / 260 | 167 | 0 | 0 | 93 | 0 | 0 | 167 (64.2 %) |
| M1 | 260 | 260 / 260 | 161 | 0 | 0 | 99 | 0 | 0 | 161 (61.9 %) |
| M1 (matrix set) | 122 | 122 / 122 | 109 | 0 | 0 | 13 | 0 | 0 | 109 (89.3 %) |
| M2a | 247 | 247 / 247 | 79 | 55 | 0 | 82 | 31 | 0 | 134 (54.3 %) |
| M2a (LED design) | 45 | 45 / 45 | 26 | 19 | 0 | 0 | 0 | 0 | 45 (100.0 %) |
| M2aR | 247 | 247 / 247 | 85 | 0 | 49 | 82 | 31 | 0 | 85 (34.4 %) |
| V64 | 63 | 63 / 63 | 63 | 0 | 0 | 0 | 0 | 0 | 63 (100.0 %) |
| V64L1 | 37 | 37 / 37 | 37 | 0 | 0 | 0 | 0 | 0 | 37 (100.0 %) |
| mnrun set | 247 | 220 / 247 | 94 | 76 | 0 | 27 | 50 | 0 | 170 (68.8 %) |
| mnrun set (d get check) | 10 | 10 / 10 | 2 | 8 | 0 | 0 | 0 | 0 | 10 (100.0 %) |
| M3 | 247 | 247 / 247 | 143 | 75 | 0 | 0 | 28 | 1 | 218 (88.3 %) |
| M3 (64-PE set) | 811 | 811 / 811 | 424 | 76 | 0 | 280 | 30 | 1 | 500 (61.7 %) |
| M3 (FizzBuzz) | 1 | 1 / 1 | 0 | 1 | 0 | 0 | 0 | 0 | 1 (100.0 %) |

- 「RTL と同じ」: 分類・ステップ数・比べた長語数が、同じ構成の RTL シミュレーションの表と同じ本の数。RTL の表がコミットされている構成（`M2a`, `M2a (LED design)`, `M2aR`, `V64`, `V64L1`, `mnrun set`, `mnrun set (d get check)`, `M3`, `M3 (64-PE set)`, `M3 (FizzBuzz)`）はここで比べ直す。ほかは実行時に `hwrun.py` が記録した列（`vs_rtl`）による。`MAB-A (WP37)` は同じ構成の WP30 の実機の表（全本が RTL と同じ）と比べる。
- `mnrun set` の RTL は全ユニット入りの `results_m2.tsv`。違う本は E_UNSUPPORTED で止まる本で、組のどのメンバーも持たないユニットの組み合わせか、手前のどの境目でも隠れた状態（`$aluf` など）が生きている（6.2 節の計画の理由）。計画（`mnplan.py`）の予想どおりの本は 247 本。
- M3 の行は `mncore/fpga/top_m3/logs/hw_m3h_m2_all.tsv`（247 本）から作る。M3 の実機をもう一度回したら、`conformance.py` の `HW` の M3 の `table` をその表にするか、この表を置き換えて、もう一度実行する（`--hw M3=<表>` は書き換えずに試すとき）。
- 数えていない実機のログ:
  - `mncore/fpga/top_1pe/logs/hw_stage1_FPALU0_wp20rtl.tsv`: 1PE-F0 の最初の実行（WP20 の RTL）。hw_stage1_FPALU0.tsv で置き換え
  - `mncore/fpga/top_m3/logs/hw_m3_m2_c.tsv`: M3 の実行の最後の部分。hw_m3_m2_all.tsv にまとめた
  - `mncore/fpga/top_m3/logs/hw_m3a_fizzbuzz.tsv`: 11-26 の M3（LUT4 79.6 %）。最終版で置き換え
  - `mncore/fpga/top_m3/logs/hw_m3_m2_all.tsv`: WP39 の M2 の本の実行（HASH_MEM のない M3、d get をすべて読む、9,074 秒）。hw_m3h_m2_all.tsv（WP44、全本で同じ分類）で置き換え
  - `mncore/fpga/top_m3/logs/hw_m3h_quick.tsv`: WP44: hwrun.py --quick（M2 の本の 15 本）。hw_m3h_m2_all.tsv と同じ行
  - `mncore/fpga/top_m3/logs/hw_m3h_m2_cold.tsv`: WP44: M2 の本を計画のキャッシュなしでもう一度（最初の回の時間）。hw_m3h_m2_all.tsv と同じ行
  - `mncore/fpga/top_m3/logs/hw_m3h_fullread25.tsv`: WP44: 25 本を hwrun.py --full-read で（d get をすべて読む）。hw_m3h_m2_all.tsv と同じ行
  - `mncore/fpga/top_m3/logs/hw_m3_quick15_before_w0.tsv`: WP44 の時間の測定: --quick の 15 本を WP39 の M3 で、WP44 の前のホストのツールで
  - `mncore/fpga/top_m3/logs/hw_m3_quick15_before_wp43w4096.tsv`: WP44 の時間の測定: hw_m3_quick15_before_w0.tsv を WP43 の --window 4096 で
  - `mncore/fpga/top_m3/logs/hw_m3_quick15_batched.tsv`: WP44 の時間の測定: 15 本を WP39 の M3（HASH_MEM なし）で、WP44 のまとめ送り（全読み出し）で
- 1 PE の全部入り（FPALU 1、MAU 1）の実機の回帰（WP35、259 / 260 が公式と一致）は、ログがコミットされていないので表にない。

**デモ**（`mncore/demo/logs/`、WP41）

| ログ | プログラム | 実機 | 結果 |
| --- | --- | --- | --- |
| `mncore/demo/logs/fizzbuzz_int_seq.log` | mncore/demo/programs/fizzbuzz_int.vsm, input: the numbers 1..32768 (8 per PE) | words 0-26 on V64 | PASS (512 numbers on 64 PEs, as the official emulator and Python) |
| `mncore/demo/logs/fizzbuzz_int_seq_no_official.log` | mncore/demo/programs/fizzbuzz_int.vsm, input: the numbers 1..32768 (8 per PE) | words 0-26 on V64 | PASS (512 numbers on 64 PEs, as the official emulator and Python) |
| `mncore/demo/logs/fizzbuzz_int_testcase.log` | mncore/demo/programs/fizzbuzz_int.vsm, input: third_party/mncore/problems/challenge/23.fizzbuzz-pe/testcase.vsm | words 0-26 on V64 | PASS (512 numbers on 64 PEs, as the official emulator and Python) |
| `mncore/demo/logs/fizzbuzz_pe_seq.log` | third_party/mncore/problems/challenge/23.fizzbuzz-pe/main.vsm, input: the numbers 1..32768 (8 per PE) | words 0-8 on L1MAU | PASS (32 numbers on 4 PEs, as the official emulator and Python) |
| `mncore/demo/logs/fizzbuzz_pe_seq_no_official.log` | third_party/mncore/problems/challenge/23.fizzbuzz-pe/main.vsm, input: the numbers 1..32768 (8 per PE) | words 0-8 on L1MAU | PASS (32 numbers on 4 PEs, as the official emulator and Python) |
| `mncore/demo/logs/fizzbuzz_pe_seq_reuse.log` | third_party/mncore/problems/challenge/23.fizzbuzz-pe/main.vsm, input: the numbers 1..32768 (8 per PE) | words 0-8 on L1MAU | PASS (32 numbers on 4 PEs, as the official emulator and Python) |
| `mncore/demo/logs/fizzbuzz_pe_testcase.log` | third_party/mncore/problems/challenge/23.fizzbuzz-pe/main.vsm, input: third_party/mncore/problems/challenge/23.fizzbuzz-pe/testcase.vsm | words 0-8 on L1MAU | PASS (32 numbers on 4 PEs, as the official emulator and Python) |
| `mncore/demo/logs/hello.log` | third_party/mncore/problems/challenge/21.hello-world/main.vsm with its testcase | words 0-3 on MAU, words 4-8 on M2aR | PASS ("Hello, world!", as the official emulator) |
| `mncore/demo/logs/hello_no_official.log` | third_party/mncore/problems/challenge/21.hello-world/main.vsm with its testcase | words 0-3 on MAU, words 4-8 on M2aR | PASS ("Hello, world!", as the official emulator) |
| `mncore/demo/logs/hello_zero.log` | third_party/mncore/problems/challenge/21.hello-world/main.vsm with its testcase | words 0-3 on MAU, words 4-8 on M2a | PASS (zero rule: the missing MABs / L1Bs add zeros to the reductions, so the bytes are not "Hello, world!" as on the 4096-PE official emulator) |

## 5. コーパスの群ごとの結果

群はコーパスの `groups`（`mncore/tools/golden/corpus.tsv`）。セルは「正解と一致 / 本」。

| 構成 | PE だけ（ALU / FP / MAU） | d set / get だけ | L1BM | L2BM / MV | 行列 |
| --- | ---: | ---: | ---: | ---: | ---: |
| `pes1` | 141 / 142 | 118 / 118 | - | - | - |
| `pes4` | 142 / 142 | 118 / 118 | - | - | - |
| `mat` | - | - | - | - | 122 / 122 |
| `m2` | - | - | 87 / 91 | 108 / 156 | - |
| `m2rep` | - | - | 59 / 91 | 66 / 156 | - |
| `vpe1` | - | - | 88 / 91 | 117 / 156 | - |
| `vpe16` | 147 / 147 | 119 / 119 | 88 / 91 | 130 / 156 | 16 / 298 |
| `m3` | 147 / 147 | 119 / 119 | 88 / 91 | 130 / 156 | 16 / 298 |
| `m4l2` | 147 / 147 | 119 / 119 | 91 / 91 | 151 / 156 | 16 / 298 |

<details>
<summary><code>pes1</code>: 群ごと</summary>

| 群 | 本 | 公式と一致 | E_UNSUPPORTED |
| --- | ---: | ---: | ---: |
| `(d set / get)` | 118 | 118 | 0 |
| `alu_int` | 39 | 39 | 0 |
| `alu_int,fp` | 5 | 5 | 0 |
| `alu_int,fp,mau` | 11 | 11 | 0 |
| `alu_int,mau` | 72 | 72 | 0 |
| `fp` | 5 | 4 | 1 |
| `fp,mau` | 4 | 4 | 0 |
| `mau` | 6 | 6 | 0 |

</details>

<details>
<summary><code>pes4</code>: 群ごと</summary>

| 群 | 本 | 公式と一致 |
| --- | ---: | ---: |
| `(d set / get)` | 118 | 118 |
| `alu_int` | 39 | 39 |
| `alu_int,fp` | 5 | 5 |
| `alu_int,fp,mau` | 11 | 11 |
| `alu_int,mau` | 72 | 72 |
| `fp` | 5 | 5 |
| `fp,mau` | 4 | 4 |
| `mau` | 6 | 6 |

</details>

<details>
<summary><code>mat</code>: 群ごと</summary>

| 群 | 本 | 公式と一致 |
| --- | ---: | ---: |
| `alu_int,fp,matrix` | 8 | 8 |
| `alu_int,fp,mau,matrix` | 7 | 7 |
| `alu_int,matrix` | 38 | 38 |
| `alu_int,mau,matrix` | 2 | 2 |
| `fp,matrix` | 63 | 63 |
| `fp,mau,matrix` | 1 | 1 |
| `mau,matrix` | 3 | 3 |

</details>

<details>
<summary><code>m2</code>: 群ごと</summary>

| 群 | 本 | 公式と一致 | 縮小 Rust と一致 | E_RANGE（Rust と同じ） | E_RANGE（その他） |
| --- | ---: | ---: | ---: | ---: | ---: |
| `alu_int,fp,mau,l1bm` | 21 | 1 | 20 | 0 | 0 |
| `alu_int,fp,mau,l1bm,l2bm,mv` | 25 | 3 | 1 | 20 | 1 |
| `alu_int,l1bm` | 35 | 30 | 4 | 1 | 0 |
| `alu_int,l1bm,l2bm` | 2 | 0 | 2 | 0 | 0 |
| `alu_int,l1bm,l2bm,mv` | 41 | 6 | 33 | 2 | 0 |
| `alu_int,mau,l1bm` | 30 | 15 | 12 | 3 | 0 |
| `alu_int,mau,l1bm,l2bm` | 1 | 0 | 1 | 0 | 0 |
| `alu_int,mau,l1bm,l2bm,mv` | 10 | 0 | 4 | 6 | 0 |
| `fp,mau,l1bm` | 3 | 2 | 1 | 0 | 0 |
| `l1bm` | 2 | 2 | 0 | 0 | 0 |
| `l1bm,l2bm,mv` | 62 | 35 | 16 | 11 | 0 |
| `mau,l1bm,l2bm,mv` | 1 | 0 | 1 | 0 | 0 |
| `mv` | 14 | 6 | 0 | 8 | 0 |

</details>

<details>
<summary><code>m2rep</code>: 群ごと</summary>

| 群 | 本 | 公式と一致 | 公式と一致（複製規則） | 縮小 Rust と一致 | 不一致: 複製規則 | E_RANGE（Rust と同じ） | E_RANGE（その他） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `alu_int,fp,mau,l1bm` | 21 | 1 | 6 | 0 | 14 | 0 | 0 |
| `alu_int,fp,mau,l1bm,l2bm,mv` | 25 | 3 | 0 | 0 | 1 | 20 | 1 |
| `alu_int,l1bm` | 35 | 30 | 0 | 0 | 4 | 1 | 0 |
| `alu_int,l1bm,l2bm` | 2 | 0 | 0 | 0 | 2 | 0 | 0 |
| `alu_int,l1bm,l2bm,mv` | 41 | 6 | 1 | 2 | 30 | 2 | 0 |
| `alu_int,mau,l1bm` | 30 | 15 | 2 | 0 | 10 | 3 | 0 |
| `alu_int,mau,l1bm,l2bm` | 1 | 0 | 0 | 0 | 1 | 0 | 0 |
| `alu_int,mau,l1bm,l2bm,mv` | 10 | 0 | 3 | 0 | 1 | 6 | 0 |
| `fp,mau,l1bm` | 3 | 2 | 0 | 1 | 0 | 0 | 0 |
| `l1bm` | 2 | 2 | 0 | 0 | 0 | 0 | 0 |
| `l1bm,l2bm,mv` | 62 | 35 | 5 | 5 | 6 | 11 | 0 |
| `mau,l1bm,l2bm,mv` | 1 | 0 | 0 | 0 | 1 | 0 | 0 |
| `mv` | 14 | 6 | 0 | 0 | 0 | 8 | 0 |

</details>

<details>
<summary><code>vpe1</code>: 群ごと</summary>

| 群 | 本 | 公式と一致 | 縮小 Rust と一致 | 不一致: ゼロ規則 + Rust の食い違い | E_RANGE（Rust と同じ） | E_RANGE（その他） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `alu_int,fp,mau,l1bm` | 21 | 1 | 20 | 0 | 0 | 0 |
| `alu_int,fp,mau,l1bm,l2bm,mv` | 25 | 3 | 8 | 13 | 0 | 1 |
| `alu_int,l1bm` | 35 | 30 | 5 | 0 | 0 | 0 |
| `alu_int,l1bm,l2bm` | 2 | 0 | 2 | 0 | 0 | 0 |
| `alu_int,l1bm,l2bm,mv` | 41 | 6 | 33 | 0 | 2 | 0 |
| `alu_int,mau,l1bm` | 30 | 15 | 12 | 0 | 3 | 0 |
| `alu_int,mau,l1bm,l2bm` | 1 | 0 | 1 | 0 | 0 | 0 |
| `alu_int,mau,l1bm,l2bm,mv` | 10 | 0 | 6 | 0 | 4 | 0 |
| `fp,mau,l1bm` | 3 | 2 | 1 | 0 | 0 | 0 |
| `l1bm` | 2 | 2 | 0 | 0 | 0 | 0 |
| `l1bm,l2bm,mv` | 62 | 35 | 16 | 0 | 11 | 0 |
| `mau,l1bm,l2bm,mv` | 1 | 0 | 1 | 0 | 0 | 0 |
| `mv` | 14 | 6 | 0 | 0 | 8 | 0 |

</details>

<details>
<summary><code>vpe16</code>: 群ごと</summary>

| 群 | 本 | 公式と一致 | 縮小 Rust と一致 | E_UNSUPPORTED | E_RANGE（Rust と同じ） | E_RANGE（その他） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `(d set / get)` | 119 | 119 | 0 | 0 | 0 | 0 |
| `alu_int` | 42 | 42 | 0 | 0 | 0 | 0 |
| `alu_int,fp` | 7 | 7 | 0 | 0 | 0 | 0 |
| `alu_int,fp,matrix` | 8 | 0 | 0 | 8 | 0 | 0 |
| `alu_int,fp,matrix,l1bm` | 19 | 3 | 0 | 16 | 0 | 0 |
| `alu_int,fp,matrix,l1bm,l2bm,mv` | 16 | 0 | 0 | 15 | 1 | 0 |
| `alu_int,fp,mau` | 11 | 11 | 0 | 0 | 0 | 0 |
| `alu_int,fp,mau,l1bm` | 21 | 21 | 0 | 0 | 0 | 0 |
| `alu_int,fp,mau,l1bm,l2bm,mv` | 25 | 3 | 21 | 0 | 0 | 1 |
| `alu_int,fp,mau,matrix` | 7 | 0 | 0 | 7 | 0 | 0 |
| `alu_int,fp,mau,matrix,l1bm` | 3 | 0 | 0 | 3 | 0 | 0 |
| `alu_int,fp,mau,matrix,l1bm,l2bm` | 3 | 0 | 0 | 3 | 0 | 0 |
| `alu_int,fp,mau,matrix,l1bm,l2bm,mv` | 103 | 0 | 1 | 101 | 1 | 0 |
| `alu_int,fp,mau,matrix,l2bm,mv` | 2 | 0 | 0 | 2 | 0 | 0 |
| `alu_int,l1bm` | 35 | 35 | 0 | 0 | 0 | 0 |
| `alu_int,l1bm,l2bm` | 2 | 1 | 1 | 0 | 0 | 0 |
| `alu_int,l1bm,l2bm,mv` | 41 | 10 | 29 | 0 | 2 | 0 |
| `alu_int,matrix` | 38 | 0 | 0 | 38 | 0 | 0 |
| `alu_int,matrix,l1bm` | 4 | 4 | 0 | 0 | 0 | 0 |
| `alu_int,mau` | 72 | 72 | 0 | 0 | 0 | 0 |
| `alu_int,mau,l1bm` | 30 | 27 | 0 | 0 | 3 | 0 |
| `alu_int,mau,l1bm,l2bm` | 1 | 0 | 1 | 0 | 0 | 0 |
| `alu_int,mau,l1bm,l2bm,mv` | 10 | 0 | 6 | 0 | 4 | 0 |
| `alu_int,mau,matrix` | 4 | 2 | 0 | 2 | 0 | 0 |
| `alu_int,mau,matrix,l1bm` | 6 | 2 | 0 | 4 | 0 | 0 |
| `fp` | 5 | 5 | 0 | 0 | 0 | 0 |
| `fp,matrix` | 63 | 0 | 0 | 63 | 0 | 0 |
| `fp,matrix,l1bm` | 7 | 0 | 0 | 7 | 0 | 0 |
| `fp,matrix,l1bm,l2bm,mv` | 10 | 0 | 0 | 10 | 0 | 0 |
| `fp,mau` | 4 | 4 | 0 | 0 | 0 | 0 |
| `fp,mau,l1bm` | 3 | 3 | 0 | 0 | 0 | 0 |
| `fp,mau,matrix` | 1 | 1 | 0 | 0 | 0 | 0 |
| `l1bm` | 2 | 2 | 0 | 0 | 0 | 0 |
| `l1bm,l2bm,mv` | 62 | 35 | 16 | 0 | 11 | 0 |
| `matrix,l1bm,l2bm,mv` | 1 | 0 | 0 | 1 | 0 | 0 |
| `mau` | 6 | 6 | 0 | 0 | 0 | 0 |
| `mau,l1bm,l2bm,mv` | 1 | 0 | 1 | 0 | 0 | 0 |
| `mau,matrix` | 3 | 3 | 0 | 0 | 0 | 0 |
| `mv` | 14 | 6 | 0 | 0 | 8 | 0 |

</details>

<details>
<summary><code>m3</code>: 群ごと</summary>

| 群 | 本 | 公式と一致 | 縮小 Rust と一致 | E_UNSUPPORTED | E_RANGE（Rust と同じ） | E_RANGE（その他） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `(d set / get)` | 119 | 119 | 0 | 0 | 0 | 0 |
| `alu_int` | 42 | 42 | 0 | 0 | 0 | 0 |
| `alu_int,fp` | 7 | 7 | 0 | 0 | 0 | 0 |
| `alu_int,fp,matrix` | 8 | 0 | 0 | 8 | 0 | 0 |
| `alu_int,fp,matrix,l1bm` | 19 | 3 | 0 | 16 | 0 | 0 |
| `alu_int,fp,matrix,l1bm,l2bm,mv` | 16 | 0 | 0 | 15 | 1 | 0 |
| `alu_int,fp,mau` | 11 | 11 | 0 | 0 | 0 | 0 |
| `alu_int,fp,mau,l1bm` | 21 | 21 | 0 | 0 | 0 | 0 |
| `alu_int,fp,mau,l1bm,l2bm,mv` | 25 | 3 | 21 | 0 | 0 | 1 |
| `alu_int,fp,mau,matrix` | 7 | 0 | 0 | 7 | 0 | 0 |
| `alu_int,fp,mau,matrix,l1bm` | 3 | 0 | 0 | 3 | 0 | 0 |
| `alu_int,fp,mau,matrix,l1bm,l2bm` | 3 | 0 | 0 | 3 | 0 | 0 |
| `alu_int,fp,mau,matrix,l1bm,l2bm,mv` | 103 | 0 | 1 | 101 | 1 | 0 |
| `alu_int,fp,mau,matrix,l2bm,mv` | 2 | 0 | 0 | 2 | 0 | 0 |
| `alu_int,l1bm` | 35 | 35 | 0 | 0 | 0 | 0 |
| `alu_int,l1bm,l2bm` | 2 | 1 | 1 | 0 | 0 | 0 |
| `alu_int,l1bm,l2bm,mv` | 41 | 10 | 29 | 0 | 2 | 0 |
| `alu_int,matrix` | 38 | 0 | 0 | 38 | 0 | 0 |
| `alu_int,matrix,l1bm` | 4 | 4 | 0 | 0 | 0 | 0 |
| `alu_int,mau` | 72 | 72 | 0 | 0 | 0 | 0 |
| `alu_int,mau,l1bm` | 30 | 27 | 0 | 0 | 3 | 0 |
| `alu_int,mau,l1bm,l2bm` | 1 | 0 | 1 | 0 | 0 | 0 |
| `alu_int,mau,l1bm,l2bm,mv` | 10 | 0 | 6 | 0 | 4 | 0 |
| `alu_int,mau,matrix` | 4 | 2 | 0 | 2 | 0 | 0 |
| `alu_int,mau,matrix,l1bm` | 6 | 2 | 0 | 4 | 0 | 0 |
| `fp` | 5 | 5 | 0 | 0 | 0 | 0 |
| `fp,matrix` | 63 | 0 | 0 | 63 | 0 | 0 |
| `fp,matrix,l1bm` | 7 | 0 | 0 | 7 | 0 | 0 |
| `fp,matrix,l1bm,l2bm,mv` | 10 | 0 | 0 | 10 | 0 | 0 |
| `fp,mau` | 4 | 4 | 0 | 0 | 0 | 0 |
| `fp,mau,l1bm` | 3 | 3 | 0 | 0 | 0 | 0 |
| `fp,mau,matrix` | 1 | 1 | 0 | 0 | 0 | 0 |
| `l1bm` | 2 | 2 | 0 | 0 | 0 | 0 |
| `l1bm,l2bm,mv` | 62 | 35 | 16 | 0 | 11 | 0 |
| `matrix,l1bm,l2bm,mv` | 1 | 0 | 0 | 1 | 0 | 0 |
| `mau` | 6 | 6 | 0 | 0 | 0 | 0 |
| `mau,l1bm,l2bm,mv` | 1 | 0 | 1 | 0 | 0 | 0 |
| `mau,matrix` | 3 | 3 | 0 | 0 | 0 | 0 |
| `mv` | 14 | 6 | 0 | 0 | 8 | 0 |

</details>

<details>
<summary><code>m4l2</code>: 群ごと</summary>

| 群 | 本 | 公式と一致 | 縮小 Rust と一致 | 不一致: ゼロ規則（縮小 Rust なし） | E_UNSUPPORTED | E_RANGE（Rust と同じ） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `(d set / get)` | 119 | 119 | 0 | 0 | 0 | 0 |
| `alu_int` | 42 | 42 | 0 | 0 | 0 | 0 |
| `alu_int,fp` | 7 | 7 | 0 | 0 | 0 | 0 |
| `alu_int,fp,matrix` | 8 | 0 | 0 | 0 | 8 | 0 |
| `alu_int,fp,matrix,l1bm` | 19 | 3 | 0 | 0 | 16 | 0 |
| `alu_int,fp,matrix,l1bm,l2bm,mv` | 16 | 0 | 0 | 0 | 15 | 1 |
| `alu_int,fp,mau` | 11 | 11 | 0 | 0 | 0 | 0 |
| `alu_int,fp,mau,l1bm` | 21 | 21 | 0 | 0 | 0 | 0 |
| `alu_int,fp,mau,l1bm,l2bm,mv` | 25 | 3 | 21 | 1 | 0 | 0 |
| `alu_int,fp,mau,matrix` | 7 | 0 | 0 | 0 | 7 | 0 |
| `alu_int,fp,mau,matrix,l1bm` | 3 | 0 | 0 | 0 | 3 | 0 |
| `alu_int,fp,mau,matrix,l1bm,l2bm` | 3 | 0 | 0 | 0 | 3 | 0 |
| `alu_int,fp,mau,matrix,l1bm,l2bm,mv` | 103 | 0 | 1 | 0 | 102 | 0 |
| `alu_int,fp,mau,matrix,l2bm,mv` | 2 | 0 | 0 | 0 | 2 | 0 |
| `alu_int,l1bm` | 35 | 35 | 0 | 0 | 0 | 0 |
| `alu_int,l1bm,l2bm` | 2 | 1 | 1 | 0 | 0 | 0 |
| `alu_int,l1bm,l2bm,mv` | 41 | 10 | 31 | 0 | 0 | 0 |
| `alu_int,matrix` | 38 | 0 | 0 | 0 | 38 | 0 |
| `alu_int,matrix,l1bm` | 4 | 4 | 0 | 0 | 0 | 0 |
| `alu_int,mau` | 72 | 72 | 0 | 0 | 0 | 0 |
| `alu_int,mau,l1bm` | 30 | 30 | 0 | 0 | 0 | 0 |
| `alu_int,mau,l1bm,l2bm` | 1 | 0 | 1 | 0 | 0 | 0 |
| `alu_int,mau,l1bm,l2bm,mv` | 10 | 0 | 6 | 0 | 4 | 0 |
| `alu_int,mau,matrix` | 4 | 2 | 0 | 0 | 2 | 0 |
| `alu_int,mau,matrix,l1bm` | 6 | 2 | 0 | 0 | 4 | 0 |
| `fp` | 5 | 5 | 0 | 0 | 0 | 0 |
| `fp,matrix` | 63 | 0 | 0 | 0 | 63 | 0 |
| `fp,matrix,l1bm` | 7 | 0 | 0 | 0 | 7 | 0 |
| `fp,matrix,l1bm,l2bm,mv` | 10 | 0 | 0 | 0 | 10 | 0 |
| `fp,mau` | 4 | 4 | 0 | 0 | 0 | 0 |
| `fp,mau,l1bm` | 3 | 3 | 0 | 0 | 0 | 0 |
| `fp,mau,matrix` | 1 | 1 | 0 | 0 | 0 | 0 |
| `l1bm` | 2 | 2 | 0 | 0 | 0 | 0 |
| `l1bm,l2bm,mv` | 62 | 40 | 22 | 0 | 0 | 0 |
| `matrix,l1bm,l2bm,mv` | 1 | 0 | 0 | 0 | 1 | 0 |
| `mau` | 6 | 6 | 0 | 0 | 0 | 0 |
| `mau,l1bm,l2bm,mv` | 1 | 0 | 1 | 0 | 0 | 0 |
| `mau,matrix` | 3 | 3 | 0 | 0 | 0 | 0 |
| `mv` | 14 | 13 | 1 | 0 | 0 | 0 |

</details>

## 6. まだ動かないもの

### 6.1 構成ごと（シミュレーション）

E_UNSUPPORTED は止まった欄（`j_flat.yaml` / `m.yaml` の名前）と命令、E_RANGE は縮小 Rust が示す容量（`conformance_evidence.tsv`）。数は本の数。

**`pes1`**

| 停止 | 欄・原因 | 本 | 例 |
| --- | --- | ---: | --- |
| E_UNSUPPORTED | `pe_aluc_aluop`: bfn | 1 | `research/experiments/resched/39.matmul-trb-pkg-lmdram-256-1024-16/t2.vsm` |

- `pes4`: 止まる本はない。

- `mat`: 止まる本はない。

**`m2`**

| 停止 | 欄・原因 | 本 | 例 |
| --- | --- | ---: | --- |
| E_RANGE | LM0 の 512 語（256 長語）を超える | 26 | `mncompile/benchmarks/results/17.transpose-mab/kernel.vsm`, `problems/challenge/17.transpose-mab/answer.vsm` … |
| E_RANGE | L2BM の 2,048 長語を超える | 21 | `docs/mnist-golf/submissions/23.dram-dl-256-1024.vsm`, `docs/mnist-golf/submissions/26.dram-dl-16-1024.vsm` … |
| E_RANGE | L1BM の 1,024 長語を超える | 4 | `problems/challenge/16.count-up/answer.vsm`, `problems/challenge/16.count-up/main.vsm` … |
| E_RANGE | MV c2p d /n4096 が L2BM / PDM / DRAM を超える（縮小 Rust がこの本を読めない。divergences.md の 9） | 1 | `problems/challenge/20.fizzbuzz/lpha100.vsm` |

**`m2rep`**

| 停止 | 欄・原因 | 本 | 例 |
| --- | --- | ---: | --- |
| E_RANGE | LM0 の 512 語（256 長語）を超える | 26 | `mncompile/benchmarks/results/17.transpose-mab/kernel.vsm`, `problems/challenge/17.transpose-mab/answer.vsm` … |
| E_RANGE | L2BM の 2,048 長語を超える | 21 | `docs/mnist-golf/submissions/23.dram-dl-256-1024.vsm`, `docs/mnist-golf/submissions/26.dram-dl-16-1024.vsm` … |
| E_RANGE | L1BM の 1,024 長語を超える | 4 | `problems/challenge/16.count-up/answer.vsm`, `problems/challenge/16.count-up/main.vsm` … |
| E_RANGE | MV c2p d /n4096 が L2BM / PDM / DRAM を超える（縮小 Rust がこの本を読めない。divergences.md の 9） | 1 | `problems/challenge/20.fizzbuzz/lpha100.vsm` |

**`vpe1`**

| 停止 | 欄・原因 | 本 | 例 |
| --- | --- | ---: | --- |
| E_RANGE | L2BM の 2,048 長語を超える | 21 | `docs/mnist-golf/submissions/23.dram-dl-256-1024.vsm`, `docs/mnist-golf/submissions/26.dram-dl-16-1024.vsm` … |
| E_RANGE | L1BM の 1,024 長語を超える | 7 | `problems/challenge/16.count-up/answer.vsm`, `problems/challenge/16.count-up/main.vsm` … |
| E_RANGE | MV c2p d /n4096 が L2BM / PDM / DRAM を超える（縮小 Rust がこの本を読めない。divergences.md の 9） | 1 | `problems/challenge/20.fizzbuzz/lpha100.vsm` |

**`vpe16`**

| 停止 | 欄・原因 | 本 | 例 |
| --- | --- | ---: | --- |
| E_UNSUPPORTED | `pe_mauc_mw`: ?mwrite | 280 | `docs/mnist-golf/submissions/10.sumrow.vsm`, `docs/mnist-golf/submissions/32.matmul-trb-mab-lm-4-8-8.vsm` … |
| E_RANGE | L2BM の 2,048 長語を超える | 22 | `docs/mnist-golf/submissions/23.dram-dl-256-1024.vsm`, `docs/mnist-golf/submissions/26.dram-dl-16-1024.vsm` … |
| E_RANGE | L1BM の 1,024 長語を超える | 8 | `problems/challenge/16.count-up/answer.vsm`, `problems/challenge/16.count-up/main.vsm` … |
| E_RANGE | MV c2p d /n4096 が L2BM / PDM / DRAM を超える（縮小 Rust がこの本を読めない。divergences.md の 9） | 1 | `problems/challenge/20.fizzbuzz/lpha100.vsm` |

**`m3`**

| 停止 | 欄・原因 | 本 | 例 |
| --- | --- | ---: | --- |
| E_UNSUPPORTED | `pe_mauc_mw`: ?mwrite | 280 | `docs/mnist-golf/submissions/10.sumrow.vsm`, `docs/mnist-golf/submissions/32.matmul-trb-mab-lm-4-8-8.vsm` … |
| E_RANGE | L2BM の 2,048 長語を超える | 22 | `docs/mnist-golf/submissions/23.dram-dl-256-1024.vsm`, `docs/mnist-golf/submissions/26.dram-dl-16-1024.vsm` … |
| E_RANGE | L1BM の 1,024 長語を超える | 8 | `problems/challenge/16.count-up/answer.vsm`, `problems/challenge/16.count-up/main.vsm` … |
| E_RANGE | MV c2p d /n4096 が L2BM / PDM / DRAM を超える（縮小 Rust がこの本を読めない。divergences.md の 9） | 1 | `problems/challenge/20.fizzbuzz/lpha100.vsm` |

**`m4l2`**

| 停止 | 欄・原因 | 本 | 例 |
| --- | --- | ---: | --- |
| E_UNSUPPORTED | `pe_mauc_mw`: ?mwrite | 281 | `docs/mnist-golf/submissions/10.sumrow.vsm`, `docs/mnist-golf/submissions/32.matmul-trb-mab-lm-4-8-8.vsm` … |
| E_UNSUPPORTED | `l2bm_darsend` | 4 | `problems/challenge/16.count-up/answer.vsm`, `problems/challenge/16.count-up/main.vsm` … |
| E_RANGE | L1BM の 2,048 長語を超える | 1 | `research/experiments/resched/48.matmul/p1.vsm` |

**M3 で残るもの**: `m3`（64 PE、行列を除く全ユニット）では 500 / 811 本が正解と一致する。E_UNSUPPORTED は 280 本（`pe_mauc_mw` 280。M3 には行列レジスタがない）、E_RANGE は 31 本（L2BM の 2,048 長語を超える 22、L1BM の 1,024 長語を超える 8、MV c2p d /n4096 が L2BM / PDM / DRAM を超える 1）。実機の M3 では M2 の 247 本と、`m3` の全 811 本を回した（4 章）。

- コーパスが通らない形で、設計で止める（E_UNSUPPORTED）ものは [divergences.md](../divergences.md) の「Where this FPGA implementation differs」にある（d の行列 MAU、`rsv_162` / `rsv_164` が 0 でない語、完了が 2 つあるタグの wait、公式が異常終了する MV の形など）。

### 6.2 実機

**`1PE-F0`**

| 停止 | 欄・原因 | 本 | 例 |
| --- | --- | ---: | --- |
| E_UNSUPPORTED | `pe_aluc_aluop`: relu | 11 | `docs/mnist-golf/submissions/3.relu.vsm`, `mncompile/benchmarks/results/3.relu/kernel.vsm` … |
| E_UNSUPPORTED | `pe_aluc_aluop`: floor | 2 | `mncompile/benchmarks/results/13.mod3/kernel.vsm`, `problems/14.exp/main.vsm` |
| E_UNSUPPORTED | `pe_aluc_aluop`: lrelud | 2 | `docs/mnist-golf/submissions/13.exp-low-prec.vsm`, `research/experiments/resched/13.exp-low-prec/exp9.vsm` |
| E_UNSUPPORTED | `pe_aluc_aluop`: bfn | 1 | `research/experiments/resched/39.matmul-trb-pkg-lmdram-256-1024-16/t2.vsm` |
| E_UNSUPPORTED | `pe_aluc_aluop`: fmax | 1 | `mncompile/benchmarks/results/14.exp/kernel.vsm` |
| E_UNSUPPORTED | `pe_aluc_aluop`: rsqrt | 1 | `problems/12.divrow-vec/main.vsm` |

**`1PE-F3`**

| 停止 | 欄・原因 | 本 | 例 |
| --- | --- | ---: | --- |
| E_UNSUPPORTED | `pe_aluc_aluop`: floor | 2 | `mncompile/benchmarks/results/13.mod3/kernel.vsm`, `problems/14.exp/main.vsm` |
| E_UNSUPPORTED | `pe_aluc_aluop`: bfn | 1 | `research/experiments/resched/39.matmul-trb-pkg-lmdram-256-1024-16/t2.vsm` |
| E_UNSUPPORTED | `pe_aluc_aluop`: fmax | 1 | `mncompile/benchmarks/results/14.exp/kernel.vsm` |

**`MAB-A`**

| 停止 | 欄・原因 | 本 | 例 |
| --- | --- | ---: | --- |
| E_UNSUPPORTED | `pe_aluc_aluop`: relu | 11 | `docs/mnist-golf/submissions/3.relu.vsm`, `mncompile/benchmarks/results/3.relu/kernel.vsm` … |
| E_UNSUPPORTED | `pe_aluc_aluop`: floor | 2 | `mncompile/benchmarks/results/13.mod3/kernel.vsm`, `problems/14.exp/main.vsm` |
| E_UNSUPPORTED | `pe_aluc_aluop`: lrelud | 2 | `docs/mnist-golf/submissions/13.exp-low-prec.vsm`, `research/experiments/resched/13.exp-low-prec/exp9.vsm` |
| E_UNSUPPORTED | `pe_aluc_aluop`: bfn | 1 | `research/experiments/resched/39.matmul-trb-pkg-lmdram-256-1024-16/t2.vsm` |
| E_UNSUPPORTED | `pe_aluc_aluop`: fmax | 1 | `mncompile/benchmarks/results/14.exp/kernel.vsm` |
| E_UNSUPPORTED | `pe_aluc_aluop`: rsqrt | 1 | `problems/12.divrow-vec/main.vsm` |

**`MAB-A (WP37)`**

| 停止 | 欄・原因 | 本 | 例 |
| --- | --- | ---: | --- |
| E_UNSUPPORTED | `pe_aluc_aluop`: relu | 11 | `docs/mnist-golf/submissions/3.relu.vsm`, `mncompile/benchmarks/results/3.relu/kernel.vsm` … |
| E_UNSUPPORTED | `pe_aluc_aluop`: floor | 2 | `mncompile/benchmarks/results/13.mod3/kernel.vsm`, `problems/14.exp/main.vsm` |
| E_UNSUPPORTED | `pe_aluc_aluop`: lrelud | 2 | `docs/mnist-golf/submissions/13.exp-low-prec.vsm`, `research/experiments/resched/13.exp-low-prec/exp9.vsm` |
| E_UNSUPPORTED | `pe_aluc_aluop`: bfn | 1 | `research/experiments/resched/39.matmul-trb-pkg-lmdram-256-1024-16/t2.vsm` |
| E_UNSUPPORTED | `pe_aluc_aluop`: fmax | 1 | `mncompile/benchmarks/results/14.exp/kernel.vsm` |
| E_UNSUPPORTED | `pe_aluc_aluop`: rsqrt | 1 | `problems/12.divrow-vec/main.vsm` |

**`MAB-B`**

| 停止 | 欄・原因 | 本 | 例 |
| --- | --- | ---: | --- |
| E_UNSUPPORTED | `pe_mauc_enfma`: ベクトル MAU（ビットストリームに MAU なし） | 92 | `docs/mnist-golf/submissions/1.a-b.vsm`, `docs/mnist-golf/submissions/13.exp-low-prec.vsm` … |
| E_UNSUPPORTED | `pe_aluc_aluop`: fmax | 1 | `mncompile/benchmarks/results/14.exp/kernel.vsm` |

**`M1`**

| 停止 | 欄・原因 | 本 | 例 |
| --- | --- | ---: | --- |
| E_UNSUPPORTED | `pe_mauc_enfma`: ベクトル MAU（ビットストリームに MAU なし） | 85 | `docs/mnist-golf/submissions/1.a-b.vsm`, `docs/mnist-golf/submissions/2.fmul7.vsm` … |
| E_UNSUPPORTED | `pe_aluc_aluop`: relu | 10 | `docs/mnist-golf/submissions/3.relu.vsm`, `mncompile/benchmarks/results/3.relu/kernel.vsm` … |
| E_UNSUPPORTED | `pe_aluc_aluop`: lrelud | 2 | `docs/mnist-golf/submissions/13.exp-low-prec.vsm`, `research/experiments/resched/13.exp-low-prec/exp9.vsm` |
| E_UNSUPPORTED | `pe_aluc_aluop`: fmax | 1 | `mncompile/benchmarks/results/14.exp/kernel.vsm` |
| E_UNSUPPORTED | `pe_aluc_aluop`: rsqrt | 1 | `problems/12.divrow-vec/main.vsm` |

**`M1 (matrix set)`**

| 停止 | 欄・原因 | 本 | 例 |
| --- | --- | ---: | --- |
| E_UNSUPPORTED | `pe_mauc_enfma`: ベクトル MAU（ビットストリームに MAU なし） | 13 | `docs/mnist-golf/submissions/9.sumrow-mini.vsm`, `mncompile/benchmarks/results/9.sumrow-mini/kernel.vsm` … |

**`M2a`**

| 停止 | 欄・原因 | 本 | 例 |
| --- | --- | ---: | --- |
| E_UNSUPPORTED | `pe_mauc_enfma`: ベクトル MAU（ビットストリームに MAU なし） | 73 | `docs/mnist-golf/submissions/14.exp.vsm`, `docs/mnist-golf/submissions/15.onehot-mini.vsm` … |
| E_UNSUPPORTED | `pe_aluc_aluop`: rsqrt | 5 | `docs/mnist-golf/submissions/12.divrow-vec.vsm`, `mncompile/benchmarks/results/12.divrow-vec/kernel.vsm` … |
| E_UNSUPPORTED | `pe_aluc_aluop`: ilrelud | 3 | `problems/challenge/25.hsv2rgb/answer.vsm`, `problems/challenge/25.hsv2rgb/main.vsm` … |
| E_UNSUPPORTED | `pe_aluc_aluop`: lrelud | 1 | `research/experiments/resched/13.exp-low-prec/answer.vsm` |
| E_RANGE | L2BM の 2,048 長語を超える | 21 | `docs/mnist-golf/submissions/23.dram-dl-256-1024.vsm`, `docs/mnist-golf/submissions/26.dram-dl-16-1024.vsm` … |
| E_RANGE | LM0 の 512 語（256 長語）を超える | 6 | `mncompile/benchmarks/results/17.transpose-mab/kernel.vsm`, `problems/challenge/17.transpose-mab/answer.vsm` … |
| E_RANGE | L1BM の 1,024 長語を超える | 4 | `problems/challenge/16.count-up/answer.vsm`, `problems/challenge/16.count-up/main.vsm` … |

- `M2a (LED design)`: 止まる本はない。

**`M2aR`**

| 停止 | 欄・原因 | 本 | 例 |
| --- | --- | ---: | --- |
| E_UNSUPPORTED | `pe_mauc_enfma`: ベクトル MAU（ビットストリームに MAU なし） | 73 | `docs/mnist-golf/submissions/14.exp.vsm`, `docs/mnist-golf/submissions/15.onehot-mini.vsm` … |
| E_UNSUPPORTED | `pe_aluc_aluop`: rsqrt | 5 | `docs/mnist-golf/submissions/12.divrow-vec.vsm`, `mncompile/benchmarks/results/12.divrow-vec/kernel.vsm` … |
| E_UNSUPPORTED | `pe_aluc_aluop`: ilrelud | 3 | `problems/challenge/25.hsv2rgb/answer.vsm`, `problems/challenge/25.hsv2rgb/main.vsm` … |
| E_UNSUPPORTED | `pe_aluc_aluop`: lrelud | 1 | `research/experiments/resched/13.exp-low-prec/answer.vsm` |
| E_RANGE | L2BM の 2,048 長語を超える | 21 | `docs/mnist-golf/submissions/23.dram-dl-256-1024.vsm`, `docs/mnist-golf/submissions/26.dram-dl-16-1024.vsm` … |
| E_RANGE | LM0 の 512 語（256 長語）を超える | 6 | `mncompile/benchmarks/results/17.transpose-mab/kernel.vsm`, `problems/challenge/17.transpose-mab/answer.vsm` … |
| E_RANGE | L1BM の 1,024 長語を超える | 4 | `problems/challenge/16.count-up/answer.vsm`, `problems/challenge/16.count-up/main.vsm` … |

- `V64`: 止まる本はない。

- `V64L1`: 止まる本はない。

**`mnrun set`**

| 停止 | 欄・原因 | 本 | 例 |
| --- | --- | ---: | --- |
| E_UNSUPPORTED | `l1bm_bmode`: L1BM の語（メンバーに L1BM なし） — 計画: word N needs L1+MAU+MAUF but hidden state (aluf, mauf) is live across every switch point before it | 4 | `docs/mnist-golf/submissions/12.divrow-vec.vsm`, `problems/12.divrow-vec/answer.vsm` … |
| E_UNSUPPORTED | `l1bm_bmode`: L1BM の語（メンバーに L1BM なし） — 計画: word N needs L1+L1R+MAUF: no member has L1+L1R | 3 | `problems/challenge/11.square-sum/answer.vsm`, `problems/challenge/11.square-sum/main.vsm` … |
| E_UNSUPPORTED | `pe_aluc_aluop`: floor — 計画: word N needs FP1+L1+MAU+MAUF: no member has FP1+L1 | 3 | `problems/challenge/25.hsv2rgb/answer.vsm`, `problems/challenge/25.hsv2rgb/main.vsm` … |
| E_UNSUPPORTED | `pe_mauc_enfma`: ベクトル MAU（ビットストリームに MAU なし） — 計画: word N needs L1+MAU but hidden state (aluf, lbf, lbi0, lbi1, lbim) is live across every switch point before it | 3 | `problems/13.exp-low-prec/answer.vsm`, `research/experiments/resched/13.exp-low-prec/c8.vsm` … |
| E_UNSUPPORTED | `pe_mauc_enfma`: ベクトル MAU（ビットストリームに MAU なし） — 計画: word N needs L2+MAU: no member has MAU | 3 | `docs/mnist-golf/submissions/30.dram-dl-256.vsm`, `problems/30.dram-dl-256/answer.vsm` … |
| E_UNSUPPORTED | `l1bm_bmode`: L1BM の語（メンバーに L1BM なし） — 計画: word N needs FP3+L1+MAU: no member has L1 | 2 | `problems/challenge/7.mul2/answer.vsm`, `problems/challenge/7.mul2/main.vsm` |
| E_UNSUPPORTED | `pe_aluc_aluop`: relu — 計画: word N needs FP3+MAUF but hidden state (lbf, mauf) is live across every switch point before it | 2 | `problems/challenge/6.fadd-mul/answer.vsm`, `problems/challenge/6.fadd-mul/main.vsm` |
| E_UNSUPPORTED | `l1bm_bmode`: L1BM の語（メンバーに L1BM なし） — 計画: word N needs L1+L1R but hidden state (aluf, mauf) is live across every switch point before it | 1 | `docs/mnist-golf/submissions/14.exp.vsm` |
| E_UNSUPPORTED | `pe_aluc_aluop`: floor — 計画: word N needs FP1+L1+MAUF: no member has FP1+L1 | 1 | `mncompile/benchmarks/results/25.hsv2rgb/kernel.vsm` |
| E_UNSUPPORTED | `pe_aluc_aluop`: floor — 計画: word N needs FP1+MAU+MAUF: no member has FP1 | 1 | `mncompile/benchmarks/results/20.fizzbuzz/kernel.vsm` |
| E_UNSUPPORTED | `pe_aluc_aluop`: fmin — 計画: word N needs FP2+MAU+MAUF: no member has FP2 | 1 | `research/experiments/fable52/v8_58.vsm` |
| E_UNSUPPORTED | `pe_aluc_aluop`: ftoi — 計画: word N needs FP1+MAU+MAUF: no member has FP1 | 1 | `problems/challenge/20.fizzbuzz/lpha100.vsm` |
| E_UNSUPPORTED | `pe_aluc_aluop`: ilrelud — 計画: word N needs FP3+L1+L1R+MAU+MAUF: no member has FP3+L1+L1R | 1 | `research/experiments/resched/small-alu/7.mul2/d9.vsm` |
| E_UNSUPPORTED | `pe_aluc_aluop`: lrelud — 計画: word N needs FP3+L1+MAU: no member has FP3+MAU | 1 | `research/experiments/resched/13.exp-low-prec/answer.vsm` |
| E_RANGE | LM0 の 512 語（256 長語）を超える | 25 | `mncompile/benchmarks/results/17.transpose-mab/kernel.vsm`, `problems/challenge/17.transpose-mab/answer.vsm` … |
| E_RANGE | L2BM の 2,048 長語を超える | 21 | `docs/mnist-golf/submissions/23.dram-dl-256-1024.vsm`, `docs/mnist-golf/submissions/26.dram-dl-16-1024.vsm` … |
| E_RANGE | L1BM の 1,024 長語を超える | 4 | `problems/challenge/16.count-up/answer.vsm`, `problems/challenge/16.count-up/main.vsm` … |

- `mnrun set (d get check)`: 止まる本はない。

**`M3`**

| 停止 | 欄・原因 | 本 | 例 |
| --- | --- | ---: | --- |
| E_RANGE | L2BM の 2,048 長語を超える | 21 | `docs/mnist-golf/submissions/23.dram-dl-256-1024.vsm`, `docs/mnist-golf/submissions/26.dram-dl-16-1024.vsm` … |
| E_RANGE | L1BM の 1,024 長語を超える | 7 | `problems/challenge/16.count-up/answer.vsm`, `problems/challenge/16.count-up/main.vsm` … |
| E_RANGE | MV c2p d /n4096 が L2BM / PDM / DRAM を超える（縮小 Rust がこの本を読めない。divergences.md の 9） | 1 | `problems/challenge/20.fizzbuzz/lpha100.vsm` |

**`M3 (64-PE set)`**

| 停止 | 欄・原因 | 本 | 例 |
| --- | --- | ---: | --- |
| E_UNSUPPORTED | `pe_mauc_mw`: ?mwrite | 280 | `docs/mnist-golf/submissions/10.sumrow.vsm`, `docs/mnist-golf/submissions/32.matmul-trb-mab-lm-4-8-8.vsm` … |
| E_RANGE | L2BM の 2,048 長語を超える | 22 | `docs/mnist-golf/submissions/23.dram-dl-256-1024.vsm`, `docs/mnist-golf/submissions/26.dram-dl-16-1024.vsm` … |
| E_RANGE | L1BM の 1,024 長語を超える | 8 | `problems/challenge/16.count-up/answer.vsm`, `problems/challenge/16.count-up/main.vsm` … |
| E_RANGE | MV c2p d /n4096 が L2BM / PDM / DRAM を超える（縮小 Rust がこの本を読めない。divergences.md の 9） | 1 | `problems/challenge/20.fizzbuzz/lpha100.vsm` |

- `M3 (FizzBuzz)`: 止まる本はない。

### 6.3 どこでも動かないもの（シミュレーションの全構成を通して）

公式エミュレータが実行できたコーパスの 811 本のうち、169 本はどの構成でも正解と一致しない。理由はいちばん機能の多い `m3`（64 PE、行列を除く全ユニット）での止まり方で分けた。

| m3 での止まり方 | 本 | 例 |
| --- | ---: | --- |
| E_UNSUPPORTED `pe_mauc_mw`: ?mwrite | 162 | `docs/mnist-golf/submissions/10.sumrow.vsm`, `docs/mnist-golf/submissions/37.matmul-trb-mab-lm-32-8-16.vsm`, `docs/mnist-golf/submissions/38.matmul-trb-pkg-lm-256-128-16.vsm` … |
| E_RANGE: L1BM の 1,024 長語を超える | 5 | `problems/challenge/16.count-up/answer.vsm`, `problems/challenge/16.count-up/main.vsm`, `research/experiments/resched/16.count-up/base.vsm` … |
| E_RANGE: L2BM の 2,048 長語を超える | 1 | `viz/core/benchmarks/mnist_train_step.vsm` |
| E_RANGE: MV c2p d /n4096 が L2BM / PDM / DRAM を超える | 1 | `problems/challenge/20.fizzbuzz/lpha100.vsm` |

- `?mwrite` で止まる 162 本はどれも行列と L1BM / L2BM / MV の両方を使う。行列と M2 のユニットを両方持つ構成は 9 構成にない（M3 にも行列はない。`run.py --m2 --matrix --define TB_MAT=1` は RTL にあるが `all.py` の構成ではなく、表もない）。
- E_RANGE の本は、縮小した容量（L1BM 1,024 / L2BM 2,048 長語など。`m4l2` は L1BM 2,048、L2BM はチップと同じ 32,768 長語）を超える。

<details>
<summary>全部の本</summary>

- E_UNSUPPORTED `pe_mauc_mw`: ?mwrite: `docs/mnist-golf/submissions/10.sumrow.vsm`, `docs/mnist-golf/submissions/37.matmul-trb-mab-lm-32-8-16.vsm`, `docs/mnist-golf/submissions/38.matmul-trb-pkg-lm-256-128-16.vsm`, `docs/mnist-golf/submissions/39.matmul-trb-pkg-lmdram-256-1024-16.vsm`, `docs/mnist-golf/submissions/41.matmul-notr-mab-lm-4-16-16.vsm`, `docs/mnist-golf/submissions/44.matmul-tra-mab-lm-16-8-16.vsm`, `docs/mnist-golf/submissions/45.matmul-tra-mab-lm-16-4-16.vsm`, `docs/mnist-golf/submissions/46.matmul-tra-pkg-lmdram-16-256-16.vsm`, `docs/mnist-golf/submissions/47.matmul-tra-mab-lm-16-32-8.vsm`, `docs/mnist-golf/submissions/48.matmul-tra-pkg-lmdram-16-256-1024.vsm`, `mncompile/benchmarks/results/38.matmul-trb-pkg-lm-256-128-16/kernel.vsm`, `mncompile/benchmarks/results/39.matmul-trb-pkg-lmdram-256-1024-16/kernel.vsm`, `mncompile/benchmarks/results/46.matmul-tra-pkg-lmdram-16-256-16/kernel.vsm`, `mncompile/benchmarks/results/48.matmul-tra-pkg-lmdram-16-256-1024/kernel.vsm`, `problems/10.sumrow/answer.vsm`, `problems/31.dram-ul-256/main.vsm`, `problems/38.matmul-trb-pkg-lm-256-128-16/answer.vsm`, `problems/38.matmul-trb-pkg-lm-256-128-16/main.vsm`, `problems/38.matmul-trb-pkg-lm-256-128-16/solution.vsm`, `problems/39.matmul-trb-pkg-lmdram-256-1024-16/answer.vsm`, `problems/39.matmul-trb-pkg-lmdram-256-1024-16/main.vsm`, `problems/39.matmul-trb-pkg-lmdram-256-1024-16/solution.vsm`, `problems/41.matmul-notr-mab-lm-4-16-16/answer.vsm`, `problems/46.matmul-tra-pkg-lmdram-16-256-16/answer.vsm`, `problems/46.matmul-tra-pkg-lmdram-16-256-16/main.vsm`, `problems/46.matmul-tra-pkg-lmdram-16-256-16/solution.vsm`, `problems/47.matmul-tra-mab-lm-16-32-8/answer.vsm`, `problems/48.matmul-tra-pkg-lmdram-16-256-1024/answer.vsm`, `problems/48.matmul-tra-pkg-lmdram-16-256-1024/main.vsm`, `problems/challenge/15.contains/answer.vsm`, `problems/challenge/15.contains/main.vsm`, `problems/challenge/18.inversion-small/answer.vsm`, `problems/challenge/18.inversion-small/main.vsm`, `problems/challenge/20.fizzbuzz/main.vsm`, `research/experiments/constants/base.vsm`, `research/experiments/constants/cand_c1_Tmoved.vsm`, `research/experiments/constants/cand_c3_maskL56.vsm`, `research/experiments/constants/cand_c4_32atL2.vsm`, `research/experiments/constants/cand_d18_s28_13.vsm`, `research/experiments/constants/cand_d18_s29_8.vsm`, `research/experiments/constants/cand_m1_masklit.vsm`, `research/experiments/constants/cand_m2_l16mask.vsm`, `research/experiments/constants/del_11.vsm`, `research/experiments/constants/del_12.vsm`, `research/experiments/constants/del_13.vsm`, `research/experiments/constants/del_14.vsm`, `research/experiments/constants/del_16.vsm`, `research/experiments/constants/del_17.vsm`, `research/experiments/constants/del_18.vsm`, `research/experiments/constants/del_19.vsm`, `research/experiments/constants/del_20.vsm`, `research/experiments/constants/del_25.vsm`, `research/experiments/constants/del_26.vsm`, `research/experiments/constants/del_28.vsm`, `research/experiments/constants/del_29.vsm`, `research/experiments/constants/del_3.vsm`, `research/experiments/constants/del_30.vsm`, `research/experiments/constants/del_31.vsm`, `research/experiments/constants/del_37.vsm`, `research/experiments/constants/del_38.vsm`, `research/experiments/constants/del_39.vsm`, `research/experiments/constants/del_42.vsm`, `research/experiments/constants/del_44.vsm`, `research/experiments/constants/del_45.vsm`, `research/experiments/constants/del_46.vsm`, `research/experiments/constants/del_47.vsm`, `research/experiments/constants/del_48.vsm`, `research/experiments/constants/del_53.vsm`, `research/experiments/constants/del_55.vsm`, `research/experiments/constants/del_58.vsm`, `research/experiments/constants/del_59.vsm`, `research/experiments/constants/del_61.vsm`, `research/experiments/constants/del_62.vsm`, `research/experiments/constants/del_64.vsm`, `research/experiments/constants/del_65.vsm`, `research/experiments/constants/del_66.vsm`, `research/experiments/constants/del_68.vsm`, `research/experiments/constants/del_69.vsm`, `research/experiments/constants/del_70.vsm`, `research/experiments/constants/del_72.vsm`, `research/experiments/constants/del_73.vsm`, `research/experiments/constants/del_75.vsm`, `research/experiments/constants/del_76.vsm`, `research/experiments/constants/del_81.vsm`, `research/experiments/constants/del_82.vsm`, `research/experiments/constants/del_83.vsm`, `research/experiments/constants/del_84.vsm`, `research/experiments/constants/del_86.vsm`, `research/experiments/constants/del_89.vsm`, `research/experiments/constants/del_9.vsm`, `research/experiments/constants/del_90.vsm`, `research/experiments/constants/del_92.vsm`, `research/experiments/constants/del_93.vsm`, `research/experiments/constants/host18_86.vsm`, `research/experiments/constants/host18_89.vsm`, `research/experiments/constants/host18_90.vsm`, `research/experiments/digit-closedform/cand_r18.vsm`, `research/experiments/digit-closedform/cand_table_keep51.vsm`, `research/experiments/digit-closedform/cand_zero.vsm`, `research/experiments/fable52/v1_181.vsm`, `research/experiments/fable52/v2_101.vsm`, `research/experiments/fable52/v2_118.vsm`, `research/experiments/fable52/v2_79.vsm`, `research/experiments/fable52/v2_79_commented.vsm`, `research/experiments/fable52/v2_82.vsm`, `research/experiments/fable52/v2_84.vsm`, `research/experiments/fable52/v2_87.vsm`, `research/experiments/fable52/v2_92.vsm`, `research/experiments/lowerbound/cand_aluf.vsm`, `research/experiments/lowerbound/cand_one_l2bmd.vsm`, `research/experiments/packer/baseline-93.vsm`, `research/experiments/packer/cand/c_direct_l2bm_dram.vsm`, `research/experiments/packer/cand/c_direct_l2bm_dram_par.vsm`, `research/experiments/packer/cand/c_l2bm512_to_d0.vsm`, `research/experiments/packer/cand/c_mvd_only_then_dist.vsm`, `research/experiments/packer/cand/c_skip_gather1.vsm`, `research/experiments/packer/cand/c_skip_gather2.vsm`, `research/experiments/packer/cand/c_skip_l1bmd.vsm`, `research/experiments/packer/probes/p03_dump_stages.vsm`, `research/experiments/packer/probes/p06_canvas.vsm`, `research/experiments/packer/probes/p10_l1bm_dup.vsm`, `research/experiments/parent/dead_chain_84.vsm`, `research/experiments/resched/10.sumrow/base.vsm`, `research/experiments/resched/10.sumrow/best.vsm`, `research/experiments/resched/10.sumrow/r15.vsm`, `research/experiments/resched/15.contains/c5_nohbfn.vsm`, `research/experiments/resched/39.matmul-trb-pkg-lmdram-256-1024-16/best.vsm`, `research/experiments/resched/39.matmul-trb-pkg-lmdram-256-1024-16/h1.vsm`, `research/experiments/resched/39.matmul-trb-pkg-lmdram-256-1024-16/v3.vsm`, `research/experiments/resched/48.matmul/base.vsm`, `research/experiments/resched/48.matmul/best.vsm`, `research/experiments/resched/48.matmul/c5.vsm`, `research/experiments/resched/48.matmul/c6.vsm`, `research/experiments/resched/48.matmul/sh1.vsm`, `research/experiments/resched/48.matmul/t2.vsm`, `research/experiments/resched/challenge-mid/18.inversion-small/base.vsm`, `research/experiments/resched/matmul-sweep/37/c1.vsm`, `research/experiments/resched/matmul-sweep/37/c2.vsm`, `research/experiments/resched/matmul-sweep/37/c3.vsm`, `research/experiments/resched/matmul-sweep/38/best.vsm`, `research/experiments/resched/matmul-sweep/38/h15.vsm`, `research/experiments/resched/matmul-sweep/46/best.vsm`, `research/experiments/resched/matmul-sweep/46/r21.vsm`, `research/experiments/resched/matmul-sweep/47/best.vsm`, `research/experiments/resched/matmul-sweep/47/d3.vsm`, `research/experiments/superopt/best/93w_9b36e271ad.vsm`, `research/experiments/twoblock/base93.vsm`, `research/experiments/twoblock/const/del_18b_fold32_at_L2.vsm`, `research/experiments/twoblock/const/t1_L17_host_immT.vsm`, `research/experiments/twoblock/const/t1b_L21_host_immT.vsm`, `research/experiments/twoblock/const/t2_imax_25_28_del18.vsm`, `research/experiments/twoblock/const/t3_imin_del18.vsm`, `research/experiments/twoblock/const/t4_w25eq8_del18.vsm`, `research/experiments/twoblock/const/v1_32both_del18.vsm`, `research/experiments/twoblock/const/v2_56at25_del18.vsm`, `research/experiments/twoblock/const/v3_32at16_del18.vsm`, `research/experiments/twoblock/const/v4_32at16_keep.vsm`, `research/experiments/twoblock/const/v5_32at25only_del18.vsm`, `research/preliminary/fizzbuzz-delivery/vsm/aluf_92.vsm`, `research/preliminary/fizzbuzz-delivery/vsm/one_l2bmd.vsm`, `solutions/00_baseline_93.vsm`, `solutions/01_nearmiss_92.vsm`
- E_RANGE: L1BM の 1,024 長語を超える: `problems/challenge/16.count-up/answer.vsm`, `problems/challenge/16.count-up/main.vsm`, `research/experiments/resched/16.count-up/base.vsm`, `research/experiments/resched/16.count-up/dbg.vsm`, `research/experiments/resched/48.matmul/p1.vsm`
- E_RANGE: L2BM の 2,048 長語を超える: `viz/core/benchmarks/mnist_train_step.vsm`
- E_RANGE: MV c2p d /n4096 が L2BM / PDM / DRAM を超える: `problems/challenge/20.fizzbuzz/lpha100.vsm`

</details>

### 6.4 公式ツールが実行できないコーパスの本

| `corpus.tsv` の official | 本 |
| --- | ---: |
| `ok` | 811 |
| `asm_fail 134` | 91 |
| `emu_fail 134` | 29 |
| `asm_fail 1` | 28 |

`ok` 以外の本は正解がないので、どの構成でも回さない（assemble3 か公式エミュレータが失敗する）。

## 7. 不一致

未知の不一致: **0 本**。既知の理由で説明できない不一致はない。

<details>
<summary><code>m2rep</code>: 70 本</summary>

- 同じ本のゼロ規則の実行は縮小 Rust と一致する（pass c）。公式の結果は存在しない MAB / L1B に依存し、それらは実装したものの複製ではない（SPMD でない）: 70

| 本 | 分類 | 証拠（長語の数） |
| --- | --- | --- |
| `docs/mnist-golf/submissions/12.divrow-vec.vsm` | 不一致: 複製規則 | 公式と 480、縮小 Rust と 480、公式と縮小 Rust が 480 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `docs/mnist-golf/submissions/14.exp.vsm` | 不一致: 複製規則 | 公式と 16、縮小 Rust と 76、公式と縮小 Rust が 76 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `docs/mnist-golf/submissions/16.onehot.vsm` | 不一致: 複製規則 | 公式と 101、縮小 Rust と 60、公式と縮小 Rust が 60 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 48 |
| `docs/mnist-golf/submissions/18.dram-ul-256-16.vsm` | 不一致: 複製規則 | 公式と 704、縮小 Rust と 448、公式と縮小 Rust が 704 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `docs/mnist-golf/submissions/20.dram-ul-256-16p.vsm` | 不一致: 複製規則 | 公式と 896、縮小 Rust と 896、公式と縮小 Rust が 896 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `docs/mnist-golf/submissions/27.dram-ul-16-1024.vsm` | 不一致: 複製規則 | 公式と 3296、縮小 Rust と 2272、公式と縮小 Rust が 3296 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `docs/mnist-golf/submissions/31.dram-ul-256.vsm` | 不一致: 複製規則 | 公式と 360、縮小 Rust と 360、公式と縮小 Rust が 168 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 192 |
| `docs/mnist-golf/submissions/6.subrow-vec.vsm` | 不一致: 複製規則 | 公式と 448、縮小 Rust と 448、公式と縮小 Rust が 448 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `docs/mnist-golf/submissions/8.sumcol.vsm` | 不一致: 複製規則 | 公式と 208、縮小 Rust と 208、公式と縮小 Rust が 48 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 160 |
| `mncompile/benchmarks/results/11.square-sum/kernel.vsm` | 不一致: 複製規則 | 公式と 12、縮小 Rust と 12、公式と縮小 Rust が 12 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `mncompile/benchmarks/results/12.divrow-vec/kernel.vsm` | 不一致: 複製規則 | 公式と 960、縮小 Rust と 960、公式と縮小 Rust が 960 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `mncompile/benchmarks/results/16.count-up/kernel.vsm` | 不一致: 複製規則 | 公式と 18640、縮小 Rust と 4304、公式と縮小 Rust が 18640 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `mncompile/benchmarks/results/16.onehot/kernel.vsm` | 不一致: 複製規則 | 公式と 198、縮小 Rust と 90、公式と縮小 Rust が 122 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 80 |
| `mncompile/benchmarks/results/18.dram-ul-256-16/kernel.vsm` | 不一致: 複製規則 | 公式と 704、縮小 Rust と 448、公式と縮小 Rust が 704 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `mncompile/benchmarks/results/18.inversion-small/kernel.vsm` | 不一致: 複製規則 | 公式と 8、縮小 Rust と 8、公式と縮小 Rust が 8 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `mncompile/benchmarks/results/19.inversion/kernel.vsm` | 不一致: 複製規則 | 公式と 132、縮小 Rust と 132、公式と縮小 Rust が 132 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `mncompile/benchmarks/results/20.dram-ul-256-16p/kernel.vsm` | 不一致: 複製規則 | 公式と 1440、縮小 Rust と 1440、公式と縮小 Rust が 1440 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `mncompile/benchmarks/results/20.fizzbuzz/kernel.vsm` | 不一致: 複製規則 | 公式と 4656、縮小 Rust と 1076、公式と縮小 Rust が 4660 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `mncompile/benchmarks/results/27.dram-ul-16-1024/kernel.vsm` | 不一致: 複製規則 | 公式と 4304、縮小 Rust と 4304、公式と縮小 Rust が 4304 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `mncompile/benchmarks/results/6.subrow-vec/kernel.vsm` | 不一致: 複製規則 | 公式と 960、縮小 Rust と 960、公式と縮小 Rust が 960 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `mncompile/benchmarks/results/8.sumcol/kernel.vsm` | 不一致: 複製規則 | 公式と 16、縮小 Rust と 16、公式と縮小 Rust が 16 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `problems/12.divrow-vec/answer.vsm` | 不一致: 複製規則 | 公式と 480、縮小 Rust と 480、公式と縮小 Rust が 480 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `problems/14.exp/answer.vsm` | 不一致: 複製規則 | 公式と 16、縮小 Rust と 16、公式と縮小 Rust が 16 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `problems/16.onehot/answer.vsm` | 不一致: 複製規則 | 公式と 101、縮小 Rust と 60、公式と縮小 Rust が 60 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 48 |
| `problems/18.dram-ul-256-16/answer.vsm` | 不一致: 複製規則 | 公式と 704、縮小 Rust と 448、公式と縮小 Rust が 704 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `problems/18.dram-ul-256-16/main.vsm` | 不一致: 複製規則 | 公式と 704、縮小 Rust と 448、公式と縮小 Rust が 704 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `problems/20.dram-ul-256-16p/answer.vsm` | 不一致: 複製規則 | 公式と 896、縮小 Rust と 896、公式と縮小 Rust が 896 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `problems/27.dram-ul-16-1024/answer.vsm` | 不一致: 複製規則 | 公式と 3296、縮小 Rust と 2272、公式と縮小 Rust が 3296 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `problems/31.dram-ul-256/answer.vsm` | 不一致: 複製規則 | 公式と 360、縮小 Rust と 360、公式と縮小 Rust が 168 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 192 |
| `problems/6.subrow-vec/answer.vsm` | 不一致: 複製規則 | 公式と 416、縮小 Rust と 416、公式と縮小 Rust が 416 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `problems/8.sumcol/answer.vsm` | 不一致: 複製規則 | 公式と 160、縮小 Rust と 160、公式と縮小 Rust が 40 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 120 |
| `problems/8.sumcol/main.vsm` | 不一致: 複製規則 | 公式と 32、縮小 Rust と 32、公式と縮小 Rust が 32 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `problems/challenge/11.square-sum/answer.vsm` | 不一致: 複製規則 | 公式と 52、縮小 Rust と 52、公式と縮小 Rust が 52 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `problems/challenge/11.square-sum/main.vsm` | 不一致: 複製規則 | 公式と 52、縮小 Rust と 52、公式と縮小 Rust が 52 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `problems/challenge/25.hsv2rgb/answer.vsm` | 不一致: 複製規則 | 公式と 60、縮小 Rust と 68、公式と縮小 Rust が 76 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 4 |
| `problems/challenge/25.hsv2rgb/main.vsm` | 不一致: 複製規則 | 公式と 60、縮小 Rust と 68、公式と縮小 Rust が 76 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 4 |
| `research/experiments/isa-analyst/progs/e2_l1bmd_extent.vsm` | 不一致: 複製規則 | 公式と 240、縮小 Rust と 180、公式と縮小 Rust が 240 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/isa-analyst/progs/e2_multiwrite.vsm` | 不一致: 複製規則 | 公式と 60、縮小 Rust と 45、公式と縮小 Rust が 60 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/isa-analyst/progs/e2_three_mem.vsm` | 不一致: 複製規則 | 公式と 344、縮小 Rust と 279、公式と縮小 Rust が 365 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/lowerbound/nine_word.vsm` | 不一致: 複製規則 | 公式と 3584、縮小 Rust と 1256、公式と縮小 Rust が 4840 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/packer/probes/p07_tag_2block.vsm` | 不一致: 複製規則 | 公式と 4712、縮小 Rust と 987、公式と縮小 Rust が 4712 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/packer/probes/p12_2block_pack.vsm` | 不一致: 複製規則 | 公式と 4712、縮小 Rust と 1128、公式と縮小 Rust が 4712 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/packer/probes/p12_final_2block.vsm` | 不一致: 複製規則 | 公式と 4712、縮小 Rust と 1128、公式と縮小 Rust が 4712 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/resched/11.square-sum/base.vsm` | 不一致: 複製規則 | 公式と 52、縮小 Rust と 52、公式と縮小 Rust が 52 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/resched/12.divrow-vec/best.vsm` | 不一致: 複製規則 | 公式と 480、縮小 Rust と 480、公式と縮小 Rust が 480 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/resched/12.divrow-vec/p1.vsm` | 不一致: 複製規則 | 公式と 480、縮小 Rust と 480、公式と縮小 Rust が 480 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/resched/14.exp/a14.vsm` | 不一致: 複製規則 | 公式と 16、縮小 Rust と 16、公式と縮小 Rust が 16 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/resched/14.exp/exp14.vsm` | 不一致: 複製規則 | 公式と 16、縮小 Rust と 16、公式と縮小 Rust が 16 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/resched/16.onehot/c23.vsm` | 不一致: 複製規則 | 公式と 43、縮小 Rust と 15、公式と縮小 Rust が 32 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 13 |
| `research/experiments/resched/25.hsv2rgb/dbg.vsm` | 不一致: 複製規則 | 公式と 60、縮小 Rust と 68、公式と縮小 Rust が 76 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 4 |
| `research/experiments/resched/27.dram-ul-16-1024/base.vsm` | 不一致: 複製規則 | 公式と 3296、縮小 Rust と 2272、公式と縮小 Rust が 3296 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/resched/27.dram-ul-16-1024/c3.vsm` | 不一致: 複製規則 | 公式と 2272、縮小 Rust と 2272、公式と縮小 Rust が 2272 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/resched/27.dram-ul-16-1024/v_bar.vsm` | 不一致: 複製規則 | 公式と 3296、縮小 Rust と 2272、公式と縮小 Rust が 3296 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/resched/27.dram-ul-16-1024/v_noimm.vsm` | 不一致: 複製規則 | 公式と 3296、縮小 Rust と 2272、公式と縮小 Rust が 3296 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/resched/27.dram-ul-16-1024/v_t1.vsm` | 不一致: 複製規則 | 公式と 3296、縮小 Rust と 2272、公式と縮小 Rust が 3296 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/resched/27.dram-ul-16-1024/v_t2.vsm` | 不一致: 複製規則 | 公式と 3296、縮小 Rust と 2272、公式と縮小 Rust が 3296 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/resched/6.subrow-vec/best.vsm` | 不一致: 複製規則 | 公式と 416、縮小 Rust と 416、公式と縮小 Rust が 416 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/resched/6.subrow-vec/cand22.vsm` | 不一致: 複製規則 | 公式と 416、縮小 Rust と 416、公式と縮小 Rust が 416 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/resched/6.subrow-vec/cand23.vsm` | 不一致: 複製規則 | 公式と 448、縮小 Rust と 448、公式と縮小 Rust が 448 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/resched/8.sumcol/base.vsm` | 不一致: 複製規則 | 公式と 208、縮小 Rust と 208、公式と縮小 Rust が 48 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 160 |
| `research/experiments/resched/8.sumcol/best.vsm` | 不一致: 複製規則 | 公式と 160、縮小 Rust と 160、公式と縮小 Rust が 40 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 120 |
| `research/experiments/resched/8.sumcol/c6a.vsm` | 不一致: 複製規則 | 公式と 160、縮小 Rust と 160、公式と縮小 Rust が 40 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 120 |
| `research/experiments/resched/8.sumcol/c7a.vsm` | 不一致: 複製規則 | 公式と 208、縮小 Rust と 208、公式と縮小 Rust が 48 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 160 |
| `research/experiments/resched/dar-sweep/18.dram-ul-256-16/a2.vsm` | 不一致: 複製規則 | 公式と 480、縮小 Rust と 448、公式と縮小 Rust が 480 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/resched/dram-sweep/18.dram-ul-256-16/base.vsm` | 不一致: 複製規則 | 公式と 704、縮小 Rust と 448、公式と縮小 Rust が 704 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/resched/dram-sweep/20.dram-ul-256-16p/base.vsm` | 不一致: 複製規則 | 公式と 896、縮小 Rust と 896、公式と縮小 Rust が 896 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/resched/dram-sweep/27.dram-ul-16-1024/base.vsm` | 不一致: 複製規則 | 公式と 3296、縮小 Rust と 2272、公式と縮小 Rust が 3296 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/resched/dram-sweep/31.dram-ul-256/base.vsm` | 不一致: 複製規則 | 公式と 360、縮小 Rust と 360、公式と縮小 Rust が 168 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 192 |
| `research/experiments/resched/mnist-small/7.sumcol-mini/s4_l1bm.vsm` | 不一致: 複製規則 | 公式と 32、縮小 Rust と 32、公式と縮小 Rust が 24 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 8 |
| `research/preliminary/fizzbuzz-delivery/vsm/nine_word.vsm` | 不一致: 複製規則 | 公式と 3584、縮小 Rust と 1256、公式と縮小 Rust が 4840 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |

</details>

<details>
<summary><code>vpe1</code>: 13 本</summary>

- y に e を付けた fvfma: 縮小 Rust が 1 ULP ずれる（divergences.md の 27、契約 §1、WP34）: 13

| 本 | 分類 | 証拠（長語の数） |
| --- | --- | --- |
| `problems/challenge/20.fizzbuzz/answer.vsm` | 不一致: ゼロ規則 + Rust の食い違い | 公式と 5560、縮小 Rust と 12、公式と縮小 Rust が 5560 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/fable52/v13_54.vsm` | 不一致: ゼロ規則 + Rust の食い違い | 公式と 5210、縮小 Rust と 12、公式と縮小 Rust が 5210 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/fable52/v13_55.vsm` | 不一致: ゼロ規則 + Rust の食い違い | 公式と 5210、縮小 Rust と 12、公式と縮小 Rust が 5210 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/fable52/v15_47.vsm` | 不一致: ゼロ規則 + Rust の食い違い | 公式と 5560、縮小 Rust と 12、公式と縮小 Rust が 5560 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/fable52/v15_47_commented.vsm` | 不一致: ゼロ規則 + Rust の食い違い | 公式と 5560、縮小 Rust と 12、公式と縮小 Rust が 5560 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/fable52/v15_47_fmt.vsm` | 不一致: ゼロ規則 + Rust の食い違い | 公式と 5560、縮小 Rust と 12、公式と縮小 Rust が 5560 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/fable52/v15_48.vsm` | 不一致: ゼロ規則 + Rust の食い違い | 公式と 5668、縮小 Rust と 24、公式と縮小 Rust が 5668 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/fable52/v15_49.vsm` | 不一致: ゼロ規則 + Rust の食い違い | 公式と 5680、縮小 Rust と 12、公式と縮小 Rust が 5680 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/fable52/v15_50.vsm` | 不一致: ゼロ規則 + Rust の食い違い | 公式と 5752、縮小 Rust と 12、公式と縮小 Rust が 5752 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/fable52/v15_51.vsm` | 不一致: ゼロ規則 + Rust の食い違い | 公式と 5140、縮小 Rust と 12、公式と縮小 Rust が 5140 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/fable52/v9_55.vsm` | 不一致: ゼロ規則 + Rust の食い違い | 公式と 5210、縮小 Rust と 12、公式と縮小 Rust が 5210 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `research/experiments/fable52/v9_57.vsm` | 不一致: ゼロ規則 + Rust の食い違い | 公式と 5198、縮小 Rust と 12、公式と縮小 Rust が 5198 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |
| `solutions/02_fable_47.vsm` | 不一致: ゼロ規則 + Rust の食い違い | 公式と 5560、縮小 Rust と 12、公式と縮小 Rust が 5560 長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式: 0 |

</details>

<details>
<summary><code>m4l2</code>: 1 本</summary>

- 縮小 Rust の実行がない（Rust Sim が .vsm を読めない）。RTL が公式と違う長語はすべて DRAM / L2BM / L1BM で、RTL が 0、公式が 0 以外: 存在しないユニットのデータ（ゼロ規則）: 1

| 本 | 分類 | 証拠（長語の数） |
| --- | --- | --- |
| `problems/challenge/20.fizzbuzz/lpha100.vsm` | 不一致: ゼロ規則（縮小 Rust なし） | 公式と 4480、縮小 Rust と 、公式と縮小 Rust が  長語違う。公式 = 縮小 Rust なのに RTL ≠ 公式:  |

</details>

<details>
<summary><code>M2aR</code>（実機）: 49 本</summary>

- 同じ本のゼロ規則の実行は縮小 Rust と一致する（pass c）。公式の結果は存在しない MAB / L1B に依存し、それらは実装したものの複製ではない（SPMD でない）: 49

| 本 | 分類 | 証拠（長語の数） |
| --- | --- | --- |
| `docs/mnist-golf/submissions/18.dram-ul-256-16.vsm` | 不一致: 複製規則 | 実機の表: 704 differ, 0 only official, 0 only board |
| `docs/mnist-golf/submissions/20.dram-ul-256-16p.vsm` | 不一致: 複製規則 | 実機の表: 896 differ, 0 only official, 0 only board |
| `docs/mnist-golf/submissions/27.dram-ul-16-1024.vsm` | 不一致: 複製規則 | 実機の表: 3296 differ, 0 only official, 0 only board |
| `docs/mnist-golf/submissions/28.dram-dl-16-16.vsm` | 不一致: 複製規則 | 実機の表: 288 differ, 0 only official, 0 only board |
| `docs/mnist-golf/submissions/31.dram-ul-256.vsm` | 不一致: 複製規則 | 実機の表: 360 differ, 0 only official, 0 only board |
| `docs/mnist-golf/submissions/8.sumcol.vsm` | 不一致: 複製規則 | 実機の表: 208 differ, 0 only official, 0 only board |
| `mncompile/benchmarks/results/16.count-up/kernel.vsm` | 不一致: 複製規則 | 実機の表: 18640 differ, 0 only official, 0 only board |
| `mncompile/benchmarks/results/16.onehot/kernel.vsm` | 不一致: 複製規則 | 実機の表: 198 differ, 0 only official, 0 only board |
| `mncompile/benchmarks/results/18.dram-ul-256-16/kernel.vsm` | 不一致: 複製規則 | 実機の表: 704 differ, 0 only official, 0 only board |
| `mncompile/benchmarks/results/18.inversion-small/kernel.vsm` | 不一致: 複製規則 | 実機の表: 8 differ, 0 only official, 0 only board |
| `mncompile/benchmarks/results/19.inversion/kernel.vsm` | 不一致: 複製規則 | 実機の表: 132 differ, 0 only official, 0 only board |
| `mncompile/benchmarks/results/20.dram-ul-256-16p/kernel.vsm` | 不一致: 複製規則 | 実機の表: 1440 differ, 0 only official, 0 only board |
| `mncompile/benchmarks/results/27.dram-ul-16-1024/kernel.vsm` | 不一致: 複製規則 | 実機の表: 4304 differ, 0 only official, 0 only board |
| `mncompile/benchmarks/results/28.dram-dl-16-16/kernel.vsm` | 不一致: 複製規則 | 実機の表: 288 differ, 0 only official, 0 only board |
| `problems/18.dram-ul-256-16/answer.vsm` | 不一致: 複製規則 | 実機の表: 704 differ, 0 only official, 0 only board |
| `problems/18.dram-ul-256-16/main.vsm` | 不一致: 複製規則 | 実機の表: 704 differ, 0 only official, 0 only board |
| `problems/20.dram-ul-256-16p/answer.vsm` | 不一致: 複製規則 | 実機の表: 896 differ, 0 only official, 0 only board |
| `problems/27.dram-ul-16-1024/answer.vsm` | 不一致: 複製規則 | 実機の表: 3296 differ, 0 only official, 0 only board |
| `problems/28.dram-dl-16-16/answer.vsm` | 不一致: 複製規則 | 実機の表: 288 differ, 0 only official, 0 only board |
| `problems/28.dram-dl-16-16/main.vsm` | 不一致: 複製規則 | 実機の表: 288 differ, 0 only official, 0 only board |
| `problems/31.dram-ul-256/answer.vsm` | 不一致: 複製規則 | 実機の表: 360 differ, 0 only official, 0 only board |
| `problems/8.sumcol/answer.vsm` | 不一致: 複製規則 | 実機の表: 160 differ, 0 only official, 0 only board |
| `research/experiments/algo-redesign/t_coord.vsm` | 不一致: 複製規則 | 実機の表: 3584 differ, 0 only official, 0 only board |
| `research/experiments/algo-redesign/t_coord2.vsm` | 不一致: 複製規則 | 実機の表: 3584 differ, 0 only official, 0 only board |
| `research/experiments/isa-analyst/progs/e2_l1bmd_extent.vsm` | 不一致: 複製規則 | 実機の表: 240 differ, 0 only official, 0 only board |
| `research/experiments/isa-analyst/progs/e2_multiwrite.vsm` | 不一致: 複製規則 | 実機の表: 60 differ, 0 only official, 0 only board |
| `research/experiments/isa-analyst/progs/e2_three_mem.vsm` | 不一致: 複製規則 | 実機の表: 344 differ, 0 only official, 0 only board |
| `research/experiments/lowerbound/nine_word.vsm` | 不一致: 複製規則 | 実機の表: 3584 differ, 0 only official, 0 only board |
| `research/experiments/packer/probes/p07_tag_2block.vsm` | 不一致: 複製規則 | 実機の表: 4712 differ, 0 only official, 0 only board |
| `research/experiments/packer/probes/p12_2block_pack.vsm` | 不一致: 複製規則 | 実機の表: 4712 differ, 0 only official, 0 only board |
| `research/experiments/packer/probes/p12_final_2block.vsm` | 不一致: 複製規則 | 実機の表: 4712 differ, 0 only official, 0 only board |
| `research/experiments/resched/27.dram-ul-16-1024/base.vsm` | 不一致: 複製規則 | 実機の表: 3296 differ, 0 only official, 0 only board |
| `research/experiments/resched/27.dram-ul-16-1024/c3.vsm` | 不一致: 複製規則 | 実機の表: 2272 differ, 0 only official, 0 only board |
| `research/experiments/resched/27.dram-ul-16-1024/v_bar.vsm` | 不一致: 複製規則 | 実機の表: 3296 differ, 0 only official, 0 only board |
| `research/experiments/resched/27.dram-ul-16-1024/v_noimm.vsm` | 不一致: 複製規則 | 実機の表: 3296 differ, 0 only official, 0 only board |
| `research/experiments/resched/27.dram-ul-16-1024/v_t1.vsm` | 不一致: 複製規則 | 実機の表: 3296 differ, 0 only official, 0 only board |
| `research/experiments/resched/27.dram-ul-16-1024/v_t2.vsm` | 不一致: 複製規則 | 実機の表: 3296 differ, 0 only official, 0 only board |
| `research/experiments/resched/8.sumcol/base.vsm` | 不一致: 複製規則 | 実機の表: 208 differ, 0 only official, 0 only board |
| `research/experiments/resched/8.sumcol/best.vsm` | 不一致: 複製規則 | 実機の表: 160 differ, 0 only official, 0 only board |
| `research/experiments/resched/8.sumcol/c6a.vsm` | 不一致: 複製規則 | 実機の表: 160 differ, 0 only official, 0 only board |
| `research/experiments/resched/8.sumcol/c7a.vsm` | 不一致: 複製規則 | 実機の表: 208 differ, 0 only official, 0 only board |
| `research/experiments/resched/dar-sweep/18.dram-ul-256-16/a2.vsm` | 不一致: 複製規則 | 実機の表: 480 differ, 0 only official, 0 only board |
| `research/experiments/resched/dram-sweep/18.dram-ul-256-16/base.vsm` | 不一致: 複製規則 | 実機の表: 704 differ, 0 only official, 0 only board |
| `research/experiments/resched/dram-sweep/20.dram-ul-256-16p/base.vsm` | 不一致: 複製規則 | 実機の表: 896 differ, 0 only official, 0 only board |
| `research/experiments/resched/dram-sweep/27.dram-ul-16-1024/base.vsm` | 不一致: 複製規則 | 実機の表: 3296 differ, 0 only official, 0 only board |
| `research/experiments/resched/dram-sweep/28.dram-dl-16-16/base.vsm` | 不一致: 複製規則 | 実機の表: 288 differ, 0 only official, 0 only board |
| `research/experiments/resched/dram-sweep/31.dram-ul-256/base.vsm` | 不一致: 複製規則 | 実機の表: 360 differ, 0 only official, 0 only board |
| `research/experiments/resched/mnist-small/7.sumcol-mini/s4_l1bm.vsm` | 不一致: 複製規則 | 実機の表: 32 differ, 0 only official, 0 only board |
| `research/preliminary/fizzbuzz-delivery/vsm/nine_word.vsm` | 不一致: 複製規則 | 実機の表: 3584 differ, 0 only official, 0 only board |

</details>

- 「不一致: ゼロ規則 + Rust の食い違い」の 13 行（`vpe1` 13）: RTL が公式と違う長語は、どれも公式と縮小 Rust が違う長語でもある（ゼロ規則）。RTL が縮小 Rust と違う長語の値の組は RTL `ceb145a2cec7ef10` / 縮小 Rust `ceb145a3cec7ef10` だけで、WP34 が公式で単独に確かめた fvfma の演算（公式 = RTL）の値。同じ本は 16 MAB では `vpe16` で 「縮小 Rust と一致」13 本、`m3` で 「縮小 Rust と一致」13 本。
- 「不一致: 複製規則」の 119 行（`M2aR` 49、`m2rep` 70）は、同じ本のゼロ規則の実行（`m2` / `results_m2_board.tsv`）がどれも pass c（縮小 Rust と全長語一致）であることで説明する。RTL の各ユニットの計算はゼロ規則で確かめられており、公式との違いは存在しないユニットのデータが複製でないことによる。
  - 「公式 = 縮小 Rust なのに RTL ≠ 公式」が 0 でない 17 行（`submissions/16.onehot.vsm`, `submissions/31.dram-ul-256.vsm`, `submissions/8.sumcol.vsm` など）は、公式の実行で存在しないユニットが 0（または単位元）を出し、複製規則は実装したユニットの値の写しを出すところ。これも SPMD でないことによる。
  - 複製規則の正解を作る道具はない（公式が正解になるのは SPMD の本だけ）。そのためこの行は規則で説明するもので、長語ごとに確かめたものではない。複製規則の RTL は、`m2rep` で公式と一致した 117 本、WP37 の直接試験 `replica_forms`（1,536 長語）、実機の hello_world で確かめてある。

## 8. 再現

```
# 全構成の回帰（Verilator、9 構成 3,816 本、約 25 分）。表は build/all/results_<構成>.tsv
python mncore/sim/regress/all.py
# コミット済みの表との比較（構成ごと）
python mncore/sim/regress/cmp_tables.py mncore/sim/regress/results_vpe16_ux3.tsv mncore/sim/regress/build/all/results_m3.tsv
# 証拠（E_RANGE の原因と不一致の長語）を build/ のジョブから集める
python mncore/sim/regress/conformance.py --collect
# この文書を作る / 最新か確かめる
python mncore/sim/regress/conformance.py
python mncore/sim/regress/conformance.py --check
# 実機の M3 の表を差し替える（WP44 の後）
python mncore/sim/regress/conformance.py --hw M3=mncore/fpga/top_m3/logs/<table>.tsv
```

- 最初の回帰には公式（WSL の `assemble3` / `gpfn3_package_main`）と縮小 Rust（`topo_rs`）の結果のキャッシュが要る（`mncore/sim/regress/README.md`）。公式のバイナリはこのリポジトリに含まない。
- 実機の表は各ビットストリームの `hwrun.py` / `mnrun.py regress` が書く（`mncore/fpga/*/`、`mncore/tools/host/mnrun.py`）。
