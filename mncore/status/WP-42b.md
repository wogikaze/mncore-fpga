# WP42b 報告書: 公開の仕上げ

- ブランチ: `worktree-agent-a1060c5d43fbdc4c3`（main の `33e42d5` から）
- 日付: 2026-12-01
- 状態: **完了**（受入基準をすべて満たす。ただし「固定のパスが残っていない」は、`CLAUDE.md`、lead の文書（契約、計画、指示書）、過去の報告書、WP44 の担当のファイルに残したものがある。どれも下の「残したパス」に理由を書いた。WP44 の担当のファイルの分は lead が WP44 の後に直す）

## 要約

- **README（英語、`docs/ja/README.md`）を M3 の時点に書き直した。** 結果の節に、M3（WP39）、仮想 PE（WP34）、自動切り替え（WP38）、デモ（WP41）、一致率（WP40、`docs/conformance.md` へのリンク）、回帰の速さ（WP43）を入れ、すべての数字に出典の報告書を付けた。試し方は M3 を中心に（ビルド、SRAM への書き込み、`hwrun.py`、デモ、`mnrun`、`all.py`、`conformance.py --check`）。公式のバイナリは同梱せず、WSL の中で正解の比較とアセンブルにだけ使うことを書いた。
- **`docs/architecture.md`（英語と日本語）**: 仮想 PE（6 節）、共有の演算器 `mn_ux`（7 節）、ビットストリームの一覧（9 節、デザイン ID 0x02〜0x07）、M3 の資源（11 節: 配置配線の値、共有化の経過、BSRAM の内訳、モジュールごとの LUT 換算）を足した。
- **`docs/divergences.md` に 27 番（`fvfma` の y に `e`、1 ULP）を足した。** 公式と Rust Sim の両方で最小の再現プログラムを実行し、**全チップの `golden_dump` でも同じ値がずれる**ことを確かめた（縮小トポロジだけの問題ではない。契約変更の要望 1）。
- **絶対パスの掃除**: 新しい `mncore/tools/sitepaths.py` に、ボードのロック、WSL の配布名とマウント点（`wslpath` で求める）、公式ツールの場所（`MNCORE_EMUENV`、なければ WSL のホームを探す）、`golden_dump` を集め、スクリプトはそれを使うようにした。環境変数と既定値は `docs/tools.md`（英語、新しく日本語版 `docs/ja/tools.md`）にまとめた。開発のマシンでは、環境変数を設定しなくても今までどおり動く。
- コミット済みの nextpnr のログ 20 本の `C:\Users\<名前>\AppData\Local\Programs\oss-cad-suite` を `<oss-cad-suite>` にした（1,161 か所。パスの部分だけで、ほかのバイトは同じ）。今後のログのために `mncore/tools/scrub_paths.py` を足した。
- **`all.py` / `run.py` は、公式・Rust のキャッシュがない本を黙って不合格にしない。** ない本を一覧にし、作り方（`run.py <構成> --official-only`）を表示して、終了コード 3 で止まる。キャッシュのない一時ディレクトリで確かめた。
- `mncore/README.md` の古い節（「着手前にユーザーが決めること」、M2 の現状）を M3 の時点に直した。
- 公開前の点検: 公式のバイナリはない（今のツリーにも履歴にも）。1 MB を超えるファイルは 5 本（テストの台本）。メールアドレスはファイルの中にない。残りの絶対パスは下の一覧。

## 成果物

