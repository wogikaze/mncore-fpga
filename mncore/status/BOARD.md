# 進捗ボード（lead が更新）

| WP | 内容 | Wave | 状態 | 備考 |
| --- | --- | --- | --- | --- |
| WP00 | キックオフ | 0 | 完了 2026-11-24 | git init、submodule、雛形、simrun selftest PASS（sim、lint、synth） |
| WP01 | ISA スキーマと Python デコーダ | 1 | 完了 2026-11-24 | 110 + 12 欄を確定。22,835 語の往復で不一致 0。unittest 31 件（lead が再実行して OK） |
| WP02 | ゴールデン基盤 | 1 | 完了 2026-11-24 | 959 本を全件比較。一致 801、不一致 8（MV n128 の Rust 退行 6、PDM の d get 2）。test_golden 21 件は lead が再実行して OK |
| WP03 | ベクタ生成 | 1 | 完了 2026-11-24 | 5 unit、584,743 行。公式との食い違い 4 種、34,685 行（disputed）。--official-expect で 34,685 行を公式の出力に置き換え、全 584,743 行が公式と一致。cargo test は lead が再実行して OK |
| WP04 | UART、ホスト | 1 | 完了 2026-11-24 | 実機 22 項目 PASS、最大 3 Mbaud。BL616 で読み出し約 70 KiB/s が上限。test_mnhost と sim は lead が再実行して OK。ndmp の細部は WP02 に合わせる作業が残る |
| WP05 | SDRAM | 1 | 完了 2026-11-24 | 実機で 8 MiB 全域 × 100 回の照合で誤り 0（54/99/108 MHz）。推奨 99 MHz CL2、連続 387 MB/s、ランダム 167 MB/s。sim と lint は lead が再実行して PASS |
| WP06 | Rust Sim の縮小トポロジ対応 | 1 | 完了 2026-11-24 | topo-param `5f0ceb1`（push 済み）。縮小 10 構成で不一致 0。MV n128 の退行を修正し、conformance は 146 件すべて一致。lead が sweep で 12 本を再確認 |
| WP07 | 資源とレシピ | 1 | 完了 2026-11-24 | `07-device-budget.md`。レシピ 6 本。`recipes.py check` は lead が再実行して PASS。§6 の予算を改訂 |
| WP10 | RTL デコーダ | 2 | 完了 2026-11-24 | yaml から生成。j 8,926 語と m 1,220 語で不一致 0。LUT 約 190。sim、lint、synth は lead が再実行して PASS |
| WP11 | 整数 ALU | 2 | 完了 2026-11-24 | 144,645 行 × 2 構成で一致（disputed 29,126 行を含む）。LUT 2,142（-nowidelut で 1,871）、124 MHz。sim と lint は lead が再実行して PASS |
| WP12 | FP の FMA | 2 | 完了 2026-11-25 | fp 62,340 行、mau 52,480 行、境界 39,669 行が公式と一致。FMA は DSP 8、LUT 約 2,700。round_twice の規則を確定。sim と lint は lead が再実行して PASS |
| WP13 | FP 系の ALU 命令 | 2 | 完了 2026-11-25 | 151,856 行で一致。fp_alu の LUT 約 2,500、bfn 約 2,700、約 105 MHz。sim と lint は lead が再実行して PASS |
| WP14 | PE の記憶 | 2 | 完了 2026-11-25 | 公式エミュレータを期待値にした 86 本で 29,568 長語が一致。BSRAM 8、LUT 約 5,500、62 MHz。Rust Sim との食い違い 3 件。sim と lint は lead が再実行して PASS |
| WP20 | PE コアの統合 | 3 | 完了 2026-11-25 | pe1 の 260 本のうち 259 本が公式と一致（残り 1 本は bfn のため比較対象外）。直接試験 14,494 か所、変異 21 種。全部入りは LUT 80% で配置できず、FPALU=0 なら 66%。lead が sim、lint、回帰の一部を再実行して PASS |
| WP21 | 1 PE を実機で動かす | 3 | **完了 2026-11-25（M1）** | 実機で pe1 の 260 本のうち 256 本が公式と一致し、値の食い違いは 0（FPALU=3、27 MHz、LUT4 75%）。残り 4 本は E_UNSUPPORTED（floor、fmax、bfn）。lead も実機で 4 本を再実行して一致 |
| WP30 | MAB（4 PE の時分割） | 4a | 完了 2026-11-25 | 4 PE の 260 本すべてが公式と一致（bfn を含む）。1 PE は 259 で退行なし。実機は機能別の 2 本で、値の食い違い 0。BSRAM 33/46。mab と core は lead が再実行して PASS |
| WP31 | L1BM ユニット | 4a | 完了 2026-11-25 | 公式を期待値にした 96 本、rrn 186,396 行で一致。N_MAB=1、RRN=2 で LUT 約 1,500、BSRAM 4。sim と lint は lead が再実行して PASS |
| WP35 | 面積の削減 | 4a | 完了 2026-11-25 | LUT 換算 −2,479。1 PE の全部入りが LUT4 71% で配置でき、実機で 259/260 一致。lsu に NPE を追加。pemem、mab、top_1pe は lead が再実行して PASS |
| WP32 | L2BM | 4b | 完了 2026-11-25 | 公式を期待値にした 105 本が一致（hello_world の縮約部分を含む）。RRN=2、DAR=0 で LUT 約 1,100、BSRAM 8。sim は lead が再実行して PASS |
| WP33 | MV | 4b | 完了 2026-11-25 | 公式を期待値にした 64 本が 2 環境で一致。実機で 192 回と 160 回の試行がすべて一致し、hello_world の MV も通る。LUT 約 1,100、BSRAM 0。DAR は M2 では不要。sim と lint は lead が再実行して PASS | |
| WP36 | 行列 | 4b | 完了 2026-11-25 | 行列の 122 本すべてが公式と一致。4 PE は 260/260、1 PE は 259/260 で退行なし。実機は行列入りの構成で LUT4 72%。mat と mab は lead が再実行して PASS |
| WP37 | M2 の統合（hello_world を実機で） | 4c | **完了 2026-11-25（M2）** | 実機で hello_world が通った。複製規則では "Hello, world!" が出て、公式の 15,632 長語と一致。ゼロ規則では縮小 Rust と一致。回帰は閉じた本が 100/100（公式）、それ以外が 95/95（縮小 Rust）で、値の食い違い 0。MAU 入りの M2 は面積が足りず、機能別の 2 本で実行。lead が実機で hello の 4 本を再実行し、RTL と同じ結果 |
| WP34 | 仮想 PE（LM 2048、64 PE） | 5a | 完了 2026-11-26 | LM 2048 と 64 PE を実現。RTL の 811 本で最後まで実行した 500 本がすべて一致（公式 424、縮小 Rust 76）。実機は 64 PE で 100/100 が公式と一致。値の食い違い 0。デザイン ID は lead が 0x06 に変更。vpe、core、mab は lead が再実行して PASS |
| WP38 | 自動切り替えの実行器 | 5a | 完了 2026-11-26 | 公式の hello_world が mnrun 1 回で最後まで実行できた（複製規則で公式と一致）。M2 の回帰は E_UNSUPPORTED が 82 → 27、値の食い違い 0。残る 27 本は同じ語で複数のユニットを使う。test_mnrun / test_mnhost と multi は lead が再実行して PASS |
| WP42a | 公開文書の下書き | 5a | 完了 2026-11-25 | README、architecture、isa-notes、divergences（26 件）、日本語版。点検の結果はユーザーの判断待ち（コミットの Gmail、公式の出力の扱い）。パスの片付けは WP42b で行う |
| WP40 | 統合と適合試験 | 5b | 完了 2026-12-01 | `conformance.py` が表とログから `docs/conformance.md`（英日）を生成する。シミュレーションは 8 構成 3,005 本のうち 2,166 本（72.1%）が一致、未知の不一致 0。コーパスの 811 本のうち 618 本（76.2%）がどれかの構成で一致。実機は 16 表 2,826 本のうち 2,799 本が RTL と同じ（残り 27 本は mnrun の計画どおりの E_UNSUPPORTED）、未知の不一致 0。どこでも動かない 193 本のうち 162 本は行列と L1BM / L2BM / MV の併用。lead が main で `conformance.py --check` を再実行して PASS |
| WP39 | 演算器の共有化（M3: 全機能を 1 本に） | 5b | **完了 2026-12-01（M3）** | 共有のマイクロコード演算器 `mn_ux` で、MAU、FP ALU の全命令、bfn、整数 ALU、L1BM / L2BM の縮約を 1 台で実行する。M3（64 PE、LM 2048、L1BM / L2BM / MV、行列なし）が LUT4 74.4%、コア 38 MHz。実機の M3 1 本で M2 の 247 本が RTL と同じ分類になり、E_UNSUPPORTED 0。FizzBuzz の解答が実機で最後まで動いた。1 語あたりは 64 PE で 6.4 倍遅い。lead が main で `all.py --quick`（8 構成）と m3 の全件 811 本（353 秒）を再実行して表と同じ。実機で FizzBuzz の解答、hello_world、exp の 3 本が合格 |
| WP41 | デモ（hello、FizzBuzz） | 5b | 完了 2026-11-26 | hello.py で "Hello, world!" が公式と一致（9 s）。fizzbuzz.py は 4 PE で 1〜32、64 PE で 1〜512 が公式と一致。lead も実機で hello を再実行して PASS |
| WP42b | 公開の仕上げ | 5b | 完了 2026-12-01 | README（英日）、architecture、divergences（27 番 `fvfma` と `e`）、tools を M3 の時点に更新。マシン固有のパスは `sitepaths.py`（環境変数と既定値）へ。ログ 20 本のパスの先頭を置き換え。キャッシュがないと `all.py` が一覧を出して終了コード 3。点検で公式のバイナリ・メールアドレスはなし。WP44 の担当のファイルに残るパスは WP44 の後に lead が直す。lead が main で test_mnhost / test_mnrun、`conformance.py --check`、`all.py --quick`（77 秒）を再実行して PASS |
| WP43 | 回帰の高速化（1 回 5〜10 分） | 5b | 完了 2026-12-01 | Verilator のバックエンド、長い順の並列、`--quick`、`all.py`。全 7 構成 2,194 本が 492 秒（元は 64 PE だけで約 1 時間 40 分）。Verilator と iverilog は全本で一致。unit テストも Verilator で 1 本 1.5 分以内。実機の回帰は未測定（ロック中）。V64 と mnrun はホスト側だけでは 10 分を切れない（装置側のハッシュの案）。RTL は変えていない。lead が main で `all.py --quick`（107 秒）と `all.py`（910 秒、WP39 と同時）を再実行し、全 2,194 本がコミット済みの表と同じ |
| WP44 | 実機の回帰の高速化（装置側のハッシュ） | 5b | 完了 2026-12-01 | `brd_host_if` に `HASH_MEM`（CRC-64、LUT4 +9）。ホストは要求をまとめて送り、ハッシュが期待値と合わない範囲だけを読む。M3 で M2 の 247 本が 9,074 秒 → 110 秒、実機の `--quick` が 355 秒 → 7 秒、64 PE の 811 本が 371 秒で 811/811 が RTL と同じ。シミュレーションの全 8 構成は値もクロックも不変。lead が main で test_mnhost / test_mnrun、`conformance.py --check`、実機の `--quick`（14 秒、15/15）と M2 の 247 本（182 秒、247/247 が RTL と同じ、E_UNSUPPORTED 0）を再実行して PASS |
| WP45 | L2BM を SDRAM に（32,768 長語）、L1BM を 2,048 長語に | 6 | 完了 2026-12-02 | `L2SD`（SDRAM の 0xB0000〜）、`L1_AW` 11、`L1BS`（1 MAB でも L1BM のバッファを BSRAM に）。64 PE の 811 本で 524 本が合格（M3 は 500）、値の食い違い 0。既存の 8 構成は値もクロックも不変。`prefix.py`（RTL と縮小 Rust を語の途中まで比べる） |
| WP46 | 行列を 64 PE の仮想 PE（M3）に | 6 | 完了 2026-12-02 | `VMAT`: 16 MAB の行列レジスタを SDRAM（0xA9000〜）で入れ替え、丸めは `mn_ux`。行列の 298 本のうち WP36 の 122 本はすべて公式と一致。不一致 1 本（`del_42`、既存の 1 MAB の行列でも同じ、原因不明）。面積 +1,863（目標 +1,200 に届かず。行列 MAU のマイクロコード化で約 −520 の案） |
| WP47 | 面積の削減と M4 の統合、実機で mnist_train_step | 6 | **完了 2026-12-02（ゴール）** | **M4（0x08）1 本で mnist_train_step が実機で 1,395 語を最後まで実行し、141,568 長語が縮小 Rust・RTL と一致（04:17）**。SDRAM 制御器をコアの 27 MHz に（FIFO をなくす）。LUT4 80.1%、31.7 MHz、BSRAM 44/46。実機の M2 の 247 本が RTL と同じ。lead が実機で mnist_train_step を再実行して pass c、as RTL（1.33 s） |
