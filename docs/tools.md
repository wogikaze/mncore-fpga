# Tools and machine settings

What the scripts expect on the machine, and the environment variables that change it. Japanese: [ja/tools.md](ja/tools.md).

No script holds an absolute path of the development machine. Paths come from the repository's own location, from the standard Windows variables (`LOCALAPPDATA`, `USERPROFILE`), or from the variables below, each with a default. The defaults are in [`mncore/tools/sitepaths.py`](../mncore/tools/sitepaths.py). Run `python mncore/tools/sitepaths.py` to print what this machine resolves to.

## FPGA tools (OSS CAD Suite, Windows)

Developed with the Windows x64 build of [OSS CAD Suite, release 2026-11-23](https://github.com/YosysHQ/oss-cad-suite-build/releases/tag/2026-11-23), unpacked to `%LOCALAPPDATA%\Programs\oss-cad-suite` (in PowerShell: `$env:LOCALAPPDATA\Programs\oss-cad-suite`).

| Tool | Version | Path in the installation |
| --- | --- | --- |
| Yosys | `0.71+77` | `bin\yosys.exe` |
| nextpnr-himbaechel | `0.11.1-121-g15b77f5f` | `bin\nextpnr-himbaechel.exe` |
| openFPGALoader | `1.2.0` | `bin\openFPGALoader.exe` |
| gowin_pack | bundled | `bin\gowin_pack.exe` |
| iverilog, verilator_bin | bundled | `bin\` |

- Put `oss-cad-suite\bin` and `oss-cad-suite\lib` on the user `PATH`. Shells started before that do not see them; `mncore/tools/simrun.py`, the `build.py` scripts and `mnrun.py` then add `%LOCALAPPDATA%\Programs\oss-cad-suite\bin` themselves. A different installation directory has to be on `PATH`.
- In a PowerShell started before the change: `$env:PATH = "$env:LOCALAPPDATA\Programs\oss-cad-suite\bin;$env:LOCALAPPDATA\Programs\oss-cad-suite\lib;$env:PATH"`.
- `OPENFPGALOADER_SOJ_DIR` points to `share\openFPGALoader` of the installation.
- The USB driver of the board's JTAG interface was set with Zadig 2.9.
- `.vscode/settings.json` adds a terminal profile that runs `${env:LOCALAPPDATA}\Programs\oss-cad-suite\environment.bat`.
- The committed place-and-route logs (`mncore/fpga/*/logs/nextpnr_*.log`) write the installation directory as `<oss-cad-suite>`. Before committing a new log, run `python mncore/tools/scrub_paths.py <log>`: it replaces the prefixes of this machine (the OSS CAD Suite installation, the repository, the user profile) with `<oss-cad-suite>`, `<repo>` and `<home>`, and changes nothing else. `--check` only reports.

## Verilator (in WSL, WP43)

Windows has no C++ compiler here, so the regression runs Verilator in **WSL (Ubuntu)**: `mncore/sim/verilator/vl.py` calls `wsl -d <distro> -- ...`. On Linux the same code runs without WSL.

- Use the **Linux build of OSS CAD Suite** (the same 2026-11-23 release, Verilator `5.055 devel rev v5.054-356-ga53cbcd6f`). It needs no sudo.
- The `verilator` package of Ubuntu 24.04 (5.020) is too old: it does not know the `/*verilator lint_off PROCASSINIT*/` in `mn_vpe.v` and stops. `vl.py` does not use versions older than 5.030.
- The C++ compile uses `g++` (13.3) and `make` of the distribution, and `ccache` if it is there.

Installation inside WSL (about 750 MB to download, 2.5 GB unpacked):

```bash
mkdir -p ~/opt/dl && cd ~/opt/dl
curl -L -o oss-cad-suite-linux-x64-20261123.tgz \
  https://github.com/YosysHQ/oss-cad-suite-build/releases/download/2026-11-23/oss-cad-suite-linux-x64-20261123.tgz
mkdir -p ~/opt/oss-cad-suite-20261123
tar xzf oss-cad-suite-linux-x64-20261123.tgz -C ~/opt/oss-cad-suite-20261123
~/opt/oss-cad-suite-20261123/oss-cad-suite/bin/verilator --version
```

- `vl.py` uses the newest `~/opt/oss-cad-suite*/oss-cad-suite/bin/verilator`. Elsewhere, set `NANO20K_VERILATOR` (on the Windows side) to its Linux path.
- The `PATH` inside WSL also holds the Windows directories (the drives under the WSL mount point), where the Windows `verilator` is visible. `vl.py` leaves them out (they are also slow to search).
- Check: `python mncore/sim/verilator/vl.py check` (Verilator, g++, ccache, cores).
- Builds stay in `$HOME/.cache/nano20k/verilator/<key>/Vtb` on the Linux side. The key hashes the Verilator version, the flags, the defines and every source. Old ones can be deleted (about 1 MB each).

Usage: [`mncore/sim/regress/README.md`](../mncore/sim/regress/README.md) (Japanese).

## Official tools (WSL)

`assemble3` and `gpfn3_package_main` (the 2024 MN-Core Challenge distribution, judge v20240826) are **not part of this repository and must never be committed or redistributed** (contract §9). They are x86-64 Linux binaries. The scripts only call them, inside WSL, to make reference results and `.asm` inputs. Building and loading bitstreams does not need them, and neither do `simrun.py`, `all.py` with a filled cache, or the demos with `--no-official`.

Where the scripts look for them (the directory that holds both binaries, as WSL sees it):

1. `MNCORE_EMUENV`, if set. The older names `MNCORE_EMU_DIR_WSL` (golden tools) and `MNCORE_EMU_DIR` (vecgen) are still read. A leading `~` means the WSL home.
2. `$HOME/mncore/judge/judge-py/mncore2_emuenv` in WSL.
3. `$HOME/*/mncore/judge/judge-py/mncore2_emuenv` in WSL (one level below the home; the first match in name order).

Places 2 and 3 are what a clone of [wogikaze/mncore](https://github.com/wogikaze/mncore) in the WSL home (or in a directory of it) gives after its `bash setup_judge.sh`, which downloads and unpacks the judge into `judge/`. With the tools anywhere else, set `MNCORE_EMUENV`:

- In WSL (scripts started by hand): `export MNCORE_EMUENV=/path/to/mncore2_emuenv`.
- On Windows (for the Python tools, which pass it to their WSL commands): `setx MNCORE_EMUENV /path/to/mncore2_emuenv`. Add `MNCORE_EMUENV` to `WSLENV` as well if other WSL commands should see it.

The scripts that run in WSL (`mncore/tools/golden/wsl_official.sh`, `mncore/sim/tb/*/emu_batch.sh`, `mncore/sim/tb/mat/emu_asm_batch.sh`, `mncore/tools/mnisa/assemble_corpus.sh`, `mncore/tools/probe_bits.sh`, `mncore/vecgen/scripts/run_official.sh`) do the same search. `assemble_corpus.sh` and `probe_bits.sh` also take `ASSEMBLE3`, the path of the `assemble3` binary itself.

On Windows with `core.autocrlf=true`, the `.vsm` files of the submodule are checked out with CRLF, which `assemble3` rejects. The scripts strip CR before calling it.

## Rust

`cargo` builds the reference dumpers that link the Rust simulator of the submodule: `mncore/golden_rs` (`golden_dump`), `mncore/sim/regress/topo_rs` (`topo_dump`) and `mncore/vecgen`. On Windows the scripts use `%USERPROFILE%\.cargo\bin\cargo.exe` when it exists, else `cargo` on `PATH`.

## Environment variables

Set on the side that starts the scripts (Windows, or Linux). None is needed on the development setup described above.

| Variable | Default | Used by |
| --- | --- | --- |
| `NANO20K_BOARD_LOCK` | `mncore/.board.lock` of the main checkout (from a git worktree: of the checkout it belongs to) | the board lock of contract §9: `mncore/fpga/*/hwrun.py`, `hello_hw.py`, `hwspeed.py`, `sdram_test/run_test.py`, `mncore/tools/host/mnrun.py`, `mncore/demo/*.py`. The hardware scripts that only check for it take `--no-lock-check` |
| `MNCORE_EMUENV` | the search above (older names `MNCORE_EMU_DIR_WSL`, `MNCORE_EMU_DIR`) | every call of the official tools |
| `ASSEMBLE3` | `$MNCORE_EMUENV/assemble3` or the search above | `mncore/tools/mnisa/assemble_corpus.sh`, `mncore/tools/probe_bits.sh` (Linux side) |
| `NANO20K_WSL_DISTRO` | `Ubuntu` (older names `MNCORE_WSL_DISTRO`, `MNISA_WSL_DISTRO`; vecgen: `VECGEN_WSL_DISTRO`) | every WSL call |
| `NANO20K_WSL_MOUNT` | asked once with `wsl -- wslpath -u C:/` (normally `/mnt/`) | the conversion of Windows paths to WSL paths |
| `NANO20K_GOLDEN_DUMP` | `mncore/golden_rs/target/release/golden_dump(.exe)` of this checkout | `mncore/tools/golden`, `mncore/sim/tb/mv/rust_check.py` |
| `NANO20K_VERILATOR` | the newest `~/opt/oss-cad-suite*/oss-cad-suite/bin/verilator`, then `verilator` on the Linux `PATH` | `mncore/sim/verilator/vl.py` |
| `NANO20K_VL_CACHE` | `$HOME/.cache/nano20k/verilator` (Linux side) | `vl.py` |
| `NANO20K_VL_OPT` | `-O2` (the C++ optimisation of the model; part of the cache key) | `vl.py` |
| `NANO20K_VL_JOBS` | the cores of the Linux side | `vl.py` (parallel jobs of one build) |
| `NANO20K_VL_CCACHE` | ccache when present; `0` turns it off | `vl.py` |
| `NANO20K_VL_PLUSARGS` | none (e.g. `+verilator+rand+reset+2 +verilator+seed+7`) | `vl.py` (every run) |
| `MNHOST_PORT`, `MNHOST_BAUD` | `auto` (the BL616's port), `1000000` | `mncore/tools/host/mnhost.py` |
| `VECGEN_JOBS` | `8` | `mncore/vecgen/scripts/run_official.sh` |
| `LOCALAPPDATA` (Windows) | set by Windows | where OSS CAD Suite is looked for when it is not on `PATH` |
| `USERPROFILE` (Windows) | set by Windows | where `cargo.exe` is looked for |

## Regression caches

`mncore/sim/regress/all.py` and `run.py --skip-official --skip-rust` compare the RTL with cached official and reduced-topology Rust results in `mncore/sim/regress/build/<configuration>/<program>/` (git-ignored). A fresh clone has none. Then `all.py` lists the missing ones, prints the command that makes them and stops with exit status 3 before any simulation. Make them once per configuration with `python mncore/sim/regress/run.py <configuration arguments> --official-only` (the official tools in WSL and `cargo`), or copy `build/` from a checkout that has them.

## Optional Python package

- `fastcrc` (`uv pip install --python .venv\Scripts\python.exe fastcrc`): a faster CRC-64 for the hardware regression's hash plans (WP44). Without it, a pure-Python CRC is used (about 0.4 s per 64-PE probe, only when a plan is computed; plans are cached).