| パス | 内容 |
| --- | --- |
| `mncore/tools/sitepaths.py`（新規） | マシンごとのパス: `board_lock()`（`NANO20K_BOARD_LOCK`、既定はメインのチェックアウトの `mncore/.board.lock`。worktree の `.git` ファイルから元のチェックアウトを求める）、`wsl_distro()`、`wsl_mount()` / `to_wsl()`（`wsl -- wslpath -u C:/` に 1 回だけ聞き、`NANO20K_WSL_MOUNT` に残して子のプロセスに渡す）、`emuenv_setting()` / `wsl_env()` / `EMUENV_SH`（`MNCORE_EMUENV`、古い名前の `MNCORE_EMU_DIR_WSL` / `MNCORE_EMU_DIR`。なければ `$HOME/mncore/judge/judge-py/mncore2_emuenv`、`$HOME/*/mncore/judge/judge-py/mncore2_emuenv` の順）、`golden_dump()`（`NANO20K_GOLDEN_DUMP`）。`python mncore/tools/sitepaths.py` で値を表示 |
| `mncore/tools/scrub_paths.py`（新規） | ログのパスの先頭（このマシンの OSS CAD Suite、リポジトリ、ユーザーのフォルダ）を `<oss-cad-suite>` / `<repo>` / `<home>` に置き換える。`--check` は報告だけ。置き換える先頭はこのマシンから求め、コードには持たない |
| ボードのロック: `mncore/fpga/top_1pe/hwrun.py`、`top_mab/hwrun.py`、`top_m2/hwrun.py`、`top_m2/hello_hw.py`、`top_vpe/hwspeed.py`、`mv_test/hwrun.py`、`sdram_test/run_test.py`、`mncore/tools/host/mnrun.py`（`demo/demolib.py` は `mnrun.LOCK`） | `LOCK = sitepaths.board_lock()`。説明文の固定のパスも直した（`fpga/multi`、`mv_test`、`top_1pe`、`top_m2`、`top_mab`、`top_vpe` の `build.py`） |
| 公式ツール: `mncore/tools/golden/goldenlib.py`、`wsl_official.sh`、`test_golden.py`、`mncore/tools/mnisa/assembler.py`、`assemble_corpus.sh`、`emu_probe.py`、`verify_corpus.py`、`mncore/tools/probe_bits.sh`、`mncore/sim/tb/{core,l1bm,pemem,vpe}/emu_batch.sh`、`mat/emu_asm_batch.sh`、`mncore/demo/demolib.py`、`mncore/vecgen/scripts/run_official.sh`、`vecgen/FORMAT.md` | 既定の `~/wgkz/...` をやめ、`MNCORE_EMUENV` か既定の探索に。Windows 側で設定した `MNCORE_EMUENV` は、WSL のコマンドに `env MNCORE_EMUENV=...` で渡す。`demolib.official_tools()` は確かめるスクリプトを標準入力で渡す（`wsl` のコマンド行では `$` が先に展開されるため） |
| WSL のパスの変換: `goldenlib.to_wsl`、`assembler.to_wsl_path`、`sim/tb/l1bm/l1emu.py`、`sim/tb/pemem/gen_tests.py`、`sim/verilator/vl.py`、`mncore/vecgen/src/official.rs` | `/mnt/<ドライブ>` の決め打ちをやめ、`wslpath` で求めたマウント点（または `NANO20K_WSL_MOUNT`）を使う。`vl.py` の WSL 側の台本は、`PATH` から Windows のドライブを外すときも `wslpath` で求めた点を使う。vecgen は `OnceLock` で 1 回だけ聞く（試験はマウント点を与えて変換だけを確かめる形にした） |
| `mncore/sim/tb/mv/rust_check.py` | `golden_dump` の固定のパスをやめ、`goldenlib.golden_dump_exe()`（`NANO20K_GOLDEN_DUMP`） |
| `mncore/fpga/*/logs/nextpnr_*.log`（20 本。`top_m3` を除く） | OSS CAD Suite の先頭を `<oss-cad-suite>` に（1,161 か所。置き換えを戻すと元のバイト列と同じことを確かめた） |
| `.vscode/settings.json` | `${env:LOCALAPPDATA}\Programs\oss-cad-suite\environment.bat` |
| `mncore/status/WP-02.md` | 個人のフォルダの `cargo.exe` のパスを `%USERPROFILE%\.cargo\bin\cargo.exe` に（指示書の「`C:\Users\<名前>` を含むものを直す」） |
| `mncore/sim/regress/simexec.py` | `missing_cache()`（`status`、`official.asm` / `official.ndmp`、M2 / VPE では公式が実行できた本の `rust.status` / `rust.ndmp`）、`report_missing()`、`cache_command()`、`MISSING_CACHE = 3` |
| `mncore/sim/regress/run.py` | `--check-cache`（キャッシュを確かめるだけ）。`--skip-official` / `--skip-rust` のときも、シミュレーションの前に同じ検査をして、ない本があれば一覧と作り方を出して 3 で止まる。`cache_args()`（作り方に出す構成の引数）。`--quick` の選び方をビルドの前に移した（選ばれる本は同じ） |
| `mncore/sim/regress/all.py` | 最初に全構成の `run.py --check-cache` を同時に回し（1 秒）、ない構成があればビルドもシミュレーションもせずに 3 で止まる。知らない構成名を `--config` に渡すと止まる |
| `mncore/sim/regress/README.md` | キャッシュの検査の説明 |
| `mncore/sim/regress/conformance.py` | fvfma の注記を `divergences.md` の 27 番に向けた（`docs/conformance.md`、`docs/ja/conformance.md` を作り直した。1 行ずつ） |
| `README.md`、`docs/ja/README.md` | M3 の時点の結果と試し方（上の要約） |
| `docs/architecture.md`、`docs/ja/architecture.md` | 仮想 PE、`mn_ux`、ビットストリームの一覧、M3 の資源。節の番号が変わった（縮小トポロジは 10 節） |
| `docs/divergences.md` | 27 番、要約の表、FPGA が公式と違う所の節（DAR と M3 の行列） |
| `docs/tools.md`（英語に書き直し）、`docs/ja/tools.md`（新規） | ツール、公式ツールの場所、環境変数の表、回帰のキャッシュ |
| `mncore/README.md` | M3 の時点の現状、決まったこと |
| `mncore/demo/README.md`、`mncore/fpga/board_test/README.md` | ロックと公式ツールの場所の書き方 |

