# コーパスの回帰（`run.py`）

公式エミュレータで実行したコーパスの本を、RTL のテストベンチ `tb_core` で実行し、公式（と縮小トポロジの Rust Sim）の結果と比べる。構成ごとの詳細は `run.py` の先頭の説明にある。ここには回し方と、WP43 で入れた高速化（Verilator、並列、`--quick`）を書く。

## 回し方

公式と Rust の結果は `build/<構成>/<本>/` にキャッシュされる。初回だけ公式ツール（WSL）と Rust のビルドが要る。2 回目からは `--skip-official --skip-rust` でよい（キーが合わないものは初回と同じく作り直す）。

| 構成 | コマンド（`python mncore/sim/regress/run.py ...`） | 本 | 表（コミット済み） |
| --- | --- | ---: | --- |
| 1 PE（WP20） | （引数なし） | 260 | `results.tsv` |
| 4 PE（WP30） | `--pes 4` | 260 | `results_mab.tsv` |
| 行列（WP36） | `--pes 4 --matrix --define TB_MAT=1` | 122 | `results_mat.tsv` |
| M2、ゼロ規則（WP37） | `--m2` | 247 | `results_m2.tsv` |
| M2、複製規則 | `--m2 --define TB_REPLICA=1` | 247 | `results_m2_replica.tsv` |
| 仮想 PE、1 MAB（WP34） | `--vpe 1 --m2` | 247 | `results_vpe1.tsv` |
| 仮想 PE、64 PE | `--vpe 16` | 811 | `results_vpe16.tsv` |

- **全構成をまとめて**: `python mncore/sim/regress/all.py`（上の 7 構成を順に回し、構成ごとの本数・合格・壁時計・CPU 時間・最長の本を表にする）。`--quick` で各構成の代表だけ、`--config pes1,m2` で一部だけ、`--compare DIR` で別の実行の表（`DIR/results_<名前>.tsv`）と比べる。
- **RTL を変えるたび**: `python mncore/sim/regress/all.py --quick`（全構成の代表、ビルドを含めて 2 分以内が目安）。
- **全件**: `python mncore/sim/regress/all.py`（ビルドを含めて 1 構成 10 分以内が目安）。
- 表の比較: `python mncore/sim/regress/cmp_tables.py A.tsv B.tsv`（`result`、`steps`、`clocks`、`compared`、`detail`、`cls` が本ごとに同じかを見る）。

## シミュレータ（`--sim`）

- `--sim auto`（既定）: Verilator が使えれば Verilator、なければ iverilog。
- `--sim verilator`: `mncore/sim/verilator/vl.py`。Windows では WSL の中で動かす。用意のしかたは `docs/tools.md`。
  - `tb_core` を `verilator --binary --timing` でビルドし、ソースと define のハッシュで WSL 側にキャッシュする。RTL を変えたときだけビルドし直す（1 構成 約 50 秒）。
  - ビルドでは `VERILATOR` を消し（`-UVERILATOR`）、ソースは iverilog と同じ枝を通る（RTL の `` `ifdef VERILATOR `` は lint 用の形のため）。テストベンチの Verilator 用の部分は `TB_VERILATOR` で分ける。
  - シミュレーションは、ワーカーごとに 1 本の WSL のプロセス（`vlpool.py`）の中で行う。1 本ごとに WSL を起動しない（1 本あたり約 5 ms）。
- `--sim iverilog`: 従来の iverilog + vvp。Verilator を用意しなくても回せる（公開版の標準）。`--vvp FILE`（変異の RTL など、コンパイル済みの tb_core）は iverilog になる。Verilator のビルド済みの tb_core は `--sim-bin <Linux のパス>`。
- 結果は両方で同じになるようにしてある（下の「一致」）。

## 並列と順序

- `-j` の既定はコア数 − 2（この PC では 20）。プログラムはワーカーのプロセスで実行する（64 PE のプローブの比較は Python の処理が大きく、スレッドでは GIL で詰まる）。
- 長い本から先に投げる。見込みは、同じ構成・同じシミュレータの前回の秒数（`build/<構成>/times<tag>.<sim>.tsv`）、なければコミット済みの表の `clocks`。見込みのない本は最初に投げる。
- `--quick`: コミット済みの表の各群（`groups` の列）と各分類（`cls`、なければ `result`）から、最も短い本を 1 本ずつ選ぶ。

## 一致（Verilator と iverilog）

- 比べる列: `result`、`steps`、`clocks`、`compared`、`detail`、`cls`。WP43 で全 7 構成・全本が同じことを確かめた（`mncore/status/WP-43.md`）。
- `clocks` を合わせるため、`mncore/sim/tb/m2/tb_sdmem.v`（SDRAM の振る舞いモデル）の乱数を、Verilator のときだけ iverilog と同じ列にしている。
  - iverilog の `$random(seed)`（IEEE 1364 の `rtl_dist_uniform`）を Verilog の関数で書いた。Verilator の `$random(seed)` は別の乱数。
  - 同じクロックの 2 つの `always` の呼び出し順を、iverilog と同じにした（iverilog は 2 つのブロックを 1 クロックごとに交互の順で実行する）。
  - iverilog での動作は変えていない（`ifndef VERILATOR` の側は元のまま）。
- Verilator は 2 値で、リセットのないレジスタは 0 から始まる。`NANO20K_VL_PLUSARGS="+verilator+rand+reset+2 +verilator+seed+N"` で乱数の初期値にできる（X に依存しないことの確認）。

## 時間の目安（この PC、22 論理コア）

`mncore/status/WP-43.md` の表を参照。

## ファイル

| パス | 内容 |
| --- | --- |
| `run.py` | 回帰の本体（構成、台本の生成、比較） |
| `simexec.py` | シミュレータの選択とコンパイル（iverilog / Verilator）、並列の実行、長い順、`--quick` の選び方 |
| `all.py` | 全構成の回帰と表 |
| `cmp_tables.py` | 2 つの表の比較 |
| `../verilator/vl.py` | Verilator のビルド（キャッシュ）と実行（WSL / Linux） |
| `../verilator/vlpool.py` | Linux 側でシミュレーションを順に実行するプロセス |
