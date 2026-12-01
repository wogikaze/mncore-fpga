# アーキテクチャ

マイルストーン M3（2026-12-01）の時点で、FPGA のデザインがどのように MN-Core 2 の機械語を実行するかをまとめる。English: [../architecture.md](../architecture.md)

実測の結果と、ビットストリームごとの資源の合計は [README.md の Results](../../README.md#results) に、全構成の一致率は生成した [conformance.md](conformance.md) にまとめている。この文書には、構成、縮小トポロジの規則、ユニットごとの資源の内訳を書く。

出典は [`mncore/status/`](../../mncore/status/) の各報告書と、共通契約 [`mncore/06-contracts.md`](../../mncore/06-contracts.md)。

## 1. 全体の構成

```mermaid
flowchart LR
  subgraph PC["ホストの PC"]
    H["mnhost.py / mnrun.py<br/>(.asm -> フレーム、ndmp)"]
  end
  subgraph Board["Tang Nano 20K"]
    B["BL616<br/>USB-UART の中継"]
    subgraph FPGA["GW2AR-LV18（コア 27 MHz）"]
      IF["brd_host_if<br/>フレーム、CRC-8"]
      subgraph CORE["mn_core（M3: VPE = 1、N_MAB = 16、UX = 3）"]
        IM["命令メモリ<br/>448 bit x 512"]
        SEQ["順序制御"]
        VPE["mn_vpe: MAB 0〜15 を順に<br/>mn_vpe_ctx（文脈の入れ替え）"]
        MAB["mn_mab: 4 PE の時分割<br/>mn_pe_core + mn_mab_mem"]
        UX["mn_ux<br/>共有のマイクロコード演算器"]
        L1["mn_l1bm<br/>L1BM 1024 長語、16 MAB"]
        L2["mn_l2bm<br/>L2BM 2048 長語"]
        MV["mn_mv<br/>m 語、タグ"]
        ARB["mn_vpe_arb"]
      end
      SB["sdr_bus64 + sdr_ctrl<br/>(54 MHz)"]
    end
    SD["パッケージ内の SDR SDRAM 8 MiB<br/>DRAM 4 MiB、PDM 1 MiB、<br/>64 PE の状態"]
  end
  H <-->|USB| B
  B <-->|"UART、2 Mbaud"| IF
  IF <--> IM
  IF <--> SEQ
  SEQ --> VPE
  VPE --> MAB
  MAB <--> UX
  SEQ --> L1
  SEQ --> L2
  SEQ --> MV
  MAB <--> L1
  L1 <--> L2
  L2 <--> MV
  L1 -. 縮約 .-> UX
  L2 -. 縮約 .-> UX
  VPE <--> ARB
  MV <--> ARB
  ARB <--> SB
  SB <--> SD
```

同じ構成を文字で書くと次のとおり（M3。[WP-34](../../mncore/status/WP-34.md)、[WP-39](../../mncore/status/WP-39.md)）。

```
brd_host_if ── mn_core ─┬─ 命令メモリ（448 bit x 512、BSRAM 12）、順序制御
                        ├─ mn_vpe ─┬─ mn_mab（4 PE の時分割。vm = いまの仮想 MAB）
                        │          │    ├─ mn_pe_core ── mn_ux（共有の演算器: ALU、FP ALU、MAU、bfn、縮約）
                        │          │    └─ mn_mab_mem（VPE = 1）── mn_vpe_store（GRF0 / GRF1 / LM0 / LM1 → SDRAM）
                        │          ├─ mn_vpe_ctx（文脈: T / $omr / $mb・$nb / $aluf / $mauf ⇄ SDRAM）
                        │          └─ ホストエンジン（RUN の外: PE の空間 ⇄ SDRAM）
                        ├─ mn_l1bm（16 MAB、BS = 1: バッファを BSRAM に。RRN = 3: 縮約は mn_ux で）
                        ├─ mn_l2bm（1 L1B、L2BM 2048 長語。RRN = 3）、mn_mv（m 語、タグ、PDM / DRAM）
                        └─ mn_vpe_arb（MV と仮想 PE）── sd_* ── sdr_bus64（ボードのトップ、非同期）── SDRAM
```

- **クロック**: コアは単一のクロックで、ボードの 27 MHz の発振器をそのまま使う（PLL なし）。
  - クロックをまたぐのは `rtl/board` と `rtl/sdram` の中だけ（契約 §6）。
  - SDRAM の制御器は rPLL の 54 MHz で動かす（[WP-37](../../mncore/status/WP-37.md)）。
- **RTL の規約**:
  - Verilog-2005 で、1 ファイルに 1 モジュール。接頭辞は `mn_`（ボードは `brd_`、SDRAM は `sdr_`）。
  - 各ユニットは、マージの前に iverilog の `-Wall`、`verilator --lint-only -Wall`、`yosys synth_gowin` を通す（契約 §6）。
- **パラメータ**: 同じ RTL から、前のマイルストーンの小さなビットストリームもパラメータで作る（9 節）。
  - `VPE = 0` は PE の状態を BSRAM に置く（1 PE か、4 PE の 1 MAB）。`UX = 0` は演算器を別々に置く。`M2 = 0` は L1BM / L2BM / MV を外す。
  - 既定のパラメータでは、前のデザインがクロックまで変わらない（[WP-34](../../mncore/status/WP-34.md)、[WP-39](../../mncore/status/WP-39.md)）。

## 2. ホストとの通信

仕様は [`mncore/rtl/board/PROTOCOL.md`](../../mncore/rtl/board/PROTOCOL.md)（版 1）、実測は [WP-04](../../mncore/status/WP-04.md)。

- **物理層**: ボード上の BL616 を通る UART、8N1。ピンは 69 が FPGA の送信、70 が FPGA の受信。
  - リセット後は 1 Mbaud。`SET_BAUD` で 2 Mbaud（推奨）か、最大 3 Mbaud に切り替える。
  - 切り替えの後 1 秒以内に正しいフレームが来なければ、元の速度に戻る。
- **フレーム**: `0xA5 | cmd u8 | len u16le | payload | crc8`（CRC-8/SMBUS）。ペイロードは CRC を確かめてから実行する。
  - コマンドは `PING` 0x01、`INFO` 0x02、`WR_IMEM` 0x03、`WR_MEM` 0x04、`RD_MEM` 0x05、`RUN` 0x06、`STATUS` 0x07、`RESET` 0x08、`SET_BAUD` 0x09。
- **空間**（アドレスはすべて 64bit の長語単位）: 0 IMEM、1 LM0、2 LM1、3 GRF0、4 GRF1、5 T、6 L1BM、7 L2BM、8 PDM、9 DRAM、15 TEST、0x10 OMR、0x11 BAR（`$mb` / `$nb`）。
  - 仮想 PE のデザインでは、さらに 0x12 `$aluf`、0x13 `$mauf`（PE ごとに 8 長語。状態の引き継ぎに使う）。
  - 位置は `loc = n<<10 | c<<9 | b<<6 | m<<2 | p`（チップ上の座標）。
- **INFO** が返すもの:
  - デザイン ID（9 節）
  - 実装したトポロジ（M3 は 1/1/1/16/4）と、空間ごとの深さ
  - 載っているユニットのフラグ（bit 3..2 FPALU、bit 4 MAU、bit 5 BFN、bit 6 MAT、bit 7 REPLICA）

  ホストはこれを見て、`d set` を実装した PE だけに展開し、同じ構成の RTL の結果を選ぶ。
- **ブリッジの制約**:
  - FPGA からの読み出しは、ボーレートによらず約 70 KiB/s が上限。
  - ブリッジに約 8〜10 KB たまるとバイトが落ちるので、ホストは未受信の応答を 6,300 バイト以下に保つ。
  - FPGA は要求なしに送らない。
  - Ctrl-X や Ctrl-C を単独で送ると BL616 がシェルに入る。`mnhost.py bridge reboot` で戻る。

`mnhost.py run X.asm` は `.asm` を次のコマンドの列に変える。

- 最初に `RESET`。
- `j` / `m` 語 → `WR_IMEM`（512 エントリを超えるプログラムは窓に分ける）。
- `d set` と `r` 行 → `WR_MEM`。
- `RUN` は `d` 行の位置で分ける。
- `d get` → `RD_MEM`。

結果は正解のツールと同じ形式の正規化ダンプ（`.ndmp`）で書くので、`ndiff.py` でそのまま比べられる。64 PE の回帰のプローブは 1 本あたり 109,824 長語を読むので、実機の回帰の時間はブリッジの読み出しの速さで決まる（[WP-39](../../mncore/status/WP-39.md)）。

## 3. 命令メモリと順序制御

- **エントリ**: 448bit。`[447:446]` が種類（01 `j`、10 `m`）、`[425:0]` が命令語（`m` 語は `[81:0]`）。
  - ホストは 1 エントリの 7 レーンを順に書く。
  - 512 エントリで BSRAM 12 ブロック（[WP-07](../../mncore/status/WP-07.md)、[WP-20](../../mncore/status/WP-20.md)）。
- **ビットの番号**: `j` 行の左端の文字が位置 0。Verilog では `jw[425-pos]` が位置 `pos`（契約 §2）。
- **`RUN(start, count)`** はエントリを順に実行する。`STATUS` の停止理由:

  | 値 | 理由 | info |
  | --- | --- | --- |
  | 0 | `OK` | |
  | 1 | `E_RANGE` | エントリ番号 |
  | 2 | `E_UNSUPPORTED` | 欄の番号（`m` 語の欄なら bit 7 が 1） |
  | 3 | `E_DECODE` | `ll` = 10 や、エントリの種類が不正なとき |
  | 4 | `WAIT` | タグ。完了した MV のないタグを待った。公式エミュレータはそこで止まったまま終わる |

- **`ll`**（先頭 2bit）は語全体の実行を決める。
  - 01: 通常。
  - 11: noforward。書き込みはするが、フォワーディングレジスタと `$lbi` を更新しない。
  - 00: nop。何も書かない。ただし wait の欄 `wd` は有効。
  - 10: `E_DECODE` で止まる。
- **`RESET`** で PE の状態（GRF、LM、T、OMR、`$mb` / `$nb`）を 0 にするので、どのプログラムも公式エミュレータと同じ状態から始まる。
  - M2 からはさらに、L1BM、`$lbi`、L2BM、MV のタグ、SDRAM の DRAM / PDM の領域も 0 にする。仮想 PE のデザインでは PE の状態の領域も 0 にする（`SDCLR`）。

**M2 からの `j` 語 1 語の処理**（[WP-37](../../mncore/status/WP-37.md)、`mn_core.v`）:

| 段 | すること |
| --- | --- |
| 1 | `wd` ≠ 0 なら、MV が終わるのを待ってタグを見る。完了が 1 つなら消費して進む。0 なら `WAIT` で止まる。2 つ以上なら `E_UNSUPPORTED wd`（公式は異常終了する） |
| 2 | `ll` = 00 なら `mn_l2bm` に読み飛ばしを伝えて次へ進む。ユニットの範囲を検査し、だめなら何も書かずに `E_RANGE` で止まる。L2BM の部分がある語は、MV が終わるのを待つ（公式は MV を発行の時点で終える） |
| 3 | `mn_mab`（仮想 PE では `mn_vpe` が MAB ごとに順に。6 節）が PE 0〜3 で語を実行する。まず検査だけのパス（4 PE 分の範囲と未対応の検査）、次に通常のパス。通常のパスでは、PE ごとに L1BM へオペランドを渡し、L1BM からの値を受け、`$lbf` を読み書きする |
| 4 | `mn_l2bm` の前半（L1BM を読み、L2BM に書く）→ `mn_l1bm` の確定（L1BM と `$lbi`）→ `mn_l2bm` の確定（L1BM に書く）。公式エミュレータの、語の中の順序に合わせた |
| 5 | L2BM の部分のない語でも、語が通ったことを `mn_l2bm` に伝える（連続する `l2bmdars` の判定に要る） |

`m` 語は `mn_mv` を始動させ、検査の結果（OK、`E_RANGE`、`E_UNSUPPORTED`）を待って次へ進む。転送は裏で続く。

- PE と L1BM だけの語は、転送中も実行してよい。
- `RUN` は、すべての転送が終わってから完了を報告する。

## 4. PE コア

`mn_pe_core` は、PE の 1 ステップを `mn_pe_lsu` の 3 段で実行する（[WP-14](../../mncore/status/WP-14.md)、[WP-20](../../mncore/status/WP-20.md)）。

1. **start**: 4 サイクル分の LM のアドレスを計算し（flat の cycle0〜3 のアドレス欄、`$mb` / `$nb`、T 間接、`j<madpe>`）、すべてのアクセスを縮小した容量と比べる。
   - 範囲外なら何も読み書きせず、`E_RANGE` で止まる。
   - マスクで止まる書き込みも検査する。
2. **READ**: 入力として使うメモリ（GRF0、GRF1、LM0、LM1）をバッファに読む。ステップの中の読み出しは、すべてステップの前の状態を見る。
3. **EXEC**: サイクル 0〜3 について、次の順に処理する。
   - 共有の 128bit のバスでオペランドを集める。
   - 整数 ALU、FP ALU、ベクトル MAU に渡す（`UX` ≥ 1 なら共有の演算器に。7 節）。
   - マスク、ゼロフラッシュ、`$omr` を通して結果を書く。

- **デコーダ**: `mn_dec_j` / `mn_dec_m` は、ISA の定義から `mncore/tools/gen_dec.py` が生成する。手で編集しない（[WP-10](../../mncore/status/WP-10.md)）。
- **別々の演算器**（`UX = 0`）: いずれも、Rust Sim と食い違う所では公式エミュレータに合わせた（[divergences.md](../divergences.md)）。
  - 整数 ALU `mn_alu_int`（[WP-11](../../mncore/status/WP-11.md)）
  - FP ALU `mn_fp_alu` とブロックフロート化 `mn_fp_alu_bfn`（[WP-13](../../mncore/status/WP-13.md)）
  - FMA `mn_fp_fma` とベクトル MAU `mn_mau_vec`（[WP-12](../../mncore/status/WP-12.md)）
- **フォワーディングレジスタ**: `$aluf` / `$mauf` / `$lbf` / `$mreadf` は、PE とサイクルごとに LUT RAM か BSRAM に持つ。
- **速さ**: 27 MHz で、演算器を別々に置いた 1 PE の構成では、実行する 1 語あたり約 33 クロック（[WP-20](../../mncore/status/WP-20.md)）。実機での実行時間は UART の転送が律速。

## 5. MAB: 4 PE で 1 組のデータパスを使う

演算器を別々に置くと、1 PE だけで LUT4 の 71〜75 % を使う。そのため MAB の 4 PE は 1 組のデータパスを共有し、順番に実行する（[`mncore/wp/WP-3x.md`](../../mncore/wp/WP-3x.md)、[WP-30](../../mncore/status/WP-30.md)）。

- **検査だけのパス**: 次のどれかに当たる語では、まず PE 0〜3 を書き込みなしで実行する。
  - 対象: LM を使う語、PE をまたぐ語（`msl` / `msr` / `bfn` / `bfe`）、L1BM / L2BM のユニットか行列 MAU を使う語。
  - このパスで、ほかの PE が要るオペランドを集め、範囲を検査する。
  - どれかの PE が範囲外なら、どの PE も書かずに `E_RANGE` で止まる。
- **通常のパス**: PE 0〜3 が語を実行する。PE をまたぐ命令の結果は受け渡しバッファから取る。
  - `msl` / `msr` の結果は {隣の PE の MSB 側の長語, 0} で、フラグは 0。`$aluf` に入る。
  - `bfn` / `bfe` は 4 PE の値をまとめて変換する。
- **PE の状態**（`VPE = 0`）:
  - 4 PE 分の LM0 / LM1 / GRF0 / GRF1 は、{PE, アドレス} で引く BSRAM に置く（LM 256 長語で 16 ブロック）。
  - T、マスクレジスタ、`$mb` / `$nb` は、`mn_pe_lsu` の中の PE ごとのレジスタ（`NPE = 4`、[WP-35](../../mncore/status/WP-35.md)、[WP-37](../../mncore/status/WP-37.md)）。
- **行列ユニット**（`MAT = 1`、`mn_mab_mat`、[WP-36](../../mncore/status/WP-36.md)）が持つもの:
  - MAB の行列レジスタ X / Y（MAB に 1 つ。リセットで 0。ホストからは見えない）
  - `?mwrite`
  - `?mread` と `$mreadf` のための転置読み出し
  - f / g / h のブロックフロートの `?mfma` / `?mmul`。積は 18×18 の乗算器 1 個で厳密に足し、最後に 1 回だけ丸める。

  倍精度の行列 MAU は実装していない（`E_UNSUPPORTED`）。行列ユニットは 1 MAB で演算器を別々に置く構成にだけあり、M3 にはない。
- **速さ**:
  - 4 PE 分で 1 語あたり約 183 クロック（[WP-37](../../mncore/status/WP-37.md)）。
  - 半精度の行列積の語は約 9,400 クロック（[WP-36](../../mncore/status/WP-36.md)）。

## 6. 仮想 PE: PE の状態を SDRAM に置く

`mn_core` の `VPE = 1`（[WP-34](../../mncore/status/WP-34.md)、[`mncore/rtl/vpe/README.md`](../../mncore/rtl/vpe/README.md)）は、5 節の 4 PE のデータパス 1 組で、1 L1B の 16 MAB（64 PE）までを順に実行する。PE の状態はすべて SDRAM に置くので、LM はチップと同じ 2048 長語まで使える。パラメータは `N_MAB`（1〜16）と `LM_AW`（8〜11）。

- **1 語の実行**: m = 0〜N_MAB−1 の順に、MAB m の 4 PE の文脈を読み込み、その 4 PE で語を実行し（`mn_mab`、`vm` = m）、文脈を書き戻す。
  - データパスが持つのは、1 MAB 分の文脈の作業用の写し（`mn_pe_lsu` の T、`$omr`、`$mb` / `$nb`、`mn_pe_core` のフォワーディングレジスタ）だけ。
  - LM と GRF は写しを持たない。`mn_vpe_store` が `mn_pe_lsu` の読み書きの要求をそのまま SDRAM に出す。
- **語が使うものだけを動かす**: `mn_pe_core` が `cx_use` を出す（T を読む・書く、`$omr<imr>` を読む、`$omr<omr>` を書く、`$mb` / `$nb` を使う、`$aluf` / `$mauf` を読む・書く）。読むものだけを読み込み、読み込んだものか全部を書いたものだけを書き戻す。
- **停止**:
  - `E_UNSUPPORTED` は MAB 0 の検査だけのパスで見つかる（何も書く前）。
  - MAB 1 以降は、データのために要る語（`msl` / `msr` / `bfn` / `bfe`、行列 MAU）でなければ検査だけのパスを省く。
  - `LM_AW` < 11 では、LM を使う語ごとに先に全 MAB を検査する。64 PE のどれかが範囲外なら、どの PE も書かずに止まる。
- **16 MAB の L1BM**: `mn_l1bm` の `BS = 1` は、16 MAB 分のソースバッファ、`$lbf`、`$lbi` を BSRAM に置く（LUT RAM では RAM16SDP4 が 1,536 個要り、デバイスの 648 個を超える）。ユニットの開始は MAB 0 のパスで、確定は最後の MAB の後（3 節と同じ順序）。
- **ホストの口**: RUN の外では、`mn_vpe` のホストエンジンが PE の空間（0x01〜0x05、0x10〜0x13）を SDRAM で直接読み書きする。位置は `n0c0b0m<m>p<p>`。
- **SDRAM の調停**: `mn_vpe_arb` が SDRAM のバスを仮想 PE と MV で分け合う（ラウンドロビン。読み出しの応答は FIFO で要求した側に返す）。

PE の状態の SDRAM の配置（長語アドレス。8 節の DRAM / PDM の後ろ）:

| 範囲 | 大きさ | 内容 | アドレス |
| --- | --- | --- | --- |
| 0xA0000〜0xA7FFF | 2^15 | GRF0 / GRF1 | `GRF_BASE \| {pe[5:0], g, a[7:0]}` |
| 0xA8000〜0xA8FFF | 2^12 | 文脈（PE ごとに 64 長語）: T 0〜7、`$mb` 8、`$nb` 9、`$omr<e>` 16+e、`$aluf` 32〜39、`$mauf` 40〜47 | `CTX_BASE \| {pe[5:0], slot[5:0]}` |
| 0xA9000〜0xBFFFF | | 空き | |
| 0xC0000〜0xFFFFF | 2^18 | LM0 / LM1 | `LM_BASE \| {pe[5:0], l, a[10:0]}` |

`pe` = {MAB m, PE p}。64 PE × (2 × 2048 + 2 × 256 + 64) 長語 = 2.3 MiB（[WP-34](../../mncore/status/WP-34.md)）。

- **費用**: 1 語あたり、仮想 MAB 1 個で 615 クロック、16 個で 3,683 クロック。BSRAM の MAB の M2 は 400（同じ 195 本）。
  - 64 PE では時間の 3 分の 2 が MAB のパスで、その大半は LM / GRF のオペランドを SDRAM から 1 長語ずつ待つ時間。3 分の 1 が文脈の入れ替え（読み込み 12.6 %、書き戻し 20.5 %）（[WP-34](../../mncore/status/WP-34.md)）。
  - 実機の 64 PE では 1 語 2,700〜3,000 クロック（[WP-34](../../mncore/status/WP-34.md)）。
- 入れていないもの: LM / GRF のキャッシュ、メモリをまたぐ読み出しの重ね合わせ、1 MAB で数語をまとめて実行する順序（データの依存の検査が要る）（[WP-34](../../mncore/status/WP-34.md)）。

## 7. 共有の演算器 `mn_ux`（M3）

`mn_ux`（[WP-39](../../mncore/status/WP-39.md)。`mncore/rtl/fpu/mn_ux.v`、マイクロコードは `mncore/rtl/fpu/ux/`）は、別々の演算器を、マイクロコードで動く小さな機械 1 台に置き換える。

- **データパス**: 32bit 幅。LUT RAM のレジスタ 32 本、加減算器、ファネルシフタ、LZC、DSP の 16×16 の乗算器 1 個。1 クロックに 1 マイクロ命令。
- **マイクロコード**: 63bit の命令で、2,048 語のうち 1,965 語を使う。ROM は BSRAM 7 ブロック（`mn_ux_rom.v` は `ucode.py` から `gen_rom.py` が生成する）。
  - シフト量と即値の下位 6bit は同じ欄を使う。両方を使う命令がないことはアセンブラが確かめる。
  - 入口: MAU（743 語。丸めの共通部を含む）、ALU（FP と整数で 460）、`bfn` / `bfe`（298）、`imm`（14）、L1BM / L2BM の縮約の出力 1 長語（約 440）。
- **実行するもの**: ベクトル MAU（d / f / h の FMA、mul、add、passa）、FP ALU の全命令（rsqrt、floor / ftoi、pack、relu / lrelu、max / min）、`bfn` / `bfe`、整数 ALU と `imm`、L1BM と L2BM の縮約。
  - 各演算の規則（FMA の位置合わせの格子、1 回の丸め、縮約の網の段ごとの丸め）を命令列で書き、全単体ベクタで確かめた: MAU / FP / FP ALU / bfn 267,138 行、整数 ALU 131,671 行、縮約 186,396 行。`ux.py` の参照モデルと RTL の両方で一致（[WP-39](../../mncore/status/WP-39.md)）。
- **使う側**:
  - `mn_pe_core` は、語が使うポート（x / y、a / b / c）を 1 クロックに 1 長語ずつ演算器のレジスタに集め、サイクルごとに ALU のジョブと MAU のジョブを実行する。
  - `mn_mab` は `bfn` / `bfe` の入力（4 PE × 4 サイクル）を LUT RAM に集め、サイクルごとに 1 ジョブを実行する。
  - L1BM の縮約は L1BM の確定のときに、L2BM の縮約は語の PE のパスの後に実行する。そのときは PE の語が終わっているので、演算器はすべて空いている。演算器は L1BM のソースバッファ（BSRAM）を自分で読む。
- **段階**（`mn_core` / `mn_vpe` / `mn_mab` / `mn_pe_core` のパラメータ `UX`）: 0 は演算器を別々に置く（既定。前のデザインは変わらない）。1 は FP ALU + MAU + bfn。2 はさらに整数 ALU。3 はさらに仮想 PE の L1BM / L2BM の縮約（`mn_l1bm` / `mn_l2bm` の `RRN = 3`）。
- **ジョブの長さ**（クロック）: MAU の 1 スロットは d で約 85、f で約 170、h で約 330。FP ALU は 30〜200。`bfn` / `bfe` は 1 サイクル 200〜1,270。整数 ALU は平均 87。L1BM の縮約の出力 1 長語は 709（4 入力、f の fadd、2 レーン）〜8,139（h の fadd、4 レーン）で、専用の網では 1 レーン 100 前後（[WP-39](../../mncore/status/WP-39.md)）。
- **速さ**: 64 PE で、1 語あたりのクロックは演算器を別々に置いた場合の 6.43 倍。整数 + MAU の語は 7.99 倍、整数 + FP + MAU の語は 9.09 倍、L1BM / L2BM / MV だけの語は 1.13 倍。語のほかの部分が短い構成ほど比が大きい: 4 PE で 8.41 倍、1 PE で 11.69 倍（[WP-39](../../mncore/status/WP-39.md)）。実機では UART が律速なので、遅さはほとんど見えない。

## 8. L1BM、L2BM、MV、SDRAM

**L1BM**（`mn_l1bm`、[WP-31](../../mncore/status/WP-31.md)、[`mncore/rtl/l1bm/README.md`](../../mncore/rtl/l1bm/README.md)）:

- 1024 長語の L1BM（BSRAM 4）、折り返しのレジスタ `$lbi`、`$lbf` を持つ。
- 縮約（RRN）: 1 MAB 専用の小さな網（`RRN = 2`、M2）、16 MAB 用の一般の網（`RRN = 1`、演算器を別々に置く 64 PE のデザイン）、共有の演算器（`RRN = 3`、M3。1 ジョブで出力の長語 1 つを縮約する）（[WP-39](../../mncore/status/WP-39.md)）。
- L1BM と `$lbi` は全 PE が終わった後の確定でだけ書く。そのため、語の中の読み出しはすべて語の前の状態を見る。
- `isel` = 111 の PE → L1BM のオペランドは `$lbf`（[WP-37](../../mncore/status/WP-37.md)）。
- 16 MAB（`BS = 1`）では、ソースバッファ、`$lbf`、`$lbi` を BSRAM に置く（6 節）。

**L2BM**（`mn_l2bm`、[WP-32](../../mncore/status/WP-32.md)、[`mncore/rtl/l2bm/README.md`](../../mncore/rtl/l2bm/README.md)）:

- 2048 長語の L2BM（BSRAM 8）、L2BM 命令の 9 形式、L1B の集合に対する縮約（M3 では共有の演算器で）を持つ。
- DAR と DAR バッファは入れない（`DAR = 0`。BSRAM 3 の節約）。
  - そのため `l2bmdars` / `l2bmdarw` は `E_UNSUPPORTED` で止まり、MV の間接参照は DAR を 0 として読む。
  - `$di` を使うコーパスの 19 本には、`DAR = 1` のビットストリームが要る（[WP-33](../../mncore/status/WP-33.md)）。

**MV**（`mn_mv`、[WP-33](../../mncore/status/WP-33.md)、[`mncore/rtl/mv/README.md`](../../mncore/rtl/mv/README.md)）:

- `m` 語を解読する。`assemble3` は出さないが公式エミュレータは動かす 4 つの形にも対応する。
- 16 長語のチャンク単位で、LUT RAM のバッファを通して転送する。縮約と DRAM の間接参照も行う。
- 256 個のタグを数える（「完了して、まだ wait していない数」が 0、1、2 以上）。
- L2BM と SDRAM の間の転送は、コアのクロックで 1 長語あたり約 2.3〜2.8 クロック。

**SDRAM**（`sdr_bus64` + `sdr_ctrl`、[WP-05](../../mncore/status/WP-05.md)、[`mncore/rtl/sdram/README.md`](../../mncore/rtl/sdram/README.md)）:

- パッケージ内の 64 Mbit の SDR SDRAM を、2^20 長語として使う。1 長語は 32bit の列 2 つのバースト。
- 54 MHz、CL2、位相 11、`cfg_rdx` = 1 で動かす。
  - この設定は実機で全域試験を通った（[WP-05](../../mncore/status/WP-05.md)）。
  - 99 MHz は、全体のデザインでは配置配線の後に届かなかった（[WP-37](../../mncore/status/WP-37.md)）。
- コア側は単一クロック。`sdr_bus64` が非同期 FIFO で SDRAM のクロックに乗せ換える。
- FPGA の構成（ビットストリームの読み込み）の間、SDRAM はリフレッシュされない（1 回の切り替えで 12.6 Mbit 中 3 ビットが化けた）。切り替えをまたいで残すデータは、ホストが持つか、出ていくビットストリームが SDRAM を self refresh に入れる（[WP-38](../../mncore/status/WP-38.md)）。

| SDRAM の長語アドレス | 大きさ | 用途 |
| --- | --- | --- |
| 0x00000〜0x7FFFF | 2^19 長語（4 MiB） | グループ 0 の DRAM（`DRAM_DEPTH`） |
| 0x80000〜0x9FFFF | 2^17 長語（1 MiB） | グループ 0 の PDM（`PDM_DEPTH`） |
| 0xA0000〜0xFFFFF | 3 MiB | 仮想 PE の PE の状態（6 節） |

この深さに、コーパスが触る範囲がすべて入る（DRAM は最大 208,064 長語、PDM は最大 32,768 長語。[WP-33](../../mncore/status/WP-33.md)）。

## 9. ビットストリーム

ボードのトップはコアを共有し、パラメータでユニットを選ぶ。`INFO` がデザイン ID とユニットを報告する（2 節）。デザイン ID は契約 §7 で決めている。

| デザイン ID | トップ（ディレクトリ） | 作ったビットストリーム | PE、LM | ユニット | 出典 |
| --- | --- | --- | --- | --- | --- |
| 0x02 | `mn_top_1pe`（`mncore/fpga/top_1pe`） | M1（`FPALU=3`）、`FPALU=0`、PE の全ユニット（`FPALU=1`） | 1、512 | 整数 ALU、MAU、FP ALU の一部 | [WP-21](../../mncore/status/WP-21.md)、[WP-35](../../mncore/status/WP-35.md) |
| 0x03 | `mn_top_mab`（`mncore/fpga/top_mab`） | A（MAU）、B（`FPALU=3`、bfn）、行列（bfn、`MAT=1`） | 4、256 | 整数 ALU と、ユニットの 1 群 | [WP-30](../../mncore/status/WP-30.md)、[WP-36](../../mncore/status/WP-36.md) |
| 0x04 | `mn_top_m2`（`mncore/fpga/top_m2`） | M2a、M2a-R（`REPLICA=1`） | 4、256 | 整数 ALU、L1BM、L2BM、MV | [WP-37](../../mncore/status/WP-37.md) |
| 0x05 | `mn_top_multi`（`mncore/fpga/multi`、`set.json`） | M2a、M2aR、MAU、MAUF3、L1MAU | 4、256 | プログラムの区間ごとに 1 本。`mnrun.py` が切り替える | [WP-38](../../mncore/status/WP-38.md) |
| 0x06 | `mn_top_vpe`（`mncore/fpga/top_vpe`） | V64、V64L1（`M2=1 L2MV=0`） | 仮想 64、2048 | 整数 ALU。V64L1 はさらに 16 MAB の L1BM | [WP-34](../../mncore/status/WP-34.md) |
| 0x07 | `mn_top_m3`（`mncore/fpga/top_m3`） | **M3** | 仮想 64、2048 | 行列を除く全ユニットを `mn_ux`（`UX = 3`）で: 整数 ALU、FP ALU、MAU、bfn、L1BM、L2BM、MV | [WP-39](../../mncore/status/WP-39.md) |

- `mn_top_multi` は PDM / DRAM を `RESET` コマンドでだけ消し、構成では消さない（切り替えをまたいで残すため）。SDRAM の制御器を持たないメンバーは、SDRAM を self refresh に入れる。
- V64 / V64L1 は、`mn_top_vpe` がまだ 0x05 を返していたときに作った。作り直すと 0x06 を返す（契約 §7）。
- 各ビットストリームの LUT4 と Fmax の実測は [README.md の Results](../../README.md#results) にある。

ボードのトップのユニットのパラメータ:

| パラメータ | 値 |
| --- | --- |
| `FPALU` | 0 は FP ALU なし。1 は全部。2 は floor / ftoi なし。3 はさらに fmax / fmin なし（relu、lrelu、rsqrt は残る） |
| `MAU` | ベクトル MAU（FMA、DSP 8）の有無 |
| `BFN` | ブロックフロート化 `bfn` / `bfe`（4 PE が要る） |
| `MAT` | 行列ユニット（1 MAB だけ） |
| `REPLICA` | 存在しない MAB / L1B に複製規則を使う |
| `M2`、`L2MV` | L1BM + L2BM + MV。`L2MV = 0` は L1BM のユニットだけを残す |
| `VPE`、`N_MAB`、`LM_AW` | 仮想 PE（6 節） |
| `UX` | 共有の演算器（7 節） |

**ビットストリームをまたいで実行する**（`mncore/tools/host/mnrun.py`、`mnplan.py`、[WP-38](../../mncore/status/WP-38.md)）:

1. 計画は各語の欄を読み、語が要るユニットと、ホストが引き継げない状態（`$aluf`、`$mauf`、`$lbf`、`$lbi`、行列レジスタ）を求める。
2. 後ろ向きの生存解析で、その状態が生きていない境目を求め、1 本のメンバーで実行できる最少の区間に貪欲に分ける。
3. 実行器は区間ごとにメンバーを SRAM に書き込み、PE の状態（GRF0 / GRF1 / LM0 / LM1 / T / OMR / `$mb` / `$nb`）、L1BM、L2BM、MV のタグをホスト経由で引き継ぐ。構成で SDRAM のビットが化けうるので、PDM / DRAM への書き込みは、それを使う MV の語の直前まで保留する。
4. どのメンバーも持たないユニットを要る語は、1 本のビットストリームのときと同じく `E_UNSUPPORTED` で止まる。

M3 では、行列のプログラムを除いて、切り替えは要らない。

## 10. 縮小トポロジ

契約 §3 で定めた。Rust Sim は同じ意味を `third_party/mncore/viz/core/docs/topology.md` で定義している（[WP-06](../../mncore/status/WP-06.md)）。

| パラメータ | MN-Core 2 | M2 のビットストリーム | M3 |
| --- | --- | --- | --- |
| グループ（PDM / DRAM / DAR を持つ） | 4 | 1（グループ 0） | 1（グループ 0） |
| チップあたりの L2B / L2B あたりの L1B / L1B あたりの MAB / MAB あたりの PE | 8 / 8 / 16 / 4 | 1 / 1 / 1 / 4 | 1 / 1 / 16 / 4 |
| PE あたりの LM0 / LM1 | 2048 長語 | 256 長語 | 2048 長語 |
| PE あたりの GRF0 / GRF1 | 256 長語 | 256 長語 | 256 長語 |
| L1BM / L2BM | 8192 / 32768 長語 | 1024 / 2048 長語 | 1024 / 2048 長語 |
| グループあたりの PDM / DRAM | 2^19 / 2^29 長語（4 MiB / 4 GiB） | 2^17 / 2^19 長語（1 MiB / 4 MiB） | M2 と同じ |

- **座標**: 実装したのは、チップの順で最初のユニット。PE は `n0c0b0m0p0`〜`n0c0b0m15p3`（M2 は `m0p3` まで）、L1B は `n0c0b0`、L2B は `n0c0`、グループは 0。
  - `$peid`、`$l1bid`、`$l2bid`、`$mabid`、`$subpeid` はチップ上の値を返す。
- **容量**: アドレスはまずチップの大きさで折り返し（MV では L2BM 2^15、PDM 2^19、DRAM 2^29 長語）、その後で縮小した容量と比べる。
  - 実際に行うアクセスだけを検査する。`assemble3` は使わないアドレス欄にも値を置くので、欄の値だけでは判定しない。
  - マスクで止まる書き込みも検査する。
  - 範囲外なら、エントリ番号を付けて `E_RANGE` で止まる。その語は、実装したどの PE も何も書かない。
- **存在しないユニット**（ほかの MAB、L1B、L2B、グループ）:
  - そこへの転送は捨てる。
  - **ゼロ規則**（既定）: そこから受け取る縮約・結合の入力は、単位元ではなく値 0 とする。L1BM の結合では、存在しない MAB の位置に 0 を書く。
    - 例外として、`l2bmr` の命令が指定した集合の外の L1B は、チップと同じく単位元を送る。
  - **複製規則**（`REPLICA = 1`、[WP-37](../../mncore/status/WP-37.md)）: 存在しない MAB m を MAB `m mod N_MAB` の、存在しない L1B b を L1B `b mod N_L1B` の複製とみなす。
    - 縮約・結合・`l2bmi` の入力と `$lbi` の読み出しは、複製元の値を使う。存在しないユニットへの書き込みは捨てる。
    - n 個の同じ値の縮約は、1 つの値から作る。fadd は指数に log2 n を足す（正確で、丸めは 1 回）。iadd は n 倍。max / min / band / bor はそのまま。and / or は、値が 0 でなければ 1。
- **どの正解と比べるか**:
  - 公式エミュレータは常に 4096 PE で実行し、実装した部分をダンプから切り出す。
  - データの移動が実装したユニットの中で閉じるなら、どちらの規則でも、この切り出しが正解になる（「pass b」）。
  - そうでなければ、ゼロ規則の正解は縮小トポロジで実行した Rust Sim（「pass c」、`mncore/sim/regress/topo_rs`）。Rust Sim と公式が食い違うと分かっている命令では、RTL は公式の規則に合わせる。
  - 複製規則の正解は公式の切り出し。一致するのは、全ユニットが同じデータを持つプログラムだけ。
  - 16 MAB が実物になると、L1BM の縮約・結合に存在しないユニットが関わらない。1 MAB で pass c だった M2 の 43 本が、64 PE では pass b になる（[WP-34](../../mncore/status/WP-34.md)）。

## 11. 資源の内訳

ビットストリームごとの合計は [README.md の Results](../../README.md#results) にある。「LUT 換算」は LUT + ALU + 8 × RAM16SDP4。nextpnr は RAM16SDP4 1 個を LUT 8 個分の場所として数えるため（[WP-21](../../mncore/status/WP-21.md)）。nextpnr の LUT4 は、さらに桁上げ鎖 1 本あたり約 1.9 多い（[WP-39](../../mncore/status/WP-39.md)）。

### M3

配置配線の後（`mncore/fpga/top_m3/logs/summary_m3.txt`、[WP-39](../../mncore/status/WP-39.md)）: LUT4 15,419 / 20,736（74.4 %）、ALU 1,868、DFF 5,792（37 %）、RAM16SDP4 283 / 648（44 %）、BSRAM 46 / 46、MULT18X18 1 / 48、コア 37.98 MHz、SDRAM のクロック 92.75 MHz。yosys では LUT 換算 15,141（73.0 %）。

共有化で載るようになった経過（M3 の構成の yosys の LUT 換算、[WP-39](../../mncore/status/WP-39.md)）:

| 段階 | LUT 換算 | 20,736 に対する割合 |
| --- | ---: | ---: |
| 演算器を別々に（`UX = 0`） | 27,102 | 130.7 % |
| `UX = 1`: FP ALU、MAU、bfn を共有の演算器で | 19,192 | 92.6 % |
| `UX = 2`: さらに整数 ALU | 17,723 | 85.5 % |
| `UX = 3`: さらに縮約（1 ジョブ 1 レーン） | 16,111 | 77.7 % |
| 縮約を 1 ジョブで出力の長語 1 つに（`mn_l1bm` の写しとレーンの処理が不要に） | 15,404 | 74.3 % |
| さらに L2BM の縮約も | 15,309 | 73.8 % |
| `mn_vpe_ctx` の桁上げ鎖をなくす（比較を論理で。yosys の `equiv_induct` で等価を証明） | **15,141** | **73.0 %** |

BSRAM（46 のうち 46）: 命令メモリ 12、ホストのインタフェース 3、16 MAB の L1BM（L1BM、ソースバッファ、`$lbf`、`$lbi`）16、L2BM 8、マイクロコードの ROM 7。V64（15 ブロック: 命令メモリとホストのインタフェース）、V64L1（31 ブロック: L1BM のユニットを含む）（[WP-34](../../mncore/status/WP-34.md)）と、ROM の 7 ブロック（[WP-39](../../mncore/status/WP-39.md)）から求めた。

主なモジュールの LUT 換算（`mn_top_m3` を階層を残して合成したもの。yosys `synth_gowin -nowidelut -noflatten`、`mncore/sim/tb/ux/synth_hier.py` と同じ方法。各モジュール自身のセルで、モジュールは 1 回ずつ数える。この文書のために実行した。[WP-42b](../../mncore/status/WP-42b.md)）。モジュールの境をまたぐ最適化がないので合計は 15,141 ではなく 16,242 になる。割合を見るのに使う。

| 部分 | モジュール | LUT 換算 |
| --- | --- | ---: |
| PE の記憶の順序制御（4 PE） | `mn_pe_lsu`、`mn_pe_agen`、`mn_pe_treg` | 3,062 |
| PE コア（収集、フォワーディング、制御） | `mn_pe_core`、`mn_alu_rnd`、`mn_alu_cls`、`mn_dec_j` | 2,568 |
| ホストのインタフェース | `brd_host_if`、`brd_uart_rx`、`brd_uart_tx`、`brd_fifo` | 1,758 |
| 共有の演算器 | `mn_ux` と、その LUT RAM のレジスタ | 1,687 |
| MV | `mn_mv`、`mn_mv_red`、`mn_mv_tags` | 1,329 |
| MAB と仮想 PE の制御 | `mn_mab`、`mn_mab_mem`、`mn_vpe`、`mn_vpe_ctx`、`mn_vpe_arb`、`mn_vpe_store` | 1,293 |
| L2BM | `mn_l2bm` | 971 |
| `mn_core`（命令メモリ、順序制御、消去、ホストの空間） | `mn_core` | 966 |
| L1BM（16 MAB、縮約は `mn_ux` で） | `mn_l1bm` | 962 |
| SDRAM | `sdr_ctrl`、`sdr_afifo`、`sdr_bus64`、`sdr_tmr` | 858 |
| そのほかの LUT RAM | `mn_ux` の外の `mn_ram_lut` | 729 |
| ボードのトップ | `mn_top_m3` | 59 |

余裕は小さい: 75 % まで LUT4 133、BSRAM の残り 0、マイクロコードの残り 83 語（[WP-39](../../mncore/status/WP-39.md)）。

### M2

以下は M2 の内訳（[WP-37](../../mncore/status/WP-37.md)）で、yosys の `synth_gowin -nowidelut` による。

M2a の BSRAM（46 のうち 43）:

| 用途 | ブロック |
| --- | ---: |
| 命令メモリ（448 bit × 512） | 12 |
| 4 PE の記憶（LM0 / LM1 / GRF0 / GRF1、各 256 長語） | 16 |
| L1BM（1024 長語） | 4 |
| L2BM（2048 長語） | 8 |
| ホストのインタフェース（`brd_host_if` の FIFO と受信バッファ） | 3 |

主な部品の LUT 換算（MAU を含む M2 の構成を、階層を残して合成したもの。[WP-37](../../mncore/status/WP-37.md)）:

| 部品 | LUT 換算 |
| --- | ---: |
| `mn_pe_lsu`（PE の記憶の順序制御、4 PE） | 2,611 |
| `mn_fp_fma`（ベクトル MAU の FMA） | 2,471 |
| `mn_l1bm` | 1,765 |
| `mn_pe_core`（収集、フォワーディング、制御） | 1,430 |
| `brd_host_if` | 1,372 |
| `mn_alu_int` | 1,366 |
| `mn_mv`（縮約とタグの部品を含めると 1,329） | 1,132 |
| `mn_l2bm` | 1,131 |
| `mn_mau_vec`（FMA を除いた自身の論理） | 1,062 |
| `mn_core`（命令メモリの組み立て、順序制御、消去、ホストの空間） | 1,003 |
| SDRAM（`sdr_ctrl`、FIFO、`sdr_bus64`） | 約 860 |
| `mn_fp_mul53` | 453 |

- M2a に MAU を足すと LUT 換算で約 5,000 増える。そのため MAU を含む M2 は載らない。
- 複製規則は +538（[WP-37](../../mncore/status/WP-37.md)）。
- 行列ユニットは、ボードのトップで +2,379〜2,763、BSRAM +3、DSP +1（[WP-36](../../mncore/status/WP-36.md)）。
- FP ALU は約 2,200（floor / ftoi なしで約 1,200）、ブロックフロート化は約 3,500（[WP-35](../../mncore/status/WP-35.md)、[WP-30](../../mncore/status/WP-30.md)）。
- ベクトル MAU は、48 個の 18×18 乗算器のうち 8 個を使う（[WP-12](../../mncore/status/WP-12.md)）。M3 は 1 個。

## 12. 検証の流れ

- **ユニット単位**: `mncore/vecgen`（Rust。Rust Sim をブラックボックスとして実行する）が `.vec` を作る。
  - Rust Sim が公式エミュレータと食い違う行は、公式の出力に置き換える。
  - RTL のテストベンチがこれを読む。
  - 小さな固定サンプルは `mncore/sim/vectors_fixed/` にコミットしている（[WP-03](../../mncore/status/WP-03.md)）。
  - 共有の演算器は、ビット単位の参照モデルでも確かめる（`mncore/rtl/fpu/ux/test_ucode.py`、[WP-39](../../mncore/status/WP-39.md)）。
- **直接試験**: 各ユニットに、期待値を公式エミュレータから取った `.vsm` の試験がある。
  - 台本（`fixed/*.scr`、`*.tst`）として保存しているので、`python mncore/tools/simrun.py <unit>` には WSL も公式ツールも要らない。
- **コーパスの回帰**: `mncore/sim/regress/run.py` が、比べられるコーパスの本を、公式エミュレータ（キャッシュする）、縮小トポロジの Rust Sim（M2 から）、RTL で実行し、正規化ダンプ（`.ndmp`、契約 §4）で比べる。
  - `all.py` が 8 構成を実行する（`--quick` は、コーパスの群と結果の分類ごとに最短の本）。WSL の Verilator でも iverilog でも結果は同じ（[WP-43](../../mncore/status/WP-43.md)）。
  - 公式 / Rust の結果のキャッシュがなければ、止まって作り方を表示する。
- **一致率**: `mncore/sim/regress/conformance.py` が、コミット済みの表とログから [conformance.md](conformance.md) を作り、不一致をすべて分類する。`--check` は文書が古ければ失敗する（[WP-40](../../mncore/status/WP-40.md)）。
- **実機**: `mncore/fpga/*/hwrun.py` と `mnrun.py regress` は同じ入力を実機で実行し、同じ構成の RTL シミュレーションと結果が同じかも確かめる。
- **変異試験**: コア、MAB、行列、仮想 PE、デコーダのテストベンチの `mutate.py` が誤りを入れ、試験がすべてを見つけることを確かめる（[WP-37](../../mncore/status/WP-37.md)、[WP-34](../../mncore/status/WP-34.md)）。