RTL（`mncore/rtl/`）、WP44 の担当のファイル（`mncore/tools/host/mnhost.py`、`mncore/fpga/top_vpe/hwrun.py`、`mncore/fpga/top_m3/`、`mncore/sim/tb/board*`）、`CLAUDE.md` は変えていない（`git diff 33e42d5 --stat` で確かめた）。実機は使っていない。

## 実行したテストと結果

| 対象 | コマンド | 結果 |
| --- | --- | --- |
| 回帰（パスの変更の後） | `python mncore/sim/regress/all.py --quick --compare build/final_quick` | 8 構成 154 本、7 構成が比較の表と同じ（m3 は比較の表なし）、81 s（ビルド済み）、終了コード 0 |
| 回帰（最後の版） | `all.py --quick --compare <コミット済みの 8 表を results_<構成>.tsv にしたもの>` | **8 構成 154 本、8 構成とも same**（`result`、`steps`、`clocks`、`compared`、`detail`、`cls`）、107 s（点検の `file` と同時）、終了コード 0 |
| キャッシュの検査（キャッシュあり） | `run.py --check-cache --m2`、`run.py --check-cache --vpe 16 --quick` | 247 本 / 41 本とも「cached」、終了コード 0 |
| **キャッシュのない一時ディレクトリ**（`git archive 1b59466` を展開。`build/` なし） | `all.py --quick` | 8 構成とも `run.py --check-cache exited with 3`。構成ごとに、ない本の一覧（最初の 20 本）と作り方（例 `python mncore/sim/regress/run.py --m2 --official-only`、`--vpe 16 --official-only`）。最後に「all.py: stopped before the simulations: 8 of 8 configurations ...」、**終了コード 3**、ビルドもシミュレーションもしない |
| 同上 | `run.py --m2 --skip-official --skip-rust --quick` | 「MISSING: 16 programs ... (official 16)」、終了コード 3（シミュレーションの前） |
| 同上、公式の結果だけを写したもの | `run.py --m2 --check-cache --quick` / `all.py --quick --config m2,pes1` | 「(rust 16)」と Rust の結果がない 16 本、終了コード 3 / 2 構成とも止まる |
| ホストのツール | `python mncore/tools/host/test_mnhost.py`、`test_mnrun.py` | 18 本 OK、15 本 OK |
| golden のツール | `python mncore/tools/golden/test_golden.py` | 21 本 OK（2 本は worktree に `golden_dump` がなく skip）。`NANO20K_GOLDEN_DUMP` をメインのチェックアウトのビルドに向けると 21 本 OK、skip 0 |
| デモ | `python mncore/demo/hello.py --help`、`fizzbuzz.py --help` | OK |
| デモの公式ツールの経路（実機なし） | `hello.py --dry-run --no-build` | 環境変数なし: 探索で公式ツールを見つけ、assemble3 + gpfn3_package_main 2.6 s。`MNCORE_EMUENV='~/wgkz/...'`: 同じ。存在しない場所: 記録した公式の出力に切り替わる（デモの仕様どおり） |
| 実機のスクリプト（実機なし） | `--help`: `top_1pe/hwrun.py`、`top_mab/hwrun.py`、`top_m2/hwrun.py`、`top_m2/hello_hw.py`、`top_vpe/hwspeed.py`、`mv_test/hwrun.py`、`mnrun.py` | すべて OK |
| WSL の台本 | `bash -n`（9 本）、`wsl -d Ubuntu -- bash mncore/sim/tb/core/emu_batch.sh <空のディレクトリ> 1` | 構文 OK。探索で公式ツールを見つけて終了コード 0。存在しない `MNCORE_EMUENV` では「official tools not found ...」で 2 |
| Verilator | `python mncore/sim/verilator/vl.py check` | Verilator 5.055、g++、ccache、22 コアを検出（`wslpath` の変更の後） |
| vecgen | `cargo test --release`（`mncore/vecgen`） | 10 本 OK（`wsl_path_in` の試験を含む） |
| 一致率の文書 | `python mncore/sim/regress/conformance.py`、`--check` | 作り直して up to date（英日） |
| fvfma の再現（`divergences.md` 27） | `run_official.py fvfma_e.vsm --testcase none --probe none`、`NANO20K_GOLDEN_DUMP=<main の golden_dump> run_rust.py ...` | 公式 `ceb145a2cec7ef10` / `ce6f856dce6f856d`、全チップの Rust `ceb145a3cec7ef10` / `ce6f856dce6f856d`。`e` ありの MSB 側のレーンだけが 1 ULP 違う。値の組は WP40 の証拠と同じ |
| M3 の資源の内訳 | `mn_top_m3` を yosys `synth_gowin -nowidelut -noflatten`（`sim/tb/ux/synth_hier.py` の方法。コマンドを台本のファイルにして実行） | モジュール自身のセルの LUT 換算の合計 16,242（平坦化した合成は 15,141）。主なもの: `mn_pe_lsu` 2,624、`mn_pe_core` 2,313、`mn_ux` 1,365（+ レジスタの LUT RAM 322）、`brd_host_if` 1,362、`mn_mv` 1,132、`mn_l2bm` 971、`mn_core` 966、`mn_l1bm` 962。`docs/architecture.md` の 11 節の表 |
| 文書のリンク | 相対リンクとアンカーの検査（README、docs、docs/ja、mncore/README.md ほか） | 切れたリンク 0（この報告書へのリンクを含む） |
| WP44 などの不変 | `git diff 33e42d5 --stat -- mncore/rtl mncore/tools/host/mnhost.py mncore/fpga/top_vpe/hwrun.py mncore/fpga/top_m3 mncore/sim/tb/board* CLAUDE.md` | 差分なし |

