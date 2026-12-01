# 06. 共通契約（並列作業のための取り決め）

すべての WP（作業パッケージ）は、この文書と、リポジトリ直下の `CLAUDE.md` に従う。
**変更できるのは統括（lead）だけ。** 変更が必要な WP は、報告書の「契約変更の要望」欄に書く。

## 1. 正解の優先順位

1. **公式エミュレータ `gpfn3_package_main`**（judge 同梱の v20240826）。これが最終的な正解。
2. `third_party/mncore/viz/core` の Rust Sim。ユニット単位のベクタと縮小トポロジの正解はここから作る。
   - WP02 の全件比較（959 本）では両方が通った 809 本のうち 801 本が一致した。
   - MV の n128 転送の食い違い（viz/core `2b9e595` で混入）は WP06 が `topo-param` ブランチの `5f0ceb1` で修正した。submodule はこのコミットを指す。これ以降は 146 件すべてで公式と一致する（lead が該当 12 本を再確認）。
   - 間接参照（`$di`）は WP33 が公式と照合した。nd を付けた形は Rust Sim とも一致する。
     - nd を省略した形だけ食い違う。公式は `16×(DAR[M]+i)`、Rust は `16×DAR[(M+i) mod 1024]`。RTL は公式に合わせる。
   - PE の記憶で Rust Sim と公式が食い違う点が 3 つある（WP14）。RTL は公式に合わせる。Sim の修正は後で行う。
     - T に長語マスクがかかり、そのサイクルの 4 フラグがすべて 0 のとき、公式は何も書かない。
     - `$mb` / `$lmb` にマスクがかかったとき、公式は 12bit が入っている半語のフラグだけで書くかを決める（`$mb` は f[2]、`$lmb` は f[0]）。
     - 同じステップで `$omr` に書いて `$imr` として使うと、公式は書く前の値を使う。
   - L1BM まわりの Rust Sim と公式の食い違い（WP31）: `fmaxr` / `fminr` の丸め、`fmax $..e` で拡張した値の特殊値、転送のない語のあいだの `$lbi` の保持、折り返しの読み出しだけの語による `$lbi` の上書き。SDM 3.6.8.20 の擬似コードはずらしの符号が逆。
   - L2BM まわりの Rust Sim と公式の食い違い（WP32）:
     - 連続する `l2bmdars` では、公式は最初の語の DAR アドレスと L2B を保つ。Rust は毎回設定し直す。
     - 語の中の L1BM への書き込みの順序は、公式ではサイクルごとに PE 側、L2BM 側の順。Rust は .vsm に書いた順。
   - 行列まわりの Rust Sim と公式の食い違い（WP36）。詳細は `mncore/status/WP-36.md`。
     - h の加数の格子: 公式は Ep − 26、Sim は Ep − 16。
     - 積を捨てる規則（h 30、d 57）が Sim にない。
     - ?mwrite の e で、公式は −0 の符号を残す。
     - h の 2 行書き込みの奇数行: 公式は偶数に切り捨てる。
     - h の拡張表現の積: 公式はシフトして丸める。
   - Rust Sim の誤り（MAU の演算。WP34 が縮小トポロジの回帰で見つけ、WP42b が全チップの `golden_dump` でも同じことを確かめた）: y に `e` を付けた `fvfma` で 1 ULP ずれる（公式は RTL と同じ）。FizzBuzz 系 13 本の差はこれによる。`docs/divergences.md` の 27 番。
   - `$lbf` の暗黙の更新: 公式は L1BM の欄がない語でも `$lbf` を更新するが、RTL は合わせない。assemble3 はその後の `$lbf` の読み出しを拒否するため、アセンブルしたプログラムでは結果に差が出ない（lead の判断）。
   - `$mreadf` は、公式では nop / noforward 以外の全ステップで更新される（WP20）。Rust Sim は ?mread のないステップで 0 にする。
   - ユニット単位の演算では食い違いが 4 種ある（§5、WP03）。
   - PDM は比較から外す。公式の `d get $p` は PDM ではなく DRAM の内容を出すため。
