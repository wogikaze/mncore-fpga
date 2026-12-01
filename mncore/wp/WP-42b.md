# WP42b 公開の仕上げ

- 依存: WP39、WP40、WP41、WP43
- 並行: WP44 が `rtl/board/`、`tools/host/mnhost.py`、`fpga/top_vpe/hwrun.py`、`fpga/top_m3/` を触っている。**これらのファイルは変えない**（下の 4 は、該当箇所を一覧にして報告するだけにする）。
- 担当:
  - `README.md`、`docs/`（`conformance.md` は生成物なので、直すなら `conformance.py` を通す）、`mncore/README.md`
  - パスの掃除: `mncore/tools/`（`host/mnhost.py` を除く）、`mncore/sim/`、`mncore/fpga/`（`top_vpe/hwrun.py`、`top_m3/` を除く）、`mncore/demo/`、`.vscode/`
  - `mncore/sim/regress/all.py`、`simexec.py`（下の 5）
  - コミット済みのログの中のパス（中身の数字は変えない）
- 参照:
  - `mncore/status/BOARD.md`
  - 報告書: `mncore/status/WP-34.md`、`WP-38.md`、`WP-39.md`、`WP-40.md`、`WP-41.md`、`WP-43.md`
  - `docs/conformance.md`、WP42a の成果（`README.md`、`docs/architecture.md`、`docs/isa-notes.md`、`docs/divergences.md`、`docs/ja/`）

## 作業

1. **README（英語と `docs/ja/README.md`）を最新にする。**
   - 結果の節に次を入れる。数字には出典（報告書のファイル名）を付ける。
     - M3（WP39）: 64 PE と全ユニット（行列を除く）を 1 本に載せた。LUT4 74.4%。実機の M2 の 247 本で E_UNSUPPORTED 0。FizzBuzz の解答が実機で動く。
     - 仮想 PE（WP34）、自動切り替え（WP38）、デモ（WP41）。
     - 一致率は `docs/conformance.md` へのリンクと要約の数字。
     - 回帰の時間（WP43）。
   - 試し方を M3 中心に書き直す（ビルド、SRAM への書き込み、`hwrun.py`、`demo/hello.py`、`demo/fizzbuzz.py`、回帰の `all.py`）。
   - 公式のバイナリは同梱しないこと、WSL と公式ツールは正解の比較にだけ使うことを明記する。
2. **`docs/architecture.md`（英語と日本語）**: 次を足す。
   - 仮想 PE（PE の状態を SDRAM に置く）
   - 共有のマイクロコード演算器 `mn_ux`
   - M3 の構成と資源の内訳（`mncore/fpga/top_m3/logs/` と WP-39.md から）
   - ビットストリームの一覧（デザイン ID 0x02〜0x07）
3. **`docs/divergences.md`**: 縮小トポロジの Rust の `fvfma` と `e` の食い違い（契約 §1、WP34、WP40 の報告）を足す。上流への報告にそのまま使える形にそろえる。
4. **絶対パスと個人のパスの掃除。**
   - コードの中の固定のパスを、リポジトリの位置からの相対パスか環境変数（既定値あり）にする。例:
     - ボードのロック `C:\wgkz\nano20k\mncore\.board.lock`
     - golden_dump の場所
     - WSL の `~/wgkz/mncore/judge`
     - `/mnt/c/...`（`wslpath` で求める）
   - 環境変数の名前と既定値を `docs/tools.md` にまとめる。
   - `C:\Users\<名前>` を含むものを直す: コミット済みのログ（nextpnr のログなど。パスの部分だけ `<oss-cad-suite>` などに置き換え、数字は変えない）、`.vscode/settings.json`、`docs/tools.md`、`mncore/wp/WP-02.md` ほか。
   - WP44 の担当のファイルにあるものは変えず、ファイル名と行の一覧を報告書に書く（lead が WP44 の後に直す）。
   - 公開の手順書として使う `CLAUDE.md` は変えない（lead の判断）。
5. **`all.py` / `simexec.py`**: 公式や Rust の結果のキャッシュがない本を、黙って合格 0 にしない。
   - キャッシュがないことを一覧にして、0 以外の終了コードで止める。
   - キャッシュの作り方（`run.py` を `--skip-official` なしで回す）を表示する。
6. **`mncore/README.md`**: 古くなった節（「着手前にユーザーが決めること」など）を今の状態に合わせる。
7. **公開前の点検**（WP42a と同じ）: 次のものが入っていないかを確かめ、見つけたものの一覧を報告書に書く。
   - 公式のバイナリやその配布物
   - 大きすぎる生成物（1 MB を超えるもの）
   - 個人情報
   - 絶対パス

## 受入基準

- README と `docs/` の数字に、すべて出典がある。`conformance.py --check` が通る。
- 4 の後、リポジトリ（`third_party/` と WP44 の担当のファイルを除く）に、`C:\Users\`、`C:\wgkz`、`/mnt/c/`、`~/wgkz` の固定のパスが残っていない。残すものは理由を書く。
- パスを変えたスクリプトが、今までどおり動く:
  - `test_mnhost`、`test_mnrun`
  - `all.py --quick`
  - `demo/hello.py --help`（実機は使わない）
- 5 の動作を、キャッシュのない一時ディレクトリで確かめる。
- 実機を使わない。RTL を変えない。
- 報告書 `mncore/status/WP-42b.md` を書く。
