# mncore-fpga（日本語版）

**MN-Core 2** の機械語を **Sipeed Tang Nano 20K**（Gowin GW2AR-LV18）で実行する。入力は、公式アセンブラ `assemble3` が出力する flat 形式の機械語（PE 命令語 `j` 426bit、MV 命令語 `m` 82bit）。FPGA は MN-Core 2 の縮小トポロジを実装し、結果を公式エミュレータ `gpfn3_package_main` と比べる。

English: [README.md](../../README.md)

これは非公式のプロジェクトである。公式のアセンブラとエミュレータは同梱していない。ビットストリームを作って書き込むだけなら、どちらも要らない（[必要なもの](#必要なもの)を参照）。

## 何ができて、何ができないか

- ホストの PC が、`assemble3 --instruction-mode flat --disable-packer` の出力を UART で送る。FPGA は命令語を命令メモリに置いて実行する。
  - `d set` / `d get` / `r` 行は、ホスト側でメモリの読み書きに変換する。
- **チップ全体は載らない。** MN-Core 2 は 4096 PE あり、PE 内のメモリだけで約 144 MiB ある（[`mncore/01-target-analysis.md`](../../mncore/01-target-analysis.md)）。主なビットストリーム **M3** には次の縮小トポロジを実装した（チップの値は同じファイル、FPGA の値は [WP-34](../../mncore/status/WP-34.md)、[WP-39](../../mncore/status/WP-39.md)、[WP-33](../../mncore/status/WP-33.md) による）。

  | | MN-Core 2 | この FPGA（M3） |
  | --- | --- | --- |
  | グループ / L2B / L1B / MAB / PE | 4 / 8 / 64 / 1024 / 4096 | 1 / 1 / 1 / 16 / 64（仮想 PE: PE の状態を SDRAM に置き、4 PE の時分割のデータパス 1 組で 16 MAB を順に実行する） |
  | PE あたりの LM0 / LM1 | 2048 長語 | 2048 長語 |
  | PE あたりの GRF0 / GRF1、T | 256 長語、8 | 同じ |
  | L1BM / L2BM | 8192 / 32768 長語 | 1024 / 2048 長語 |
  | PDM / DRAM（パッケージ内の SDRAM） | グループあたり 4 MiB / 4 GiB | 1 MiB / 4 MiB、グループ 0 だけ |
  | 行列ユニット（`?mwrite`、`?mfma` など） | あり | M3 にはない（4 PE の専用のビットストリームにある） |

  - 実装した PE は `n0c0b0m0p0`〜`n0c0b0m15p3`。`$peid` などの ID のオペランドは、チップ上の座標の値を返す。
  - 縮小した容量の外にアクセスしたら、`E_RANGE` で止まる。黙って折り返すことはしない。
- **存在しないユニットの扱い**（ほかの 63 L1B、7 L2B など）は、ビットストリームを作るときに次の 2 つから選ぶ。
  - **ゼロ規則**（既定）: 存在しないユニットへの転送は捨て、そこから受け取る縮約・結合の入力は 0 とする。正解は、同じ縮小トポロジで実行した Rust Sim。
  - **複製規則**（`REPLICA=1`）: 存在しない MAB / L1B を、実装したユニットの複製とみなす。全ユニットが同じデータを持つ SPMD 的なプログラムでは、4096 PE の公式の結果と一致する。
  - データの移動が実装したユニットの中で閉じるプログラムは、どちらの規則でも公式と一致する。
- **M3 は行列を除く全ユニットを 1 本のビットストリームに載せる**（LUT4 74.4 %）。整数 ALU、FP ALU、ベクトル MAU、ブロックフロート化、L1BM / L2BM の縮約を、共有のマイクロコード演算器 `mn_ux` 1 台で実行する（[WP-39](../../mncore/status/WP-39.md)）。代わりに遅くなる: 64 PE で、1 語あたりのクロックは演算器を別々に置いた場合の約 6.4 倍。
- それより前の小さなビットストリームは、ユニットを分けて持つ（たとえば、ベクトル MAU を持つものと、L1BM + L2BM + MV を持つもの）。`mncore/tools/host/mnrun.py` は、隠れた状態が生きていない境目でプログラムを分け、ビットストリームを順に書き込み、状態をホストが引き継いで実行する（[WP-38](../../mncore/status/WP-38.md)）。
- **対象外のもの**:
  - auto_stride（`i` 語）とパック済みの形式。
  - 倍精度の行列 MAU（`dmfma` / `dmmul`）は実装していない。
  - 半精度の拡張表現の行列積の丸めは近似である（[divergences.md](../divergences.md)）。

設計の詳細は [architecture.md](architecture.md)（日本語）、ISA のまとめは [isa-notes.md](../isa-notes.md)（英語）、公式エミュレータと Rust Sim の食い違いは [divergences.md](../divergences.md)（英語）、全構成の一致率は [conformance.md](conformance.md)（日本語）、ツールと環境変数は [tools.md](tools.md)（日本語）にある。

## 結果

マイルストーン **M3**（2026-12-01）の時点の状態。数字にはすべて出典の報告書（[`mncore/status/`](../../mncore/status/)）を付けた。全表は英語版の [Results](../../README.md#results) と、生成した [conformance.md](conformance.md)（WP40）にある。

比べ方:

- 公式エミュレータは常に 4096 PE で実行し、実装したユニットの分を切り出して比べる。
- 「一致」は、比べた長語がすべて同じという意味である。比べるのは、実装した PE の最終状態（プローブ）、M2 からはさらに L1BM / L2BM / DRAM、そしてプログラム自身の `d get` の出力。プローブは 1 PE で 1,604 長語、4 PE で 4,368、M2 で 15,632、64 PE で 109,824 長語（[WP-37](../../mncore/status/WP-37.md)、[WP-34](../../mncore/status/WP-34.md)）。PDM は比べない（公式の `d get $p` は DRAM を出すため。[WP-02](../../mncore/status/WP-02.md)）。
- プログラムは submodule `third_party/mncore` の `.vsm` のコーパス（959 本。公式エミュレータが実行できるのは 811 本）。
- 「pass b」は公式と縮小 Rust が一致し、FPGA も両方と一致したもの（データの移動が閉じる）。「pass c」は存在しないユニットが関わって公式と縮小 Rust が違い、FPGA が縮小 Rust（ゼロ規則）と一致したもの。「値の食い違い」は、最後まで実行して正解と違った本の数。ほかの本は、同じ構成の RTL シミュレーションと同じ語で同じ理由で止まる（ビットストリームにないユニットの `E_UNSUPPORTED`、縮小した容量の `E_RANGE`）。

### 要約

| 項目 | 結果 | 出典 |
| --- | --- | --- |
| **M3** の実機: 64 PE、LM 2048、L1BM / L2BM / MV、行列を除く全ユニットを共有の演算器 `mn_ux` で | 1 本のビットストリームで LUT4 15,419 / 20,736（74.4 %）、BSRAM 46 / 46、コアの Fmax 37.98 MHz（27 MHz で動かす）。M2 の 247 本: 247 本すべてが RTL シミュレーションと同じ結果。pass b 143、pass c 75、縮小 Rust と同じ `E_RANGE` 28、`E_RANGE` 1、**`E_UNSUPPORTED` 0**、値の食い違い 0 | [WP-39](../../mncore/status/WP-39.md) |
| FizzBuzz の解答（`problems/challenge/20.fizzbuzz/answer.vsm`）を M3 で | 最後まで実行（47 語。比べた 109,824 長語が縮小 Rust と一致）。実装した 64 PE が書く DRAM の 64 長語は公式の出力と同じ: `1\n2\nFizz\n4\nBuzz\n...` | [WP-39](../../mncore/status/WP-39.md) |
| 一致率、シミュレーション（8 構成） | 3,005 本のうち 2,166 本（72.1 %）が正解と一致。不一致 83 本はすべて複製規則か既知の Rust の食い違いで説明でき、**未知の不一致 0**。公式が実行できる 811 本のうち 618 本（76.2 %）が、どれかの構成で一致 | [WP-40](../../mncore/status/WP-40.md)、[conformance.md](conformance.md) |
| 一致率、実機（16 表） | 2,826 本のうち 2,799 本が同じ構成の RTL シミュレーションと同じ（残り 27 本は mnrun の計画どおりの `E_UNSUPPORTED`）。未知の不一致 0 | [WP-40](../../mncore/status/WP-40.md) |
| 仮想 PE（WP34） | LM 2048、64 PE。811 本の RTL シミュレーションで、最後まで実行した 500 本がすべて一致（公式 424、縮小 Rust 76）。実機の 64 PE で 100 本中 100 本が公式と一致（V64 63、V64L1 37） | [WP-34](../../mncore/status/WP-34.md) |
| ビットストリームの自動切り替え（`mnrun.py`、WP38） | 公式の hello_world が 1 コマンドで動く。M2 の 247 本の `E_UNSUPPORTED` が、M2a 1 本のときの 82 本から 27 本に減った。値の食い違い 0 | [WP-38](../../mncore/status/WP-38.md) |
| デモ（WP41） | `hello.py`: 実機で "Hello, world!"、公式と一致、9.2 s。`fizzbuzz.py`: 4 PE で 1〜32、64 PE で 1〜512 が公式と Python の両方と一致 | [WP-41](../../mncore/status/WP-41.md) |
| 回帰の速さ（WP43） | Verilator で全構成: 7 構成 2,194 本が 492 s（以前は 64 PE の構成だけで約 1 時間 40 分）。M3 を足した 8 構成 3,005 本は 12 並列で 819 s。`all.py --quick` は 154 本を 81 s。Verilator と iverilog は全本で同じ結果 | [WP-43](../../mncore/status/WP-43.md)、[WP-40](../../mncore/status/WP-40.md)、[WP-42b](../../mncore/status/WP-42b.md) |

### M3（WP39）

- **共有の演算器 `mn_ux`**: 32bit のデータパス 1 本（LUT RAM のレジスタ 32 本、加減算、ファネルシフタ、LZC、16×16 の DSP 1 個）を、BSRAM のマイクロコード（63bit × 1,965 語、7 ブロック）で動かす。ベクトル MAU（d / f / h の FMA、mul、add、passa）、FP ALU の全命令（rsqrt、floor / ftoi、pack、relu、max / min）、`bfn` / `bfe`、整数 ALU と `imm`、L1BM / L2BM の縮約を実行する。単体ベクタは全行が一致: 267,138 行（MAU、FP、FP ALU、bfn）、131,671 行（整数 ALU）、186,396 行（縮約）（[WP-39](../../mncore/status/WP-39.md)）。
- **面積**: 演算器を別々に置くと LUT 換算 27,102（130.7 %）。共有化で yosys の 15,141（73.0 %）、配置配線後の LUT4 15,419（74.4 %）になった（[WP-39](../../mncore/status/WP-39.md)）。
- **RTL の回帰**: 811 本で、結果・ステップ数・比べた長語数・詳細・分類が、演算器を別々に置いた 64 PE の構成と同じ。違うのはクロックだけ（6.43 倍）。ほかの構成はクロックまで変わらない（[WP-39](../../mncore/status/WP-39.md)）。
- **実機**: M3 の 1 本で M2 の 247 本を回し、E_UNSUPPORTED は 0 本、すべて RTL と同じ分類（[WP-39](../../mncore/status/WP-39.md)）。装置側のハッシュ（`HASH_MEM`、CRC-64、LUT4 +9）で、期待値と合わない範囲だけを読むようにして、M2 の 247 本は 9,074 s から 110 s に、実機の `--quick`（15 本）は 7 s になった。64 PE の 811 本は 371 s で、811 本すべてが RTL と同じ（[WP-44](../../mncore/status/WP-44.md)）。
- **速さ**（1 語あたりのクロック、共有 / 別々）: 64 PE の全体で 6.43 倍。整数 + MAU の語は 7.99 倍、整数 + FP + MAU は 9.09 倍、L1BM / L2BM / MV だけの語は 1.13 倍。1 MAB・LM 2048 で 3.43 倍、4 PE で 8.41 倍、1 PE で 11.69 倍（[WP-39](../../mncore/status/WP-39.md)）。

### M4 と mnist_train_step（WP45〜WP47）

- **到達**: `viz/core/benchmarks/mnist_train_step.vsm`（1,395 語。行列、L1BM、L2BM、MV、MAU、bfn を使う）が、M4（デザイン ID 0x08）1 本で実機で最後まで動き、比べた 141,568 長語すべてがゼロ規則の縮小 Rust と RTL に一致（pass c。公式とは、存在しない L1B から来る LM0 の 4,096 長語だけが違う）。実機の時間は 1.3〜1.9 s（命令の書き込み 0.4〜0.5 s、実行 0.8 s（27 MHz で約 1,490 万クロック）、照合 0.1〜0.6 s）（[WP-47](../../mncore/status/WP-47.md)）。
- **やったこと**: L2BM を SDRAM に置いてチップと同じ 32,768 長語、L1BM を 2,048 長語に（[WP-45](../../mncore/status/WP-45.md)）。16 個の仮想 MAB に行列を入れ、行列レジスタを SDRAM で入れ替える（[WP-46](../../mncore/status/WP-46.md)）。SDRAM 制御器をコアのクロックで動かし、クロック乗り換えの FIFO をなくした（[WP-47](../../mncore/status/WP-47.md)）。
- **資源**: LUT4 16,606（80.1 %。配置配線が通り、27 MHz に対して 31.7 MHz、実機で確認。契約の条件付きの範囲）、BSRAM 44 / 46。実機の M2 の 247 本は 247 本とも RTL と同じ（[WP-47](../../mncore/status/WP-47.md)）。

### 仮想 PE（WP34）

- PE の状態（LM0 / LM1 / GRF0 / GRF1、T、`$omr`、`$mb` / `$nb`、`$aluf`、`$mauf`）をすべて SDRAM に置く。時分割の 4 PE のデータパス 1 組が、1 語ごとに MAB 0〜15 を順に実行し、語が使う状態だけを入れ替える（[WP-34](../../mncore/status/WP-34.md)）。
- LM 2048 で、LM 256 では `E_RANGE` だった 26 本が先へ進む。64 PE では M2 の 43 本が pass c から pass b になる（L1BM の縮約・結合が 16 MAB の実物になり、チップと同じになる）（[WP-34](../../mncore/status/WP-34.md)）。
- 64 PE の RTL シミュレーション、811 本: pass b 424、pass c 76、値の食い違い 0。280 本は行列の語で止まり（64 PE に行列レジスタはない）、31 本は `E_RANGE`（[WP-34](../../mncore/status/WP-34.md)）。
- 実機: V64（64 PE、ユニットなし、LUT4 47 %、コア 41.9 MHz）で 63 / 63、V64L1（64 PE + 16 MAB の L1BM、LUT4 66 %、40.0 MHz）で 37 / 37 が公式と一致。計 約 990 万長語、リンクの誤り 0（[WP-34](../../mncore/status/WP-34.md)）。
- 速さ: 1 語あたり、仮想 MAB 1 個で 615 クロック、16 個で 3,683 クロック（BSRAM に置いた M2 は 400）。実機の 64 PE では 1 語 2,700〜3,000 クロック、1 秒に約 9,000〜10,000 語（[WP-34](../../mncore/status/WP-34.md)）。

### ビットストリームの自動切り替え（WP38）

- `mnrun.py` は、語ごとに要るユニットと、語のあいだで生きている隠れた状態（`$aluf`、`$mauf`、`$lbf`、`$lbi`）を調べる。隠れた状態が生きていない境目で最少の区間に分け、区間ごとに組（`mncore/fpga/multi/set.json`: M2a、M2aR、MAU、MAUF3、L1MAU）のビットストリームを書き込み、PE の状態・L1BM・L2BM・MV のタグをホスト経由で引き継ぐ（[WP-38](../../mncore/status/WP-38.md)）。
- hello_world を `mnrun.py run` 1 回で: ゼロ規則（MAU → M2a）は縮小 Rust と 15,632 長語すべて一致、複製規則（MAU → M2aR）は公式と 15,632 長語すべて一致し、DRAM に "Hello, world!" が出る（[WP-38](../../mncore/status/WP-38.md)）。
- M2 の 247 本を実機で: pass b 94、pass c 76、縮小 Rust と同じ `E_RANGE` 50、`E_UNSUPPORTED` 27、値の食い違い 0。結果は全本が計画の予想どおり。2,782 s（[WP-38](../../mncore/status/WP-38.md)）。残る 27 本は、M2 のユニットと MAU / FP ALU を同じ語で使う（組のどのビットストリームも持たない）か、隠れた状態がどの境目でも生きている本。M3 は 247 本すべてを `E_UNSUPPORTED` なしで実行する（[WP-39](../../mncore/status/WP-39.md)）。
- FPGA の構成（ビットストリームの読み込み）の間、SDRAM はリフレッシュされない。1 回の切り替えで 12.6 Mbit 中 3 ビットが化けた。そこでホストは、PDM / DRAM への書き込みを、それを使う MV の語の直前まで保留する（[WP-38](../../mncore/status/WP-38.md)）。

### デモ（WP41）

| コマンド | ビットストリーム | 実機の出力 | 照合の相手 | 時間 | 出典 |
| --- | --- | --- | --- | --- | --- |
| `python mncore/demo/hello.py` | MAU（語 0〜3）、M2aR（4〜8） | DRAM n0 `48656c6c6f2c2077 6f726c64212afe00` = "Hello, world!" | 公式エミュレータ、2 / 2 長語 | 9.2 s（うち 2 本の書き込み 6.8 s） | [WP-41](../../mncore/status/WP-41.md) |
| `python mncore/demo/fizzbuzz.py` | L1MAU（4 PE） | 1〜32 の FizzBuzz | 公式 16 / 16 長語、Python 32 / 32 | 8.3 s | [WP-41](../../mncore/status/WP-41.md) |
| `python mncore/demo/fizzbuzz.py --program int` | V64（64 PE） | 1〜512 の FizzBuzz（デモのために書いた整数だけの解答、27 語） | 公式 256 / 256 長語、Python 512 / 512 | 15.1 s | [WP-41](../../mncore/status/WP-41.md) |

3 つとも公式ツールなし（`--no-official`）でも動く。そのときは `mncore/demo/programs/` にコミットした公式アセンブラの出力と、記録した公式エミュレータの出力を使う（[WP-41](../../mncore/status/WP-41.md)）。

### それより前のマイルストーン

- **M1**（[WP-21](../../mncore/status/WP-21.md)）: 1 PE を実機で。260 本のうち 256 本が公式と一致し、残り 4 本は `E_UNSUPPORTED`。値の食い違い 0。
- **4 PE（1 MAB の時分割）と行列ユニット**（[WP-30](../../mncore/status/WP-30.md)、[WP-36](../../mncore/status/WP-36.md)）: 機能別のビットストリームで実機で動かした。どれも全本が RTL シミュレーションと同じ結果で、値の食い違いは 0。
- **M2**（[WP-37](../../mncore/status/WP-37.md)）: 1 MAB + L1BM + L2BM + MV。実機の 247 本が全本 RTL と同じ結果で、値の食い違い 0。hello_world は 2 本のビットストリームに分け、PE の状態を手作業で引き継いで実行した（複製規則で "Hello, world!"、比べた 15,632 長語が公式と一致）。

### RTL シミュレーション

`mncore/sim/regress/all.py` の 8 構成（Verilator でも iverilog でも同じ結果）。「一致」は pass、pass b、pass c の合計（[conformance.md](conformance.md) の 3 節、[WP-40](../../mncore/status/WP-40.md)）。

| 構成 | PE、LM | ユニット | 本数 | 一致 | 説明のつく不一致 | `E_UNSUPPORTED` | `E_RANGE` |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| `pes1` | 1、512 | PE の全ユニット | 260 | 259 | 0 | 1（bfn は 4 PE が要る） | 0 |
| `pes4` | 4、256 | PE の全ユニット | 260 | 260 | 0 | 0 | 0 |
| `mat` | 4、256 | + 行列ユニット | 122 | 122 | 0 | 0 | 0 |
| `m2` | 4、256 | + L1BM、L2BM、MV | 247 | 195 | 0 | 0 | 52 |
| `m2rep` | 4、256 | `m2` の複製規則 | 247 | 125 | 70（複製規則） | 0 | 52 |
| `vpe1` | 仮想 4、2048 | `m2` のユニット | 247 | 205 | 13（Rust の `fvfma` の食い違い） | 0 | 29 |
| `vpe16` | 仮想 64、2048 | `m2` のユニット（別々） | 811 | 500 | 0 | 280（行列の語） | 31 |
| `m3` | 仮想 64、2048 | `m2` のユニットを `mn_ux` で | 811 | 500 | 0 | 280（行列の語） | 31 |

`vpe1` の 13 本の不一致は、Rust Sim の `fvfma`（y に `e`）の 1 ULP の誤りが、縮小トポロジの正解に出たものである。RTL は公式と同じ値を出す（[divergences.md](../divergences.md) の 27、[WP-34](../../mncore/status/WP-34.md)）。

資源と周波数の表、ユニットごとの検証の数字は、英語版の [Results](../../README.md#results) にある。

## 必要なもの

- **ボード**: Sipeed Tang Nano 20K（GW2AR-LV18QN88C8/I7、family GW2A-18C）を USB でつなぐ。UART はボード上の BL616（FTDI 互換、VID:PID 0403:6010）を通る。
- **FPGA ツール**: [OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build)（yosys、nextpnr-himbaechel、gowin_pack、openFPGALoader、iverilog、verilator）。Windows 11 で 2026-11-23 版を使って開発した。速い回帰には WSL の Linux 版の Verilator を使う（[tools.md](tools.md)）。
- **Python**: 3.13 で開発した。パッケージは [`mncore/requirements.txt`](../../mncore/requirements.txt)（`pyyaml`、`pyserial`）。
- **Rust**（`cargo`）: Rust Sim をリンクする正解の出力器（`mncore/golden_rs`、`mncore/sim/regress/topo_rs`）と、ベクタの生成器（`mncore/vecgen`）に使う。
- **公式ツール**: `assemble3` と `gpfn3_package_main`（2024 年配布版、judge v20240826）。
  - **このリポジトリには含まれず、再配布もしない。** MN-Core Challenge の配布物から入手する（[wogikaze/mncore](https://github.com/wogikaze/mncore) の `setup_judge.sh` が取ってくる）。
  - 使うのは WSL（Ubuntu）の中だけで、正解の結果を作ることと、`.vsm` を `.asm` の入力にアセンブルすることにだけ使う。ビットストリームの作成と書き込み、`.asm` の実機での実行、コミット済みのデモ（`--no-official`）には要らない。
  - スクリプトは環境変数 `MNCORE_EMUENV`、なければ WSL の `~/mncore/judge/judge-py/mncore2_emuenv`（またはその 1 段下）を探す（[tools.md](tools.md)）。
- **submodule**: `third_party/mncore`（[wogikaze/mncore](https://github.com/wogikaze/mncore)、ブランチ `topo-param`）。Rust Sim（`viz/core`）、SDM の本文（`docs/mncore_llm`）、プログラムのコーパスがある。

## 試し方

リポジトリの直下で実行する。スクリプトは Python で、makefile はない。マシンごとの設定（ボードのロック、WSL の配布名、公式ツールの場所、Verilator）は既定値のある環境変数で、[tools.md](tools.md) にまとめた。

```sh
git clone --recursive https://github.com/wogikaze/mncore-fpga
cd mncore-fpga                  # 既にあるなら: git submodule update --init third_party/mncore
python -m pip install -r mncore/requirements.txt
```

**シミュレーションだけ**（ボードも公式ツールも要らない。期待値はコミット済みの台本に入っている）:

```sh
python mncore/tools/simrun.py core             # 1 PE、直接試験
python mncore/tools/simrun.py ux               # M3 の共有の演算器 mn_ux
python mncore/tools/simrun.py ux_m64 --sim verilator   # 共有の演算器での 64 仮想 PE（WSL の Verilator）
```

**M3 を作って書き込む。** `--program` は FPGA の SRAM にだけ書く（電源を切ると消える。Flash には書かない）。配置配線は 1 回 15〜120 分かかる（[WP-41](../../mncore/status/WP-41.md)）。

```sh
python mncore/fpga/top_m3/build.py --program     # yosys、nextpnr、gowin_pack、openFPGALoader -b tangnano20k
python mncore/fpga/top_m3/build.py --fs mncore/fpga/top_m3/build/<tag>/top_m3.fs   # 作ってあるものを書き込む
python mncore/tools/host/mnhost.py info          # デザイン 0x07、トポロジ 1/1/1/16/4、LM 2048、ユニット
```

**M3 でプログラムを動かす。** 先に正解（WSL の公式エミュレータ、縮小トポロジの Rust Sim、M3 の RTL シミュレーション）を作り、同じ `.asm` を実機で実行して比べる:

```sh
python mncore/sim/regress/run.py --vpe 16 --define TB_UX=3 --list mncore/fpga/top_m3/list_m2.txt
python mncore/fpga/top_m3/hwrun.py --list mncore/fpga/top_m3/list_m2.txt --no-lock-check
python mncore/fpga/top_m3/hwrun.py problems/challenge/20.fizzbuzz/answer.vsm --no-lock-check   # FizzBuzz
```

**デモ**（WP41）。要るビットストリームを `mnrun` で決め、なければ作り、実機で実行して、公式エミュレータの結果と並べて表示する:

```sh
python mncore/demo/hello.py                      # "Hello, world!"（ビットストリーム MAU と M2aR）
python mncore/demo/fizzbuzz.py                   # 4 PE で 1〜32 の FizzBuzz（L1MAU）
python mncore/demo/fizzbuzz.py --program int     # 64 PE で 1〜512 の FizzBuzz（V64）
python mncore/demo/hello.py --no-official        # WSL なし: コミットした機械語と記録した結果
```

詳しくは [`mncore/demo/README.md`](../../mncore/demo/README.md)。

**複数のビットストリームにまたがるプログラム**（WP38）: `python mncore/tools/host/mnrun.py --no-lock-check plan X.asm` で区間を表示し、`... run X.asm -o X.ndmp` で実行する。`.asm` は `python mncore/tools/golden/run_official.py X.vsm` が作るエミュレータへの入力全体。2 つのダンプは `mncore/tools/golden/ndiff.py` で比べる。

**回帰**（全構成の RTL シミュレーション）:

```sh
python mncore/sim/regress/all.py --quick         # 8 構成の代表 154 本、約 1.5 分
python mncore/sim/regress/all.py                 # 全 3,005 本、約 15 分
python mncore/sim/regress/conformance.py --check # docs/conformance.md が表と合っているか
```

`all.py` は、`mncore/sim/regress/build/`（git 管理外）にキャッシュした公式と Rust の結果と比べる。新しく clone した直後はキャッシュがない。そのとき `all.py` は、ない本を一覧にし、作り方（`python mncore/sim/regress/run.py <構成の引数> --official-only`。WSL の公式ツールと `cargo` が要る）を表示して、終了コード 3 で止まる。全本を不合格として数えることはしない。

注意:

- 実機を使うスクリプトは、1 台のボードを複数の作業で分け合うためにロックを取る: メインのチェックアウトの `mncore/.board.lock`、または環境変数 `NANO20K_BOARD_LOCK` のファイル。確かめないときは `--no-lock-check` を付ける。
- COM ポートに Ctrl-X や Ctrl-C を単独で送らない。BL616 が自分のシェルに入り、FPGA からの出力を中継しなくなる。
  - `python mncore/tools/host/mnhost.py bridge reboot` で戻る。
  - この再起動で FPGA は Flash の内容で読み直されるので、ビットストリームを書き込み直す（[WP-04](../../mncore/status/WP-04.md)、[`mncore/rtl/board/PROTOCOL.md`](../../mncore/rtl/board/PROTOCOL.md)）。
- Windows で `core.autocrlf=true` だと、submodule の `.vsm` が CRLF で展開され、`assemble3` が受け付けない。スクリプトは CR を除いてから渡す。

## ディレクトリ

| パス | 内容 |
| --- | --- |
| `mncore/spec/isa/` | `j` 語と `m` 語の欄の定義（`j_flat.yaml`、`m.yaml`）と、未確定の点（`UNKNOWN.md`） |
| `mncore/rtl/` | Verilog-2005 の RTL。`board`（UART、ホストのプロトコル）、`dec`（生成したデコーダ）、`alu`、`fpu`（共有の演算器 `mn_ux` と、そのマイクロコードの `fpu/ux/` を含む）、`pe`、`mab`、`vpe`（仮想 PE）、`core`、`l1bm`、`l2bm`、`mv`、`sdram`、`top` |
| `mncore/fpga/` | ボードのデザイン（`top_1pe`、`top_mab`、`top_m2`、`multi`、`top_vpe`、`top_m3`）、試験用のデザイン、RAM / DSP のレシピ、配置配線と実機のログ |
| `mncore/sim/` | テストベンチ（`tb/<unit>/`）、固定のテストベクタ、コーパスの回帰（`regress/`。`all.py`、`conformance.py`）、Verilator のバックエンド（`verilator/`） |
| `mncore/tools/` | `simrun.py`（シミュレーション、lint、合成）、`sitepaths.py`（マシンごとの設定）、`scrub_paths.py`（ログからマシンのパスを除く）、`mnisa`（Python のデコーダ）、`golden`（正解の実行とダンプの比較）、`host/`（ホストツール `mnhost.py`、切り替えの `mnrun.py` / `mnplan.py`） |
| `mncore/demo/` | hello_world と FizzBuzz のデモ |
| `mncore/vecgen/`、`mncore/golden_rs/` | Rust。テストベクタの生成器と正解の出力器（submodule の Rust Sim を使う） |
| `mncore/status/` | 各作業パッケージの報告書。上の数字の出典 |
| `mncore/*.md`、`mncore/wp/` | 計画、工程表、共通契約、作業パッケージの指示書 |
| `docs/` | この文書群（`docs/ja/` は日本語版） |

## ライセンスと謝辞

このリポジトリのコードと文書は MIT ライセンス（[LICENSE](../../LICENSE)）。submodule の `third_party/mncore` は別のリポジトリである。

次のものを土台にしている。

- Preferred Networks: MN-Core 2、そのソフトウェア開発者マニュアル（SDM）、MN-Core Challenge の配布物に含まれる公式のアセンブラとエミュレータ。
  - ここでのすべての結果は、このエミュレータを最終的な正解としている。
  - バイナリは再配布しない。
- [wogikaze/mncore](https://github.com/wogikaze/mncore): Rust の基準シミュレータ（`viz/core`）、SDM の本文（`docs/mncore_llm`）、プログラムのコーパス。
- Scrapbox [mncore/機械語](https://scrapbox.io/mncore/機械語): 機械語の欄の配置の観測。
- [nand2mario/sdram-tang-nano-20k](https://github.com/nand2mario/sdram-tang-nano-20k)（Apache-2.0）: 内蔵 SDRAM の構成、ポート名、クロックの位相の参考にした。コードは取り込んでいない（[`mncore/rtl/sdram/README.md`](../../mncore/rtl/sdram/README.md)）。
- [YosysHQ/apicula](https://github.com/YosysHQ/apicula)（MIT）: GW2AR-18 の SDRAM の端子の一覧と、rPLL / IOB の設定の参考にした。
- YosysHQ の OSS CAD Suite: FPGA の流れ全体に使った。
- [sipeed/TangNano-20K-example](https://github.com/sipeed/TangNano-20K-example): UART のピン割り当て（[`mncore/fpga/board_test/README.md`](../../mncore/fpga/board_test/README.md)）。
- Gowin のデータシートとユーザーガイド（DS226、DS102、UG285、UG286、UG287）と、Sipeed の Tang Nano 20K の wiki: デバイスの資源（[`mncore/07-device-budget.md`](../../mncore/07-device-budget.md)）。