3. SDM（`third_party/mncore/docs/mncore_llm`）、Scrapbox [mncore/機械語](https://scrapbox.io/mncore/機械語)。
   - Scrapbox には観測にもとづくフィールドの意味が書いてある。

1 と 2 が食い違ったら作業を止め、報告書に書く。勝手にどちらかに合わせない。

## 2. 入力形式

- FPGA が受け取る機械語は **flat 形式で、パック前のもの**とする。
  `assemble3 --instruction-mode flat --disable-packer` の出力で、`j`（426bit）、`m`（82bit）、`d`（デバッグ）の行からなる。
  auto_stride（`i` 292bit）と q 形式は対象外。
- 基準のアセンブラは WSL にある公式の `assemble3`（2024 年配布版）。場所は `MNCORE_EMUENV` で指定し、なければ WSL のホームを探す（`mncore/tools/sitepaths.py`、`docs/tools.md`）。開発のマシンでの場所は `CLAUDE.md` にある。
  SDK 0.9 版とは L1BM の欄（187..194）が異なる（Scrapbox 参照）。
- **フィールドの定義は `mncore/spec/isa/j_flat.yaml` と `m.yaml`（WP01 で確定）。**
  - `assemble3 --print-csv` の値の列を順に連結すると `j`/`m` 語と一致する。
  - ただし **CSV ヘッダの列名は auto_stride の並びなので、flat の列名には使えない**。列名は j_flat.yaml の `csv_col` で引く。
- assemble3 の出力に出る `r` 行（.vsm のデータ行をそのまま出したもの）は、`mnhost` が空間 9（DRAM）への `WR_MEM` に変換する。FPGA は解釈しない。
- `l1bm_isel` = 111 の値は `$lbf`（WP37 が公式で確認。WP31 の「値は 0」は誤りだった）。
- submodule の .vsm は `core.autocrlf=true` だと CRLF でチェックアウトされ、assemble3 が失敗する。assemble3 に渡す前に CR を除く。

### ビット番号

- 文字列の左端を pos 0 とする（Scrapbox と同じ）。
- Verilog では `input [425:0] jw` とし、**`jw[425-pos]` が pos に対応する**（MSB-first）。MV 語は `[81:0]`。
- フィールド名は j_flat.yaml の `name`（CSV 名の `.` と `/` を `_` に置き換えたもの）。例: `pe.aluc.aluop` → `pe_aluc_aluop`。
  - flat の L1BM 187..190 / 191..194 は 2 欄に分かれ、`l1bm_mabadr` と `l1bm_opcode` とする。
- cycle1〜3 のアドレス欄には `_c1` / `_c2` / `_c3` を付ける（`spec/isa/` が正）。
- 先頭 2bit（ll）: `01` 通常、`11` noforward（書くがフォワーディングを更新しない）、`00` nop、`10` は停止 → FPGA は `E_DECODE`。
- ll=00 の語でも wd（wait）は有効（WP20 が公式で確認）。発行していないタグを待つと、後の語は実行されない。
- 予約欄 `rsv_162` / `rsv_164` が 0 以外なら `E_UNSUPPORTED <field>`。`<field>` は yaml の欄番号（デコーダの `err_field`）で符号化する。
- m 語の欄の Verilog 上の名前には `mv_` を付ける（`priority` が SystemVerilog の予約語のため）。
- デコーダは `mncore/tools/gen_dec.py` が yaml から生成する（`mncore/rtl/dec/`）。手で編集しない。
- imm の語では LM0 欄は即値なので、`pe_lm0_write` を LM0 書き込みとして解釈しない。

## 3. 縮小トポロジ

| パラメータ | 既定（初期） | 意味 |
| --- | --- | --- |
| `N_L2B` | 1 | L2B の数 |
| `N_L1B` | 1 | L2B あたりの L1B の数 |
| `N_MAB` | 1（P3 から 16） | L1B あたりの MAB の数 |
| `N_PE` | 4 で固定 | MAB あたりの PE の数（初期の RTL は PE 0 だけを持つ「1 PE モード」） |
| `LM_DEPTH` | 256 長語（1 PE モードでは 512 可。BSRAM の費用は同じ） | LM0/LM1 の容量。実機は 2048 |
| `GRF_DEPTH` | 256 長語 | GRF0/GRF1 の容量（実機と同じ） |
| `L1BM_DEPTH` / `L2BM_DEPTH` | 1024 / 2048 長語 | 実機は 8192 / 32768（WP07 の予算により L2BM を 4096 → 2048 に変更） |

- 実装する PE は、チップ上の座標 `n0 c0 b0 m0 p0` から順に割り当てる。
  `$peid` / `$l1bid` / `$l2bid` / `$mabid` / `$subpeid` は**実チップでの値**を返す。
- 縮小した容量の外にアクセスしたら、**トラップ**（ステータスコード `E_RANGE` と語番号）を出して停止する。黙って折り返してはいけない。
  - **実際に行うアクセスだけを検査する。** assemble3 は使わないアドレス欄にも値を置くので、欄の値だけで判定しない。
  - 語番号は 0 始まりの命令語番号。STATUS の info では命令メモリのエントリ番号になる。アドレスは折り返しの後で比べる。
  - マスクで止まる書き込みの検査は、`mn_pe_core` が検査用に imr=0 の語を LSU に渡す今の方式でよい（WP20）。LSU の内部を変えるときはこの前提を保つ。
  - 書き込みマスクで止まる書き込みも検査する。検査するのは存在するユニットだけ。
  - PE メモリの E_RANGE は実行前に検査するので、E_UNSUPPORTED より先に報告する。
- 存在しないユニットの扱い:
  - そこへの転送は捨てる。
  - そこから受け取る結合・縮約の入力は値ゼロとする。ただし `l2bmr` の集合の外は単位元とする。
  - L1BM の結合では、存在しない MAB の位置には 0 を書く。
  - **複製規則（`REPLICA=1`、WP37）:** 存在しない MAB / L1B を実装したユニットの複製とみなし、縮約・結合の入力は実装したユニットの値を繰り返す。
    - 全ユニットが同じデータを持つ SPMD 的なプログラムでは、4096 PE の公式と一致する。hello_world は "Hello, world!" を出す。
    - 正解は公式の切り出し。既定はゼロ規則で、その正解は縮小トポロジの Rust Sim（`mncore/sim/regress` の `topo_rs`）。
  - 4 PE（時分割）では、どれかの PE が範囲外なら、どの PE も書く前に E_RANGE で止まる。
  - PDM / DRAM は SDRAM に置く（WP33）。
    - DRAM: 0x00000〜0x7FFFF（`DRAM_DEPTH` = 2^19 長語）。
    - PDM: 0x80000〜0x9FFFF（`PDM_DEPTH` = 2^17 長語）。
    - 0xA0000〜0xFFFFF は仮想 PE の領域（WP34）。GRF 0xA0000、文脈 0xA8000、LM 0xC0000。
  - **仮想 PE の構成（WP34）** では N_MAB=16（64 PE）、LM_DEPTH=2048 を使える。実装したどの PE が範囲外でも、どの PE も書く前に E_RANGE で止まる。
    - チップの大きさでの折り返し: L2BM 2^15、PDM 2^19、DRAM 2^29。L2BM のアドレスは 64 長語単位。
  - 行列レジスタ（X / Y の 2 面）は MAB ごとに 1 つ持ち、リセットで 0 にする。ホストから読み書きする空間はない。
  - DAR はグループごとに持ち、縮小しない（1024 × 32bit）。N_L2B = 1 では `@.1` は 0 を読む。
  - L2BM の M2 の構成は `N_L1B=1`、`RRN=2`、`DAR=0`（BSRAM 8）。DAR を入れると +3（MV の間接参照に要る。WP33 で判断）。
  - L1BM の E_RANGE の対象は、欄のある語の読み出し（存在する PE の分）と、me=1 の書き込み。
  - グループは L2B を 1 つ以上持つものだけが存在する。容量には `PDM_DEPTH` / `DRAM_DEPTH` もある。
  - 定義の正は `third_party/mncore/viz/core/docs/topology.md`。
- 縮小構成での正解は次の 2 つ。
  - (b) 4096 PE で実行し、実装した PE の範囲だけを比較する。
  - (a) Rust Sim の縮小トポロジ版で実行する: `sim_run --topology <spec> [--compare-full]`。
    - (a) が全構成の切り出しと一致するのは、データの移動が、縮小構成に完全に含まれるユニットの中で閉じる命令列に限る。

## 4. 正規化ダンプ（`.ndmp`）

比較は常にこの形式で行う。

```
# ndmp v1
LM0 n0c0b0m0p0 0x0000 0123456789abcdef
GRF1 n0c0b0m0p3 0x00ff 3ff0000000000000
L1BM n0c0b0 0x0010 0000000000000000
```

- 1 行に 1 長語。列は「空間名 位置 長語アドレス 値（16 桁 hex、小文字）」。
- アドレスは 4 桁。PDM と DRAM だけ 8 桁。
- 追加の空間: `LM0W LM1W GRF0W GRF1W`（単語アクセス）、`OMR`（アドレスはエントリ × 4 + サイクル）。
- T のアドレスは「2 × サイクル + k」。L1BM の `$llb` は長語 a と a + 4 の組として出す。
- 同じ場所への d get が複数回あるときは後勝ち。
- ヘッダ行の後にメタデータ行（`#` 始まり）を置いてよい。細目の正は `mncore/tools/golden/` の実装と `mncore/status/WP-02.md`。
- 空間名は `LM0 LM1 GRF0 GRF1 T L1BM L2BM PDM DRAM` と、必要なら追加する名前。位置の表記は SDM 3.4.3 の d get に合わせる。
- 行を辞書順に並べる。比較ツールは `mncore/tools/golden/ndiff.py`（WP02）。
- 変換器（WP02 が作る）:
  - `norm_gpfn3.py`: 公式の dmp → ndmp
  - Rust Sim → ndmp
  - FPGA や RTL シミュレーションのダンプ → ndmp

## 5. ユニットテスト用ベクタの形式（`.vec`）

```
# vec v1 unit=alu op=iadd dmode=01 cols: a b c flags_in | y flags_out
0000000100000002 0000000300000004 0000000000000000 0 | 0000000400000006 0
```

- 空白区切りの hex。`|` の左が入力、右が期待値。1 行目の `#` に列の定義を書く。
- 生成するのは WP03（`mncore/vecgen`、Rust）。置き場所は `mncore/sim/vectors/<unit>/*.vec`。生成物なので git 管理しない。
- 小さな固定サンプルだけは `mncore/sim/vectors_fixed/` に置いてコミットする（各ファイルから 50 行。全行を公式と照合済み）。
- ヘッダの拡張（機械語の欄、`sdm`、`disputed`、`edge`）と行ごとの制御列は `mncore/vecgen/FORMAT.md` が正。
- **RTL が合わせる相手は公式エミュレータ。** WP03 で見つかった Sim と公式の食い違い 4 種（`r_round`、`ext_mul`、`fvr_flags`、`round_twice`）は公式の挙動を実装する。
  - 食い違う行は `cargo run --release -- all --official-expect` で公式の出力を期待値にする。ヘッダには `disputed=` と `expect=official` が残る。
  - ベクタの作り方: 生成 → `--official-expect` → `--check-official --sample all` → `fixed`（`FORMAT.md`）。
  - `vectors_fixed` は置き換え済みで、全行が公式と一致する。ユニットテストで disputed の行を除外しない。
  - `round_twice` の正しい規則は WP12 が確定した（`mncore/rtl/fpu/SPEC.md` の WP12 節）。
    - 積を捨てる: `Uc - Ep` が T 以上なら積を 0 とする。T は d で 55、f と h で 26。
    - h の加数は `2^(Ep-28)` の格子に揃える。
    - 出力丸めのない形でも Sim と違いが出る。seed 1 以外のベクタでは、印のないファイルで食い違いが出うる。
  - 公式で照合済みの固定サンプルは、`vectors_fixed/` のほかに、各 unit の tb 配下に置いてよい（例: `mncore/sim/tb/fpu_fp/probe/`）。
  - Sim 側の修正は後で行う（viz/core のブランチ）。

### 回帰の回し方（WP43 以降）

- RTL を変えたら `python mncore/sim/regress/all.py --quick` を回す（8 構成の代表 154 本、約 1.5 分）。WP を終える前に `all.py` で全件を回す（8 構成 3,005 本、約 15 分。`--config` で関係する構成だけにしてよい）。
- 既定のシミュレータは Verilator（`--sim auto`）。WSL の `~/opt` に置いた OSS CAD Suite Linux 版を使う（`docs/tools.md`）。Ubuntu の 5.020 は使えない。
- iverilog の経路（`--sim iverilog`）は公開版の標準として残す。テストベンチの Verilator 用の部分は `TB_VERILATOR` で分け、iverilog での動作を変えない。
- 両方の結果（`result`、`steps`、`clocks`、`compared`、`detail`、`cls`）は全本で同じでなければならない。違ったら RTL の X の扱いかテストベンチの問題として報告する。
- unit テストも `simrun.py <unit> --sim verilator` で回せる（iverilog で 10 分を超えるものも 1.5 分以内）。
- 実機の回帰（WP44、M3 = `HASH_MEM` 入り）: `python mncore/fpga/top_m3/hwrun.py --list mncore/fpga/top_m3/list_m2.txt --port COM6`（M2 の 247 本、約 2〜3 分）。`--quick` で各群と分類の代表 15 本（約 10 秒）。`--full-read` は全部を読む（ハッシュを使わない）。
- `all.py` は公式と Rust の結果のキャッシュ（`sim/regress/build/`）を前提にする。ないときは、足りない本の一覧と作り方（`run.py <構成> --official-only`）を出して終了コード 3 で止まる（`run.py --check-cache`）。新しい worktree では、メインのチェックアウトの `build/` を写すか、キャッシュを作ってから回す。
- 構成を足すときは `run.py` の `setup()` に足し、`all.py` の `CONFIGS` と `simexec.COMMITTED` に 1 行ずつ足す。
  - あわせて `conformance.py` の `SIM` にも足す（足さないとスクリプトが止まる）。実機の表は `conformance.HW` に足す。
- 回帰の表（`results*.tsv`）や実機の表を変えたら、`conformance.py --collect`、`conformance.py` の順に実行し、`conformance.py --check` が通る状態でコミットする（`docs/conformance.md` は生成物。手で直さない）。

## 6. RTL の規約

- **Verilog-2005** と `generate` を使う。テストベンチだけ `iverilog -g2012` の範囲で SystemVerilog を使ってよい。
- 1 ファイルに 1 モジュールを書き、ファイル名とモジュール名を同じにする。接頭辞は `mn_`。
  - ボード周りは `brd_`、SDRAM は `sdr_`。
- クロックは `clk`、リセットは同期式で正論理の `rst`。コア部分は単一クロックにする。クロックをまたぐのは `rtl/board` と `rtl/sdram` の中だけ。
- 合格条件（各 WP は提出前に 3 つとも通す）:
  1. `iverilog -g2012 -Wall`（テストベンチを含む）
  2. `verilator_bin --lint-only -Wall`。抑止する警告は、ファイル内の `/* verilator lint_off */` で理由を添えて書く。
  3. `yosys -p "synth_gowin -family gw2a"` がエラーなく終わる。資源の使用量を報告書に書く。
- テストベンチは自己検査にする。最後の行に `PASS` か `FAIL <理由>` を出し、`$finish` で終える。
- 実行方法: `python mncore/tools/simrun.py <unit>`（WP00 が雛形を作る）。
  `mncore/sim/tb/<unit>/files.txt` に RTL とテストベンチの一覧を書く。

### 内部のメモリバス（SDRAM と BSRAM ストアで共通）

```
req_valid, req_ready, req_we, req_addr[22:0] (長語単位), req_wdata[63:0], req_wmask[7:0]
rsp_valid, rsp_rdata[63:0]   // 読み出しの応答はリクエストの順に返す
```

- SDRAM（`mncore/rtl/sdram/`、WP05）: 容量は 2^20 長語。バスは下位 20bit で実行し、超えたアドレスでは `err_addr` を立てる。
  - 上位側（コア、WP34）は、要求を出す前に範囲を検査して E_RANGE で止める。`err_addr` は最後の安全策で、立ったら E_RANGE として扱う。
  - 推奨設定は 99 MHz / CL2（`IDIV_SEL=2, FBDIV_SEL=10, ODIV_SEL=8`）、`PSDA=8`、`cfg_rdx=1`。
  - 配置が大きく変わったら `mncore/fpga/sdram_test` の掃引で位相の窓を確かめ直す。
- 合成は `synth_gowin -nowidelut` を標準とする。既定の設定ではマルチプレクサの多い論理で LUT が 14〜27% 増え、Fmax も上がらないため（WP11）。各 WP の資源報告は両方の値を書いてよい。
- `(* keep_hierarchy *)` は、段がまとめられて Fmax が落ちる箇所に、理由をコメントで添えて付けてよい。
- 整数 ALU（`mn_alu_int`、WP11）の振り分け出力 `cls_bad` は、PE コア（WP20）が `E_UNSUPPORTED` に変換する。
  - 対象は、`r` を dmode ≠ 10 に付けた語と、dmode = 11 の不正な ALU の語など。
  - デコーダ（WP10）はここを判定しない。
- nextpnr の `--vopt *reg_in_iob`（IOB へのレジスタ詰め込み）は使わない。UART が壊れたため（WP05）。

### 資源予算（WP07 で確定。根拠は `mncore/07-device-budget.md`）

| 区分 | BSRAM ブロック数（全 46） | 備考 |
| --- | --- | --- |
| 命令メモリ | 12 | 426bit × 256〜512 語。大きなプログラムは SDRAM から先読みする |
| PE 1 個分の状態（LM0/LM1/GRF0/GRF1） | 8 | 64bit 幅、32bit レーンの 1R1W × 4 面。T（64bit × 8）は SSRAM。1 MAB を BSRAM に置くなら 16 |
| L1BM / L2BM | 4 + 8 | 1024 / 2048 長語 |
| ボード | 0〜2 | |
| 予備 | 残り | 1 PE で計 34/46、1 MAB で 42/46 |

- LUT の実測（WP04〜14）。全体は 20,736。
  - デコーダ約 190、整数 ALU 約 1,900〜2,100、PE の記憶 約 5,500（RAM16SDP4 の分を含む。Fmax 約 62 MHz）。
  - FMA / MAU ベクトル 約 3,800（DSP 8）、FP ALU 約 2,500、ブロックフロート化 約 2,700。
  - ボード（host_if）約 1,900〜3,000、SDRAM 約 1,000。
  - **実機の実測（WP21、27 MHz）**: 1 PE 構成（FPALU=3）で LUT4 15,582（75%）、DFF 62%、BSRAM 23/46、DSP 8、Fmax 48 MHz。
  - **WP35 の後**: 1 PE の全部入り（FPALU=1、MAU=1）は LUT4 71%、44〜47 MHz で、実機で 259/260 が一致。
  - nextpnr の LUT4 は、桁上げ鎖 1 本ごとに約 1.8 サイト多く数える。定数との比較や短い計数器は論理式で書く。
  - 動作は当面 27 MHz なので、Fmax を上げるためだけの桁上げ選択などは入れない。
  - **LUT4 は 75% を目標とする。** 77% と 83% で nextpnr が配置できなかった例がある。
    - 75% を超える版は、配置配線が通って 27 MHz を満たし、実機で動作を確かめたものに限って使ってよい（WP39 の 11-26 の M3 は 79.6% で配置でき、実機で動いた）。最終の構成は 75% 以下を目指す。
  - RAM16SDP4 は CFU を 1 つ使う（LUT 8 個と DFF 6 個の場所）。浅いメモリは深さ 16 にまとめる。
  - **実測（WP20）**: 全部入りのコアだけで LUT 換算 80% になり、配置できない。`FPALU=0` ならコアだけで LUT4 66%、55.8 MHz。削減案 A〜H は `mncore/status/WP-20.md` にある。
  - **単純に足すと LUT が全体の約 100% になる。** WP20 / WP21 は面積の削減を前提にする（共有化、`RND` の省略、加数の位置合わせ窓の縮小、host_if の縮小など）。
- ALU 系ユニットの共通インタフェースは `mn_alu_int` の形（valid/ready、デコード済みの `pe_aluc_*` 欄）。レイテンシは命令によって変わってよい。
- `mn_pe_lsu` / `mn_pe_treg` の `NPE` > 1 では、既存の入力 `subpe` が PE ごとの状態（T、マスクレジスタ、`$mb` / `$nb`）の番号を兼ねる（WP35）。`mn_fp_alu` はこれに `pe_aluc_iselb` を加え、`imm32` を除いたもの。
- MAB をまたぐ ALU 命令（bfn / bfe、msl / msr）は、PE p の値を `x[128*p +: 128]` に並べて受け渡す。
  - msl / msr の結果は {隣の PE の x の MSB 側の長語, 0}、フラグは 0 で、`$aluf` に入る（公式で確認）。
- 1 MAB（4 PE 時分割、WP30）の実測（27 MHz）:
  - 構成 A（FPALU=0、MAU=1）: LUT4 75%、BSRAM 33/46、48 MHz。
  - 構成 B（FPALU=3、BFN=1）: LUT4 71%、49 MHz。
  - 全部入りは yosys の換算で 105% になり、載らない。
  - L1BM と L2BM を足すと、BSRAM は 45/46 の見込み。
- 行列（WP36、`MAT=1`）は LUT 換算 +2,763、BSRAM +3、DSP +1。
  - 行列入りの実機構成（FPALU 0、MAU 0、BFN 1、MAT 1）は LUT4 72%、BSRAM 36/46、43.6 MHz。
  - MAU か FP ALU と同時に載せると、yosys の見積もりで約 75%。
- MV（WP33）は LUT 約 1,100、BSRAM 0。
- **M2（WP37）の実測:**
  - M2a（FPALU 0、MAU 0、BFN 0）: LUT4 72%、BSRAM 43/46、コア 32.9 MHz。動作は 27 MHz。
  - M2a-R（REPLICA）: LUT4 74.7%、27.8 MHz。上限ぎりぎり。
  - MAU 入りの M2 は yosys の換算で 95.6% になり、載らない。
  - SDRAM は統合後 99 MHz に届かず、54 MHz で動かす（WP05 の実機確認済みの設定）。
- **SDRAM は FPGA の構成（ビットストリームの読み込み）の間リフレッシュされず、ビットが化けうる**（WP38: 1 回で 12.6 Mbit 中 3 ビット）。切り替えをまたいで中身を保つには、ホストが退避して書き戻すか、切り替えの前に self refresh に入れる口を足す。
- WP38 の組（M2a 71.8%、M2aR 74.6%、MAU 69.9%、MAUF3 68.6%、L1MAU 74.1%）は、floor / ftoi / fmax / fmin、BFN、MAT を覆っていない。L1BM（縮約あり）+ MAU + FPALU 1 を 1 本に載せるには約 3,000 LUT の削減が要る。
- 乗算器 48 個（18×18 換算）のうち FPU に最大 24 個。FMA 1 個は 9 個が目安。

### RAM と DSP の書き方

- RAM と乗算は `mncore/fpga/recipes/` のレシピ（`mn_ram_1r1w`、`mn_ram_1r1w_be`、`mn_ram_2r1w`、`mn_ram_tdp`、`mn_ram_lut`、`mn_mul_pipe`）を使う。各 unit の `files.txt` からそのパスを参照してよい。
- BSRAM には `no_rw_check` を付ける（レシピが付けている）。
- **バイトイネーブルの挙動に依存しない。** 部分書き込みは 32bit レーンに分けた RAM で行う。
- 各メモリはサイクルあたり読み出しアドレス 1 本で足りる（2R1W は不要）。書き込みの単位は 32bit 語。
- **DSP の前後には必ずレジスタを置く。** nextpnr は DSP を通る経路の遅延を計算しないため。DSP の上限は 275 MHz とみなす。

## 7. ホストとの通信（UART）

- BL616 経由の USB-UART。初期は 1 Mbps、8N1。運用は 2 Mbps を推奨（上限 3 Mbaud。BL616 は実際 3.076M で動くので `SET_BAUD` で合わせる）。
- ピンは `uart_tx` = 69（FPGA → BL616）、`uart_rx` = 70。
- **LED（ユーザーの指示、2026-11-25）:** ボードのデザインでは LED 0 だけを最小の明るさ（デューティ 1/1024）で常時点灯し、ほかの LED は消す。接続と動作の確認だけに使う。見本は `mncore/rtl/top/mn_top_1pe.v` の LED の節。
  - 実機を使う WP は、作業の最後にこの LED の方針に従ったデザインを SRAM に書いておく。
- **確定仕様は `mncore/rtl/board/PROTOCOL.md`（版 1）。** コマンド番号、空間 ID、エラー応答はそちらが正。
- 空間 ID: 0 IMEM、1 LM0、2 LM1、3 GRF0、4 GRF1、5 T、6 L1BM、7 L2BM、8 PDM、9 DRAM、15 TEST、0x10 OMR、0x11 BAR（`$mb` / `$nb`）。
- PE が入力として読むメモリの判定（rd_use）は WP20 の担当。WP14 の `mn_pe_rduse.v` を出発点にし、MAU / L1BM / mwrite の規則を確かめる。
- 位置の符号化: `loc = n<<10 | c<<9 | b<<6 | m<<2 | p`。
- 命令メモリのエントリ: 448bit。`[447:446]` が種類（01 = j、10 = m）、`[425:0]` が jw（m は下位 82bit）。
- BL616 の制約: 読み出しは約 70 KiB/s が上限。未受信の応答を 6300 バイト以下に保つ。PC から Ctrl-X / Ctrl-C を単独で送らない（BL616 のシェルに入り、`mnhost.py bridge reboot` が要る）。
- **FPGA から一方的に送り続けない。** PC が読んでいないのに送り続けると中継が止まる（WP05）。送るのは要求への応答か、PC が定期的に信号を送っている間だけにする。
- `uart_tx` の初期値（リセット中を含む）は 1。
- `bridge reboot` をすると FPGA は Flash の内容で読み直され、SRAM に書いたデザインは消える。再起動の後は書き込み直す。
- フレーム: `0xA5 | cmd u8 | len u16le | payload | crc8`
- コマンド:
  - `PING`、`INFO`（0x02）、`SET_BAUD`（0x09）
  - `WR_IMEM(addr, words)`
  - `WR_MEM(space, loc, addr, data)`
  - `RD_MEM(space, loc, addr, n)`
  - `RUN(start, count)`
  - `STATUS`（停止理由: `OK` / `E_RANGE` / `E_UNSUPPORTED <field>` / `E_DECODE`。`E_DECODE` は ll=10 など）
  - `RESET`
- 詳細は WP04 が `mncore/rtl/board/PROTOCOL.md` に書く。
- RESET で PE の状態を 0 にする（ホスト側での初期化は要らない）。
- STATUS の info の符号化（WP20）:
  - E_UNSUPPORTED は欄番号。bit7 が 1 なら m 語の欄。
  - E_DECODE は 0、0x100|種類、0x200。
  - E_RANGE は命令メモリのエントリ番号。
  - 停止理由 4 = WAIT（info = タグ）: 発行していないタグを待った。公式はそこで止まったまま終わる。
  - 完了が 2 つ以上たまったタグの wait は E_UNSUPPORTED `wd`（91）。公式は異常終了する。
  - 細目の正は `PROTOCOL.md`。
- 命令メモリは 7 レーンを順に書く。
- デザイン ID: 0x02 は `mn_top_1pe`、0x03 は `mn_top_mab`（1 MAB）。
  - 0x04 は `mn_top_m2`（1 MAB + L1BM + L2BM + MV）。RESET で DRAM / PDM も 0 にする。
  - 0x05 は `mn_top_multi`（WP38 のビットストリームの組。`fpga/multi/set.json`）。PDM / DRAM は RESET コマンドでだけ消し、構成（ビットストリームの読み込み）では消さない。
  - 0x07 は `mn_top_m3`（WP39 の M3: 64 PE、LM 2048、L1BM / L2BM / MV、共有の演算器 `mn_ux` で MAU・FP ALU 全命令・bfn・縮約。行列なし）。WP44 から `HASH = 1`（`HASH_MEM` 入り）が既定。nextpnr の LUT4 15,428（74.4%）、コア 36.8 MHz、SDRAM 97.5 MHz。
  - `HASH_MEM`（0x0A、WP44）: `RD_MEM` と同じ要求で、読んだ長語の CRC-64/GO-ISO を返す。`brd_host_if` のパラメータ `HASH` で入れる（既定 0）。入れた設計は INFO が 92 バイトになり、オフセット 88 の能力の欄の bit 0 が立つ。ホストは能力の欄がなければ `RD_MEM` で全部を読む。
  - 要求のまとめ送り（WP44）: 応答を待たずに送る要求は、FPGA の受信 FIFO に収まる量までにする（PROTOCOL.md の (A) の規則）。BL616 のブリッジでは、まれに FPGA → PC のバイトが落ちる（200〜250 本に 1 回ほど）。ホストは CRC か長さで検出し、そのまとまりを 1 つずつ送り直す。
  - 0x08 は `mn_top_m4`（WP47 の M4: M3 + L2BM を SDRAM の 0xB0000〜 に 32,768 長語（WP45 `L2SD`）+ L1BM 2,048（`L1_AW` 11）+ 仮想 PE の行列（WP46 `VMAT`、行列レジスタは SDRAM の 0xA9000〜0xA9FFF）+ SDRAM 制御器をコアの 27 MHz で（クロック 1 本）。nextpnr の LUT4 16,606（80.1%、契約の条件付きの範囲）、BSRAM 44/46、31.7 MHz。INFO のフラグ 0x75）。
  - 0x06 は `mn_top_vpe`（WP34 の仮想 PE）。WP34 が提案した 0x05 は WP38 と重なるため、lead が 0x06 に変えた。WP34 の時点のビットストリームは 0x05 なので、作り直してから使う。
  - 空間 ID 0x12 は `$aluf`、0x13 は `$mauf`（WP34）。
- 複数のビットストリームを要するプログラムの実機実行は `mncore/tools/host/mnrun.py` で行う（区間に分け、状態を引き継ぐ）。実機の回帰は `mnrun.py regress --all`。
  - INFO のフラグ: bit 3..2 = FPALU、bit 4 = MAU、bit 5 = BFN、bit 6 = MAT、bit 7 = REPLICA。設計固有の空間（OMR、BAR）を INFO に載せる方法は未定。今の `mnhost` は「PE の空間があれば OMR もある」とみなす。
- `mnhost.py run` は ndmp を WP02（§4）と同じ単位で出す。単語アクセスは `LM0W` などの行になる。WP04 の「単語アクセスを長語 1 行で出す」は廃止。
- 実機での回帰は `python mncore/fpga/top_1pe/hwrun.py --all --fpalu <n>` で行う。
- 単語の `d get` には dtype が必須。
- `d set` / `d get` はホスト側ツールが `WR_MEM` / `RD_MEM` と `RUN` の分割に変換する。FPGA は `d` 行を解釈しない。

## 8. リポジトリとディレクトリの担当

```
nano20k/                    （git リポジトリ。公開予定）
  CLAUDE.md                 lead
  third_party/mncore/       submodule（wogikaze/mncore）。WP06 だけがブランチで変更する
  mncore/*.md               lead
  mncore/wp/                lead（各 WP の指示書）
  mncore/status/WP-xx.md    各 WP（報告書。自分のファイルだけ）
  mncore/spec/isa/          WP01
  mncore/tools/mnisa/       WP01（Python: decode / encode / CSV 取り込み）
  mncore/tools/golden/      WP02
  mncore/tools/host/        WP04
  mncore/tools/simrun.py    WP00 → 以後は lead
  mncore/vecgen/            WP03（Rust crate）
  mncore/rtl/<area>/        その area を担当する WP（下表）
  mncore/sim/tb/<unit>/     その unit を担当する WP
  mncore/fpga/<design>/     WP04 / WP21 / WP40
```

| rtl/area | 担当 |
| --- | --- |
| board | WP04 |
| sdram | WP05 |
| dec | WP10 |
| alu | WP11 |
| fpu | WP12、WP13 |
| pe | WP14 → WP20 |
| core | WP20 |
| mab | WP30 |
| l1bm | WP31 |
| l2bm | WP32 |
| mv | WP33 |
| vpe | WP34 |
| top | WP21 / WP40 |

## 9. 作業ルール（subagent 向け）

- 各 WP は git worktree で作業し、担当の外のファイルは変更しない。
  他 WP のモジュールが必要なら、**スタブを自分の tb 配下に置く**。
- 公式バイナリ（`assemble3`、`gpfn3_package_main`）とその配布物をコミットしたり再配布したりしない。
  WSL から呼び出すだけにする（`wsl -d Ubuntu -- bash -lc '...'`）。
- **実機（Tang Nano 20K）を使う WP は排他にする。**
  - メインのチェックアウトの `mncore/.board.lock`（`sitepaths.board_lock()`。worktree からも同じファイルになる。`NANO20K_BOARD_LOCK` で変えられる）に、WP 番号と開始時刻を書いてから使う。終わったら消す。
  - ロックが 2 時間以上前のものなら、古いロックとして扱ってよい。
  - ロックがあるときや、`openFPGALoader --detect` で見つからないときは、実機テストを「保留」として報告する。失敗扱いにはしない。
- 作業の最後に、報告書 `mncore/status/WP-xx.md` を次の章立てで書く。
  - 成果物
  - 実行したテストと結果（コマンドと出力の要約）
  - 未解決の点
  - 契約変更の要望
  - 次の WP への申し送り
- 配置配線などのログをコミットする前に `python mncore/tools/scrub_paths.py <ログ>` を通し、マシン固有のパスの先頭を置き換える。
- テストが通らないまま「完了」と書かない。部分的に終わった場合は、その範囲をはっきり書く。