## 公開前の点検

対象は追跡しているファイル（`third_party/` を除く 957 本）と git の履歴。

| 項目 | 結果 |
| --- | --- |
| 公式のバイナリやその配布物 | **なし。** ELF / PE / zip / gzip / xz / 7z のマジックを持つファイル、NUL を含むファイルは 0。`assemble3`、`gpfn3_package_main`、`judge.zip`、`mncore2_emuenv` という名前のオブジェクトは履歴にもない（`git rev-list --objects --all`）。公式の名前を含むのは自作の `mncore/tools/golden/norm_gpfn3.py` だけ |
| 公式のツールの出力（バイナリではない。WP42a から判断待ち） | アセンブラの出力: `mncore/demo/programs/{hello,fizzbuzz_pe,fizzbuzz_int}.main.asm`、`mncore/tools/mnisa/tests/data/{sample,imm_probe}.asm`、`mncore/fpga/multi/logs/hw_tagprog.asm`。エミュレータの出力: `mncore/demo/programs/*.official.ndmp`（5 本）、`mncore/tools/golden/testdata/{dget_forms,pdm_dget}.official.dmp`。ほかに、期待値を公式から取った台本（`mncore/sim/tb/*/fixed/`）、`mncore/sim/vectors_fixed/`、回帰の表 |
| 1 MB を超えるファイル | 5 本、どれもテキストの試験の台本: `mncore/sim/tb/mab/fixed/all.scr` 1,719,369 B、`mat/fixed/all.scr` 1,386,495、`mat/fixed/mau0.scr` 1,237,714、`ux/fixed/stim.txt` 1,189,053、`m2/fixed/all.scr` 1,119,209。`simrun.py` を公式ツールなしで回すために要る。履歴で最大のオブジェクトも 1.72 MB |
| 個人情報 | ファイルの中にメールアドレスは 0（正規表現で全ファイル）。履歴の差分にも `gmail.com` はない（`git log -S`）。Windows のユーザー名を含むパスは、WP44 の担当の `mncore/fpga/top_m3/logs/nextpnr_m3.log` の 41 行だけ。**以前のコミットのログ**（今回直した 20 本の古い版）には同じパスが残る（公開済みの履歴。書き換えるかは lead / ユーザーの判断）。コミットのメタデータは対象外（ユーザーの選択） |
| 絶対パス | 下の「残したパス」のほかに、`C:\Users\`、`C:\wgkz`、`/mnt/c/`、`~/wgkz`（`$HOME/wgkz` を含む）、`/home/` は 0 |

### 残したパス（理由つき）

| ファイル | 行 | 理由 |
| --- | --- | --- |
| `CLAUDE.md` | 22、23、33、39 | 指示により変えない（lead の判断。開発のマシンの手順書） |
| `mncore/06-contracts.md` | 43、344 | 契約は lead の担当（§8）。§2 の基準のアセンブラの場所と §9 のロックの絶対パス。直し方は契約変更の要望 2、3 |
| `mncore/01-target-analysis.md` | 5 | lead の計画の文書（`mncore/*.md`）。調査の時点の記録 |
| `mncore/04-encoding-probe.md` | 30、72 | 同上。WP01 の前の記録（台本 `probe_bits.sh` そのものは直した） |
| `mncore/wp/WP-42.md`、`mncore/wp/WP-42b.md` | 19 / 33、35、36、38、54 | この掃除の指示そのもの（直すべきパスの例として書いてある） |
| `mncore/status/WP-42b.md`（この報告書） | 点検と直したものの説明 | 直したパス、残したパス、検査のコマンドを記録として書いている |
| `mncore/status/WP-02.md`、`WP-06.md`、`WP-21.md`、`WP-30.md`、`WP-33.md`、`WP-34.md`、`WP-35.md`、`WP-37.md`、`WP-38.md`、`WP-39.md`、`WP-41.md`、`WP-43.md` | 02: 133、06: 82、21: 37、30: 170、33: 152、34: 198、35: 114、37: 233、38: 149、39: 123、41: 34 と 96、43: 234、240、246〜248 | 過去の報告書（各 WP の担当。§8）。実行した日時と手順の記録で、開発のチェックアウト（`C:\wgkz\nano20k`）と WSL の場所を書いている。個人の名前は含まない（`WP-02.md` の個人のフォルダのパスだけは指示書に従って直した） |

### WP44 の担当のファイルにあるパス（変えていない。lead が WP44 の後に直す）

| ファイル:行 | 中身 | 直し方 |
| --- | --- | --- |
| `mncore/fpga/top_vpe/hwrun.py:36` | `LOCK = Path(r"C:\wgkz\nano20k\mncore\.board.lock")` | ほかの `hwrun.py` と同じく `sys.path.insert(0, str(ROOT / "mncore" / "tools"))`、`import sitepaths`、`LOCK = sitepaths.board_lock()`（`top_m3/hwrun.py` は `top_vpe/hwrun.py` を読み込むので、これで両方が直る） |
| `mncore/fpga/top_vpe/hwrun.py:18` | 説明文の `C:\\wgkz\\nano20k\\mncore\\.board.lock` | 「mncore/.board.lock of the main checkout (or $NANO20K_BOARD_LOCK)」 |
| `mncore/fpga/top_m3/hwrun.py:11` | 同上（説明文） | 同上 |
| `mncore/fpga/top_m3/build.py:20` | 同上（説明文。ほかの `build.py` は直した） | 「mncore/.board.lock of the main checkout, or $NANO20K_BOARD_LOCK (docs/tools.md).」 |
| `mncore/fpga/top_m3/logs/nextpnr_m3.log` | 41 行（394、399、404、409、414、419、424、429、434、439、444、449、462、467、473、474、479、487、492、497、502、507、512、517、522、527、532、537、542、547、552、557、562、567、572、577、582、606、611、616、621）の `C:\Users\<名前>\AppData\Local\Programs\oss-cad-suite` | `python mncore/tools/scrub_paths.py mncore/fpga/top_m3/logs/nextpnr_m3.log`（写しで試し、`<oss-cad-suite>` を戻すと元と同じバイト列になることを確かめた）。WP44 が足すログも同じく。そのあと `conformance.py --check` |
| `mncore/tools/host/mnhost.py`、`mncore/rtl/`、`mncore/sim/tb/board*` | — | 固定のパスはない |

## 判断と理由

1. **公式ツールの既定の場所は「探索」にした。** 指示書は「環境変数（既定値あり）」とする。既定値を特定の場所にすると、開発のマシン（`~/wgkz/mncore/...`）では環境変数を設定しないと止まる（WP44 が同時に動いている）。そこで、wogikaze/mncore を WSL のホームか、その 1 段下に clone して `setup_judge.sh` を実行したときの場所（`~/mncore/judge/...`、`~/*/mncore/judge/...`）を順に探す。個人の名前はコードに入らず、開発のマシンでも設定なしで見つかる（WSL で `~/*/...` に当たるのは 1 つだけだった）。見つからなければ、どのスクリプトも `MNCORE_EMUENV` を設定するよう表示して止まる。
2. **WSL のマウント点は `wslpath` に 1 回だけ聞く。** 毎回 `wsl` を起動すると 0.4〜0.8 秒かかるので、プロセスごとに 1 回にし、環境変数 `NANO20K_WSL_MOUNT` に残して、後で起動するワーカーのプロセスに渡す（回帰の速さは変わらない: `all.py --quick` 81 s）。`NANO20K_WSL_MOUNT` を設定すれば聞かない。
3. **ロックの既定はメインのチェックアウトの `mncore/.board.lock`。** worktree からも同じファイルになる（契約 §9 の「メインのチェックアウト側の絶対パス」と同じ）。`.git` がファイルなら `gitdir: <main>/.git/worktrees/<name>` から元を求める。clone しただけの環境では、そのリポジトリの `mncore/.board.lock`（`.gitignore` 済み）。
4. **キャッシュの検査を `run.py` にも入れた。** 担当は `all.py` / `simexec.py` だが、本の選び方と `build/` の場所は `run.py` の中にしかない。`all.py` で同じ選び方を写すより、`run.py` に `--check-cache` と小さなフック（数行）を足し、検査そのものは `simexec.py` に置いた。直接 `run.py --skip-official` を使う人も守られる。`--quick` の本の選び方をビルドの前に移したが、選ばれる本は同じ（最後の `all.py --quick` が 8 表と同じ）。
5. **終了コードは 3**（`MISSING_CACHE`）。`all.py` の「表が違う / 失敗」の 1 と分けた。
6. **vecgen（WP03）の WSL のパスの変換も直した。** 指示書の担当の一覧にはないが、受入基準は `third_party/` と WP44 を除くリポジトリ全体で、`official.rs` に `/mnt/c/` の決め打ちがあったため。`cargo test` で確かめた（公式ツールでの照合は回していない）。
7. **過去の報告書と lead の文書は直さなかった。** 契約 §8 で報告書は各 WP の担当、`mncore/*.md` と `mncore/wp/` は lead の担当。中身は開発の記録で、個人の名前を含むのは `WP-02.md` の 1 行だけだった（指示書に従って直した）。
8. **コミット済みのログは先頭だけを置き換えた。** 置き換えを戻すと元のバイト列と同じことを機械的に確かめた（`conformance.py` が読む LUT4 と Fmax の行は変わらない。`--check` が通る）。
9. **fvfma の食い違いは、全チップの Rust でも再現した。** WP34 の値（x `ce430186`、y の対 `3f9b4009`、z `cb400172`）で、`golden_dump`（submodule の `5f0ceb1`）が `ceb145a3`、公式が `ceb145a2`。`divergences.md` には、上流に出せる形で再現のプログラムと結果を書いた。
10. **M3 のモジュールごとの内訳は、自分で合成して求めた。** WP39 の報告には合計と段階しかなかった。`synth_hier.py` は Git Bash からでは yosys が何も出さずに失敗する（下の未解決 3）ので、同じコマンドを yosys の台本のファイルにして PowerShell から実行した。合計が平坦化の値と違うこと（モジュールの境をまたぐ最適化がない）は文書に書いた。

## 未解決の点

1. **WP44 の担当のファイルのパス**（上の表）。lead が WP44 の後に直す。直したら、この報告書の点検をもう一度（`git grep -n -I -E 'C:\\\\Users|C:\\\\wgkz|/mnt/c/|~/wgkz'`）。
2. **履歴のパス**: 今回直した 20 本のログの古い版（公開済みの履歴）に、Windows のユーザー名を含むパスが残る。履歴を書き換えるかは lead / ユーザーの判断。
3. **`mncore/tools/simrun.py` の `PATH` の補い**は、`iverilog` が見つからないときだけ `oss-cad-suite\bin` と `lib` を足す。Git Bash では `bin` だけが `PATH` にあって `lib` がないことがあり、そのとき yosys は何も出さずに失敗する（`sim/tb/ux/synth_hier.py` が空の出力で終了コード 1）。`simrun.py` は lead の担当なので変えていない。直すなら「yosys が動くか」で判定するか、`lib` がなければいつも足す。
4. **公式のツールの出力のコミット**（点検の表）は、WP42a に続いて判断待ち。
5. 1 MB を超える台本 5 本はそのまま（テストに要る）。小さくするなら、圧縮するか、公式から作り直す手順だけを残す。
6. vecgen の公式ツールでの照合（`--check-official`）は回していない（パスの変換の単体試験と、同じ探索を使う `emu_batch.sh` / `hello.py` の経路で確かめた）。

## 契約変更の要望

1. **§1 の「縮小トポロジの Rust Sim だけの誤り（WP34）: y に `e` を付けた `fvfma` で 1 ULP ずれる」**: 全チップの Rust（`golden_dump`）でも同じ値がずれる（判断と理由 9）。「Rust Sim の誤り（MAU の演算。縮小トポロジの回帰で表に出る）」とし、`docs/divergences.md` の 27 番を参照してほしい。
2. **§2 の「基準のアセンブラは WSL の `~/wgkz/...`」**: スクリプトは `MNCORE_EMUENV`、なければ WSL のホームの探索で見つける。「公式ツールの場所は `MNCORE_EMUENV`（既定の探索は `docs/tools.md`）」としてほしい（開発のマシンの場所は `CLAUDE.md` に残せばよい）。
3. **§9 のロック**: スクリプトの既定は「メインのチェックアウトの `mncore/.board.lock`」（`NANO20K_BOARD_LOCK` で変えられる）で、今の絶対パスと同じファイルになる。契約の文を「メインのチェックアウトの `mncore/.board.lock`（`sitepaths.board_lock()`）」にすると、公開版でもそのまま読める。
4. **§5 の回帰の回し方**: 「`all.py` は公式と Rust の結果のキャッシュを前提にする」の後に、「ないときは一覧と作り方を出して終了コード 3 で止まる（`run.py --check-cache`）」を足してほしい。
5. **§7 / §9 のログ**: 配置配線のログをコミットする前に `python mncore/tools/scrub_paths.py <ログ>` を通す、を作業ルールに足してほしい。

## 次の WP への申し送り

- **lead（WP44 の後）**: 上の「WP44 の担当のファイルにあるパス」を直し、`scrub_paths.py` で `nextpnr_m3.log` と WP44 の新しいログを直す。M3 の実機の表を差し替えたら `conformance.py` で文書を作り直す（WP40 の申し送りどおり）。
- **新しいスクリプト**は、固定のパスの代わりに `mncore/tools/sitepaths.py` を使う: ロックは `board_lock()`、WSL のパスは `to_wsl()`、WSL のコマンドには `wsl_env()` を前に付ける（Windows 側の `MNCORE_EMUENV` を渡す）、公式ツールを探す bash は `EMUENV_SH` / `emuenv_shell()`。環境変数を足したら `docs/tools.md`（英日）の表に足す。
- **新しい worktree**: `mncore/sim/regress/build/` がないと `all.py` は 3 で止まる。メインのチェックアウトから `cp -rn` で写す（今回は 19 GB で、写すのに十数分）か、`run.py <構成> --official-only` で作る。
- `docs/architecture.md` の節の番号が変わった（6 仮想 PE、7 `mn_ux`、9 ビットストリーム、10 縮小トポロジ、11 資源、12 検証）。外からのリンクは `divergences.md` の 1 か所を直した。
- 開発のマシンでは、環境変数を設定しなくても今までどおり動く（`python mncore/tools/sitepaths.py` で確かめられる）。
