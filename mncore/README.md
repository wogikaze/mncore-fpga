# MN-Core 2 の機械語を Tang Nano 20K で動かす

**目標（2026-11-24 確定）**: 公式アセンブラ `assemble3` が出力した flat 形式の機械語（`j` 426bit / `m` 82bit）を、そのまま FPGA に流し込む。
縮小トポロジ上で、公式エミュレータと同じ結果を得る。成果は [wogikaze/mncore-fpga](https://github.com/wogikaze/mncore-fpga) で公開している（MIT ライセンス）。

| ファイル | 内容 |
| --- | --- |
| [01-target-analysis.md](01-target-analysis.md) | MN-Core 2 と Tang Nano 20K の比較、規模の差 |
| [02-approach.md](02-approach.md) | 実装方式の比較と推奨構成 |
| [03-roadmap.md](03-roadmap.md) | 人手で進める場合のフェーズ分けと見積もり（初版） |
| [04-encoding-probe.md](04-encoding-probe.md) | 命令語のエンコードについてわかっていること |
| **[05-schedule.md](05-schedule.md)** | **subagent で並列に進める工程表**（Wave、依存グラフ、クリティカルパス） |
| **[06-contracts.md](06-contracts.md)** | **共通契約**（入力形式、ビット番号、ダンプ形式、RTL 規約、担当範囲、作業ルール） |
| [07-device-budget.md](07-device-budget.md) | デバイスの資源と予算 |
| [wp/](wp/) | WP ごとの指示書と、起動の手順（[LAUNCH.md](wp/LAUNCH.md)） |
| [status/](status/) | WP ごとの報告書と進捗ボード（[BOARD.md](status/BOARD.md)） |
| [tools/probe_bits.sh](tools/probe_bits.sh) | 差分プローブ（WSL で実行） |

リポジトリ直下の [`CLAUDE.md`](../CLAUDE.md) に、subagent も読む環境情報と規約の入口がある。マシンごとの設定（ボードのロック、公式ツールの場所など）は環境変数で、[docs/ja/tools.md](../docs/ja/tools.md) にまとめた。

## 現状の要約

2026-12-01 に **M3** に到達した。数字は [リポジトリ直下の README.md の Results](../README.md#results)（日本語は [docs/ja/README.md](../docs/ja/README.md) の「結果」）にまとめ、各行に出典の報告書を付けた。全構成の一致率は [docs/ja/conformance.md](../docs/ja/conformance.md)、設計は [docs/ja/architecture.md](../docs/ja/architecture.md) にある。

1. **縮小トポロジで動いている。** チップ全体は載らない（PE 内メモリだけで約 144 MiB）。
   - M1（WP21）: 1 PE を実機で動かした。
   - M2（WP37）: 1 グループ・1 L2B・1 L1B・1 MAB（4 PE を時分割）に、L1BM、L2BM、MV を入れた。PDM / DRAM は SDRAM に置く。
   - 仮想 PE（WP34）: PE の状態を SDRAM に置き、1 L1B の 16 MAB（64 PE）と LM 2048 長語を実現した。実機の 64 PE で 100 本が公式と一致。
   - M3（WP39）: 共有のマイクロコード演算器 `mn_ux` で、行列を除く全ユニットと 64 PE を 1 本のビットストリーム（LUT4 74.4 %）に載せた。実機で M2 の 247 本が全本 RTL シミュレーションと同じ結果で、E_UNSUPPORTED 0。FizzBuzz の解答も最後まで動いた。
   - 存在しないユニットの扱いは、ゼロ規則（既定。正解は縮小トポロジの Rust Sim）と複製規則（`REPLICA=1`。正解は公式の切り出し）の 2 本立て（契約 §3）。
2. **一致率**（WP40）: シミュレーションの 8 構成 3,005 本のうち 2,166 本が正解と一致し、未知の不一致は 0。実機の 16 表 2,826 本のうち 2,799 本が RTL と同じ（残り 27 本は mnrun の計画どおりの E_UNSUPPORTED）。
3. **公式の hello_world と FizzBuzz を実機で実行した。**
   - 自動切り替えの実行器 `tools/host/mnrun.py`（WP38）が、ユニットの違うビットストリームをまたいで状態を引き継ぐ。
   - デモ（WP41）: `demo/hello.py` が "Hello, world!" を、`demo/fizzbuzz.py` が 4 PE で 1〜32、64 PE で 1〜512 の FizzBuzz を出し、どれも公式と一致した。
4. **回帰**（WP43）: Verilator のバックエンドで、`sim/regress/all.py --quick` が 8 構成の代表 154 本を約 1.5 分、`all.py` が全 3,005 本を約 15 分で回す。公式 / Rust のキャッシュがなければ、作り方を表示して止まる（WP42b）。
5. **機械語の意味は、残りわずかを除いて確定した。**
   - 欄の定義は `spec/isa/`、まとめは [docs/isa-notes.md](../docs/isa-notes.md) にある。
   - 公式エミュレータと Rust Sim の食い違いは [docs/divergences.md](../docs/divergences.md) にまとめた（27 件。契約 §1 と同じ内容）。
6. **残っている制約**:
   - 行列ユニットは M3 に入っていない（4 PE の専用のビットストリームで動く）。倍精度の行列 MAU は実装していない。
   - 縮小した容量（L1BM 1024、L2BM 2048 長語、PDM / DRAM）を超える本は `E_RANGE` で止まる。
   - 共有化で 1 語あたり遅くなった（64 PE で約 6.4 倍）。M3 の面積の余裕は LUT4 133、BSRAM 0。
   - 実機の回帰は UART の読み出し（約 70 KiB/s）が律速（M3 の 247 本で 9,074 秒）。装置側のハッシュで速くする作業が WP44。

## 進め方

- 作業は WP（作業パッケージ）に分け、subagent が git worktree で並列に進める（[05-schedule.md](05-schedule.md)、[wp/LAUNCH.md](wp/LAUNCH.md)）。
- 各 WP は共通契約（[06-contracts.md](06-contracts.md)）に従い、報告書を [status/](status/) に書く。進捗は [status/BOARD.md](status/BOARD.md)。
- 公式エミュレータを最終的な正解とする。公式のバイナリは WSL から呼び出すだけで、コミットも再配布もしない。

## 決めたこと（2026-11-24）

着手の前にユーザーが決めた点は、次のとおりに決まった。

- 公開リポジトリは `wogikaze/mncore-fpga`、ライセンスは MIT。
- このリポジトリを `git init` し、`third_party/mncore`（wogikaze/mncore）を submodule にした。
- WP06 が wogikaze/mncore にブランチ `topo-param` を作った（縮小トポロジ対応と MV の修正）。submodule はこのブランチを指す。
- ボードは USB でつないだままにし、実機を使う WP はロックで排他する（契約 §9）。
