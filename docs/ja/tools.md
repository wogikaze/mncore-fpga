# ツールとマシンごとの設定

スクリプトがマシンに求めるものと、それを変える環境変数。English: [../tools.md](../tools.md)

スクリプトは開発に使ったマシンの絶対パスを持たない。パスは、リポジトリ自身の位置、Windows の標準の変数（`LOCALAPPDATA`、`USERPROFILE`）、下の環境変数（どれも既定値あり）から決める。既定値は [`mncore/tools/sitepaths.py`](../../mncore/tools/sitepaths.py) にある。`python mncore/tools/sitepaths.py` で、このマシンでの値を表示する。

## FPGA ツール（OSS CAD Suite、Windows）

Windows x64 版の [OSS CAD Suite（2026-11-23 版）](https://github.com/YosysHQ/oss-cad-suite-build/releases/tag/2026-11-23)を `%LOCALAPPDATA%\Programs\oss-cad-suite` に展開して開発した（PowerShell では `$env:LOCALAPPDATA\Programs\oss-cad-suite`）。

| ツール | バージョン | インストール先からの相対パス |
| --- | --- | --- |
| Yosys | `0.71+77` | `bin\yosys.exe` |
| nextpnr-himbaechel | `0.11.1-121-g15b77f5f` | `bin\nextpnr-himbaechel.exe` |
| openFPGALoader | `1.2.0` | `bin\openFPGALoader.exe` |
| gowin_pack | 同梱 | `bin\gowin_pack.exe` |
| iverilog、verilator_bin | 同梱 | `bin\` |

- ユーザーの `PATH` に `oss-cad-suite\bin` と `oss-cad-suite\lib` を登録する。登録より前に開いたシェルからは見えない。そのとき `mncore/tools/simrun.py`、各 `build.py`、`mnrun.py` は `%LOCALAPPDATA%\Programs\oss-cad-suite\bin` を自分で足す。ほかの場所に入れたときは `PATH` に入れておく。
- 登録より前に開いた PowerShell では: `$env:PATH = "$env:LOCALAPPDATA\Programs\oss-cad-suite\bin;$env:LOCALAPPDATA\Programs\oss-cad-suite\lib;$env:PATH"`。
- `OPENFPGALOADER_SOJ_DIR` はインストール先の `share\openFPGALoader` を指す。
- ボードの JTAG の USB ドライバーは Zadig 2.9 で設定した。
- `.vscode/settings.json` は、`${env:LOCALAPPDATA}\Programs\oss-cad-suite\environment.bat` を実行する端末のプロファイルを足す。
- コミット済みの配置配線のログ（`mncore/fpga/*/logs/nextpnr_*.log`）では、インストール先を `<oss-cad-suite>` と書いている。新しいログをコミットする前に `python mncore/tools/scrub_paths.py <ログ>` を実行する。このマシンのパスの先頭（OSS CAD Suite のインストール先、リポジトリ、ユーザーのフォルダ）を `<oss-cad-suite>`、`<repo>`、`<home>` に置き換え、ほかは変えない。`--check` は報告だけ。

## Verilator（WSL の中で。WP43）

Windows には C++ コンパイラがないので、回帰は Verilator を **WSL の Ubuntu** で動かす（`mncore/sim/verilator/vl.py` が `wsl -d <配布名> -- ...` で呼ぶ）。Linux では WSL を通さずに同じコードで動く。

- 使うのは **OSS CAD Suite の Linux 版**（同じ 2026-11-23 版、Verilator `5.055 devel rev v5.054-356-ga53cbcd6f`）。sudo は要らない。
- Ubuntu 24.04 の `verilator` パッケージ（5.020）は古い。`mn_vpe.v` の `/*verilator lint_off PROCASSINIT*/` を知らず、エラーで止まる。`vl.py` は 5.030 より古い版を使わない。
- C++ のコンパイルには配布の `g++`（13.3）と `make` を使う。`ccache` があれば使う。

WSL の中での展開のしかた（約 750 MB のダウンロード、展開後 約 2.5 GB）:

```bash
mkdir -p ~/opt/dl && cd ~/opt/dl
curl -L -o oss-cad-suite-linux-x64-20261123.tgz \
  https://github.com/YosysHQ/oss-cad-suite-build/releases/download/2026-11-23/oss-cad-suite-linux-x64-20261123.tgz
mkdir -p ~/opt/oss-cad-suite-20261123
tar xzf oss-cad-suite-linux-x64-20261123.tgz -C ~/opt/oss-cad-suite-20261123
~/opt/oss-cad-suite-20261123/oss-cad-suite/bin/verilator --version
```

- `vl.py` は `~/opt/oss-cad-suite*/oss-cad-suite/bin/verilator` のうち最も新しいものを使う。別の場所なら、Windows 側の `NANO20K_VERILATOR` に Linux のパスを入れる。
- WSL の `PATH` には Windows のディレクトリ（WSL のマウント点の下のドライブ）が入っていて、Windows 版の `verilator` も見える。`vl.py` はこれを使わない（探すのも遅い）。
- 確認: `python mncore/sim/verilator/vl.py check`（Verilator、g++、ccache、コア数を出す）。
- ビルドは Linux 側の `$HOME/.cache/nano20k/verilator/<鍵>/Vtb` に残る。鍵は Verilator の版、フラグ、define、全ソースの中身のハッシュ。古いものは消してよい（1 つ約 1 MB）。

使い方は [`mncore/sim/regress/README.md`](../../mncore/sim/regress/README.md)。

## 公式ツール（WSL）

`assemble3` と `gpfn3_package_main`（2024 年の MN-Core Challenge の配布物、judge v20240826）は **このリポジトリに含まれず、コミットも再配布もしない**（契約 §9）。x86-64 の Linux のバイナリで、スクリプトは WSL の中で呼び出すだけ。正解の結果と `.asm` の入力を作るのに使う。ビットストリームの作成と書き込み、`simrun.py`、キャッシュのある `all.py`、`--no-official` のデモには要らない。

探す場所（2 つのバイナリがあるディレクトリ。WSL から見たパス）:

1. `MNCORE_EMUENV` があればそれ。古い名前の `MNCORE_EMU_DIR_WSL`（golden のツール）と `MNCORE_EMU_DIR`（vecgen）も読む。先頭の `~` は WSL のホーム。
2. WSL の `$HOME/mncore/judge/judge-py/mncore2_emuenv`。
3. WSL の `$HOME/*/mncore/judge/judge-py/mncore2_emuenv`（ホームの 1 段下。名前の順で最初のもの）。

2 と 3 は、[wogikaze/mncore](https://github.com/wogikaze/mncore) を WSL のホーム（またはその下のディレクトリ）に clone して、`bash setup_judge.sh`（judge を `judge/` に取ってきて展開する）を実行したときの場所。ほかの場所なら `MNCORE_EMUENV` を設定する:

- WSL の中（スクリプトを手で動かすとき）: `export MNCORE_EMUENV=/path/to/mncore2_emuenv`。
- Windows（Python のツールが WSL のコマンドに渡す）: `setx MNCORE_EMUENV /path/to/mncore2_emuenv`。ほかの WSL のコマンドにも見せるなら、`WSLENV` にも `MNCORE_EMUENV` を足す。

WSL で動くスクリプト（`mncore/tools/golden/wsl_official.sh`、`mncore/sim/tb/*/emu_batch.sh`、`mncore/sim/tb/mat/emu_asm_batch.sh`、`mncore/tools/mnisa/assemble_corpus.sh`、`mncore/tools/probe_bits.sh`、`mncore/vecgen/scripts/run_official.sh`）も同じ順に探す。`assemble_corpus.sh` と `probe_bits.sh` は、`assemble3` のバイナリそのもののパス `ASSEMBLE3` も受け付ける。

Windows で `core.autocrlf=true` だと、submodule の `.vsm` が CRLF で展開され、`assemble3` が受け付けない。スクリプトは CR を除いてから渡す。

## Rust

`cargo` で、submodule の Rust Sim をリンクする正解の出力器 `mncore/golden_rs`（`golden_dump`）、`mncore/sim/regress/topo_rs`（`topo_dump`）と、`mncore/vecgen` を作る。Windows では、`%USERPROFILE%\.cargo\bin\cargo.exe` があればそれを、なければ `PATH` の `cargo` を使う。

## 環境変数

スクリプトを起動する側（Windows か Linux）で設定する。上に書いた開発の環境では、どれも設定しなくてよい。

| 変数 | 既定値 | 使うもの |
| --- | --- | --- |
| `NANO20K_BOARD_LOCK` | メインのチェックアウトの `mncore/.board.lock`（git の worktree からは、その元のチェックアウトのもの） | 契約 §9 のボードのロック: `mncore/fpga/*/hwrun.py`、`hello_hw.py`、`hwspeed.py`、`sdram_test/run_test.py`、`mncore/tools/host/mnrun.py`、`mncore/demo/*.py`。ロックの有無を確かめるだけのスクリプトは `--no-lock-check` で省ける |
| `MNCORE_EMUENV` | 上の探索（古い名前 `MNCORE_EMU_DIR_WSL`、`MNCORE_EMU_DIR`） | 公式ツールの呼び出しのすべて |
| `ASSEMBLE3` | `$MNCORE_EMUENV/assemble3` か上の探索 | `mncore/tools/mnisa/assemble_corpus.sh`、`mncore/tools/probe_bits.sh`（Linux 側） |
| `NANO20K_WSL_DISTRO` | `Ubuntu`（古い名前 `MNCORE_WSL_DISTRO`、`MNISA_WSL_DISTRO`。vecgen は `VECGEN_WSL_DISTRO`） | WSL の呼び出しのすべて |
| `NANO20K_WSL_MOUNT` | `wsl -- wslpath -u C:/` に 1 回だけ聞く（ふつうは `/mnt/`） | Windows のパスから WSL のパスへの変換 |
| `NANO20K_GOLDEN_DUMP` | このチェックアウトの `mncore/golden_rs/target/release/golden_dump(.exe)` | `mncore/tools/golden`、`mncore/sim/tb/mv/rust_check.py` |
| `NANO20K_VERILATOR` | 最も新しい `~/opt/oss-cad-suite*/oss-cad-suite/bin/verilator`、なければ Linux の `PATH` の `verilator` | `mncore/sim/verilator/vl.py` |
| `NANO20K_VL_CACHE` | `$HOME/.cache/nano20k/verilator`（Linux 側） | `vl.py` |
| `NANO20K_VL_OPT` | `-O2`（モデルの C++ の最適化。キャッシュの鍵に入る） | `vl.py` |
| `NANO20K_VL_JOBS` | Linux 側のコア数 | `vl.py`（1 回のビルドの並列数） |
| `NANO20K_VL_CCACHE` | ccache があれば使う。`0` で使わない | `vl.py` |
| `NANO20K_VL_PLUSARGS` | なし（例: `+verilator+rand+reset+2 +verilator+seed+7`） | `vl.py`（毎回の実行） |
| `MNHOST_PORT`、`MNHOST_BAUD` | `auto`（BL616 のポート）、`1000000` | `mncore/tools/host/mnhost.py` |
| `VECGEN_JOBS` | `8` | `mncore/vecgen/scripts/run_official.sh` |
| `LOCALAPPDATA`（Windows） | Windows が設定する | `PATH` にないときに OSS CAD Suite を探す場所 |
| `USERPROFILE`（Windows） | Windows が設定する | `cargo.exe` を探す場所 |

## 回帰のキャッシュ

`mncore/sim/regress/all.py` と `run.py --skip-official --skip-rust` は、`mncore/sim/regress/build/<構成>/<本>/`（git 管理外）にキャッシュした公式と縮小トポロジの Rust の結果と RTL を比べる。新しく clone した直後はキャッシュがない。そのとき `all.py` は、ない本を一覧にし、作り方のコマンドを表示して、シミュレーションの前に終了コード 3 で止まる。構成ごとに 1 回、`python mncore/sim/regress/run.py <構成の引数> --official-only`（WSL の公式ツールと `cargo` が要る）で作るか、キャッシュのあるチェックアウトから `build/` を写す。
