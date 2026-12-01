# FPGA ツールのインストール先

Windows x64 版の OSS CAD Suite を、この PC のユーザー領域に展開した。[公式リリース 2026-11-23](https://github.com/YosysHQ/oss-cad-suite-build/releases/tag/2026-11-23)

```text
C:\Users\Wogikaze\AppData\Local\Programs\oss-cad-suite
```

PowerShell では `$env:LOCALAPPDATA\Programs\oss-cad-suite` で参照できる。

| ツール | バージョン | インストール先からの相対パス |
| --- | --- | --- |
| Yosys | `0.71+77` | `bin\yosys.exe` |
| nextpnr-himbaechel | `0.11.1-121-g15b77f5f` | `bin\nextpnr-himbaechel.exe` |
| openFPGALoader | `1.2.0` | `bin\openFPGALoader.exe` |
| gowin_pack | OSS CAD Suite 同梱 | `bin\gowin_pack.exe` |

ユーザーの `PATH` に `oss-cad-suite\bin` と `oss-cad-suite\lib` を登録済み。新しい PowerShell から各コマンドを直接実行できる。`OPENFPGALOADER_SOJ_DIR` はインストール先の `share\openFPGALoader` を指している。

USB ドライバーの設定に使った Zadig 2.9 の実行ファイルは `%LOCALAPPDATA%\Programs\Zadig\zadig-2.9.exe` にある。

## Verilator（回帰の高速化、WP43）

Windows には C++ コンパイラがないので、Verilator は **WSL の Ubuntu** で動かす（`mncore/sim/verilator/vl.py` が `wsl -d Ubuntu -- ...` で呼ぶ）。Linux で直接使う場合は WSL を通さずに同じ手順で動く。

- 使うのは **OSS CAD Suite の Linux 版**（Windows 版と同じ 2026-11-23、Verilator `5.055 devel rev v5.054-356-ga53cbcd6f`）。sudo は要らない。
- Ubuntu 24.04 の `verilator` パッケージ（5.020）は古い。`mn_vpe.v` の `/*verilator lint_off PROCASSINIT*/` を知らず、エラーで止まる。`vl.py` は 5.030 より古い版を使わない。
- C++ のコンパイルには WSL の `g++`（13.3）と `make` を使う。`ccache` があれば使う。

展開のしかた（WSL の中、約 750 MB のダウンロード、展開後 約 2.5 GB）:

```bash
mkdir -p ~/opt/dl && cd ~/opt/dl
curl -L -o oss-cad-suite-linux-x64-20261123.tgz \
  https://github.com/YosysHQ/oss-cad-suite-build/releases/download/2026-11-23/oss-cad-suite-linux-x64-20261123.tgz
mkdir -p ~/opt/oss-cad-suite-20261123
tar xzf oss-cad-suite-linux-x64-20261123.tgz -C ~/opt/oss-cad-suite-20261123
~/opt/oss-cad-suite-20261123/oss-cad-suite/bin/verilator --version
```

- `vl.py` は `~/opt/oss-cad-suite*/oss-cad-suite/bin/verilator` のうち最も新しいものを使う。別の場所なら Windows 側の環境変数 `NANO20K_VERILATOR` に Linux のパスを入れる。
- WSL の `PATH` には Windows のディレクトリ（`/mnt/c/...`）が入っていて、Windows 版の `verilator` も見える。`vl.py` はこれを使わない（探すのも遅い）。
- 確認: `.venv\Scripts\python.exe mncore\sim\verilator\vl.py check`（Verilator、g++、ccache、コア数を出す）。
- ビルドは `$HOME/.cache/nano20k/verilator/<鍵>/Vtb`（WSL 側）に残る。鍵は Verilator の版、フラグ、define、全ソースの中身のハッシュ。古いものは消してよい（1 つ約 1 MB）。
- 設定（Windows 側の環境変数）: `NANO20K_WSL_DISTRO`（既定 `Ubuntu`）、`NANO20K_VL_CACHE`（WSL 側のキャッシュの場所）、`NANO20K_VL_OPT`（モデルの C++ の最適化、既定 `-O2`）。

使い方は `mncore/sim/regress/README.md`。
