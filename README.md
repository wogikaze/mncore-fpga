# mncore-fpga

Runs **MN-Core 2** machine code on a **Sipeed Tang Nano 20K** (Gowin GW2AR-LV18). The input is the flat machine code that the official assembler `assemble3` emits: 426-bit `j` words for the PEs and 82-bit `m` words for the MV unit. The FPGA runs a reduced topology of the chip, and the results are compared with the official emulator `gpfn3_package_main`.

日本語版: [docs/ja/README.md](docs/ja/README.md)

This is an unofficial project. The official assembler and emulator are not included, and they are never needed to build or load a bitstream (see [Requirements](#requirements)).

## What it does and what it does not

- The host PC sends the `assemble3 --instruction-mode flat --disable-packer` output over UART. The FPGA keeps the words in its instruction memory and executes them. `d set` / `d get` / `r` lines become memory writes and reads on the host side.
- The whole chip does not fit. MN-Core 2 has 4096 PEs and about 144 MiB of PE-local memory alone ([`mncore/01-target-analysis.md`](mncore/01-target-analysis.md)). The main bitstream **M3** implements this reduced topology (chip figures from the same file; FPGA figures from [WP-34](mncore/status/WP-34.md), [WP-39](mncore/status/WP-39.md) and [WP-33](mncore/status/WP-33.md)):

  | | MN-Core 2 | This FPGA (M3) |
  | --- | --- | --- |
  | Groups / L2B / L1B / MAB / PE | 4 / 8 / 64 / 1024 / 4096 | 1 / 1 / 1 / 16 / 64 (virtual PEs: their state is in the SDRAM, and one 4-PE datapath runs the 16 MABs in turn) |
  | LM0 / LM1 per PE | 2048 long words | 2048 long words |
  | GRF0 / GRF1 per PE, T | 256 long words, 8 | same |
  | L1BM / L2BM | 8192 / 32768 long words | 1024 / 2048 long words |
  | PDM / DRAM (in the on-package SDRAM) | 4 MiB / 4 GiB per group | 1 MiB / 4 MiB, group 0 only |
  | Matrix unit (`?mwrite`, `?mfma`, ...) | yes | not in M3 (in a 4-PE bitstream of its own) |

  The implemented PEs are `n0c0b0m0p0`..`n0c0b0m15p3`. `$peid` and the other ID operands return the chip coordinates. An access beyond a reduced capacity stops the program with `E_RANGE`; the FPGA never wraps silently.
- Units that do not exist (the other 63 L1Bs, 7 L2Bs, ...) follow one of two rules, chosen when the bitstream is built:
  - **Zero rule** (default): transfers to a missing unit are dropped, and reduction or gather inputs from a missing unit are zero. The reference is the Rust simulator run on the same reduced topology.
  - **Replica rule** (`REPLICA=1`): a missing MAB / L1B is treated as a copy of the implemented one. For SPMD-like programs, where every unit holds the same data, the result equals the official 4096-PE run.
  - Programs whose data stays inside the implemented units give the official result under both rules.
- **M3 holds every unit but the matrix unit in one bitstream**, at 74.4 % of the LUT4s. The integer ALU, the FP ALU, the vector MAU, block-float conversion and the L1BM / L2BM reductions all run on one shared micro-coded execution unit, `mn_ux` ([WP-39](mncore/status/WP-39.md)). Sharing costs speed: about 6.4 times more clocks per word than separate units on 64 PEs.
- Earlier, smaller bitstreams split the units (for example one with the vector MAU and one with L1BM + L2BM + MV). `mncore/tools/host/mnrun.py` runs a program across them: it splits the program where no hidden state is live, loads each bitstream and hands the state over ([WP-38](mncore/status/WP-38.md)).
- Out of scope: the auto_stride (`i`) and packed formats. The double-precision matrix MAU (`dmfma` / `dmmul`) is not implemented. The rounding of half-precision extended-format matrix products is approximated (see [docs/divergences.md](docs/divergences.md)).

Design details: [docs/architecture.md](docs/architecture.md). ISA notes: [docs/isa-notes.md](docs/isa-notes.md). Differences between the official emulator and the Rust simulator: [docs/divergences.md](docs/divergences.md). Every configuration against the official emulator: [docs/conformance.md](docs/conformance.md). Tools and environment variables: [docs/tools.md](docs/tools.md).

## Results

State at milestone **M3** (2026-12-01). Each number names the report in [`mncore/status/`](mncore/status/) (Japanese) that it comes from. The full conformance tables are generated from the committed result tables and logs into [docs/conformance.md](docs/conformance.md) (WP40); the other documents link here or there.

How the results were compared:

- The official emulator always runs the whole chip (4096 PEs). The state of the implemented units is cut out of its dump and compared with the FPGA.
- "Match" means that every compared long word is identical. The compared state is the final state of the implemented PEs (the probe), plus L1BM, L2BM and DRAM from M2 on, plus the program's own `d get` output. The probe is 1,604 long words for 1 PE, 4,368 for 4 PEs, 15,632 for M2 and 109,824 for 64 PEs ([WP-37](mncore/status/WP-37.md), [WP-34](mncore/status/WP-34.md)). PDM is not compared, because the official `d get $p` prints DRAM ([WP-02](mncore/status/WP-02.md)).
- Programs come from the `.vsm` corpus of the submodule `third_party/mncore` (959 files; the official emulator runs 811 of them). Each configuration has its own set of the programs it can be compared on ([docs/conformance.md](docs/conformance.md) section 2).
- "pass b": the official equals the reduced-topology Rust simulator and the FPGA equals both (the data stays inside the implemented units). "pass c": they differ because missing units are involved, and the FPGA equals the reduced Rust run (zero rule). "Value mismatch" counts programs that ran to the end and differ from the reference. The other programs stop at the same word with the same reason as the RTL simulation of the same configuration (`E_UNSUPPORTED` for a unit that is not in the bitstream, `E_RANGE` for a reduced capacity).

### Summary

| What | Result | Source |
| --- | --- | --- |
| **M3** on the board: 64 PEs, LM 2048, L1BM / L2BM / MV, every unit but the matrix on the shared unit `mn_ux` | One bitstream at LUT4 15,419 / 20,736 (74.4 %), BSRAM 46 / 46, core Fmax 37.98 MHz (run at 27 MHz). The 247 programs of the M2 set: all 247 get the same result as the RTL simulation; pass b 143, pass c 75, `E_RANGE` as the Rust simulator 28, `E_RANGE` 1; **`E_UNSUPPORTED` 0**, value mismatches 0 | [WP-39](mncore/status/WP-39.md) |
| FizzBuzz answer (`problems/challenge/20.fizzbuzz/answer.vsm`) on M3 | Runs to the end (47 words; 109,824 long words compared, equal to the reduced Rust run). The 64 DRAM long words that the 64 implemented PEs write equal the official output: `1\n2\nFizz\n4\nBuzz\n...` | [WP-39](mncore/status/WP-39.md) |
| Conformance, simulation (8 configurations) | 3,005 program runs; 2,166 (72.1 %) match their reference; 83 mismatches, all explained by the replica rule or a known Rust divergence; **unknown mismatches 0**. 618 of the 811 programs (76.2 %) match in at least one configuration | [WP-40](mncore/status/WP-40.md), [docs/conformance.md](docs/conformance.md) |
| Conformance, board (16 result tables) | 2,826 program runs; 2,799 equal the RTL simulation of the same configuration (the other 27 are mnrun runs that stop with `E_UNSUPPORTED` as planned); unknown mismatches 0 | [WP-40](mncore/status/WP-40.md) |
| Virtual PEs (WP34) | LM 2048 and 64 PEs. RTL simulation of the 811 programs: all 500 that run to the end match (official 424, reduced Rust 76). On the board, 100 of 100 programs match the official emulator on 64 PEs (V64 63, V64L1 37) | [WP-34](mncore/status/WP-34.md) |
| Automatic bitstream switching (`mnrun.py`, WP38) | The official hello_world in one command; on the M2 set, `E_UNSUPPORTED` 82 → 27 against the single M2a bitstream, value mismatches 0 | [WP-38](mncore/status/WP-38.md) |
| Demos (WP41) | `hello.py`: "Hello, world!" on the board, equal to the official emulator, 9.2 s. `fizzbuzz.py`: 1..32 on 4 PEs and 1..512 on 64 PEs, equal to the official emulator and to Python | [WP-41](mncore/status/WP-41.md) |
| Regression speed (WP43) | All configurations on Verilator: 7 configurations, 2,194 programs in 492 s (before: about 1 h 40 min for the 64-PE configuration alone). With M3, 8 configurations and 3,005 programs: 819 s with 12 jobs. `all.py --quick`: 154 programs in 81 s. Verilator and iverilog agree on every program | [WP-43](mncore/status/WP-43.md), [WP-40](mncore/status/WP-40.md), [WP-42b](mncore/status/WP-42b.md) |

### M3 (WP39)

- **The shared unit `mn_ux`**: one 32-bit datapath (32 LUT-RAM registers, an adder, a funnel shifter, a leading-zero counter, one 16×16 DSP multiplier) driven by microcode in BSRAM (63 bits × 1,965 words, 7 blocks). It runs the vector MAU (d / f / h FMA, mul, add, passa), every FP ALU instruction (rsqrt, floor / ftoi, pack, relu, max / min), `bfn` / `bfe`, the integer ALU with `imm`, and the L1BM and L2BM reductions. Its unit vectors match on every row: 267,138 rows (MAU, FP, FP ALU, bfn), 131,671 (integer ALU) and 186,396 (reductions) ([WP-39](mncore/status/WP-39.md)).
- **Area**: 27,102 LUT-equivalents with separate units (130.7 %) became 15,141 (73.0 %) in yosys, 15,419 LUT4s (74.4 %) after place and route ([WP-39](mncore/status/WP-39.md)).
- **RTL regression**: on the 811 programs, M3 gives the same result, steps, compared long words, detail and class as the 64-PE configuration with separate units; only the clocks differ (6.43 times). The other configurations are unchanged to the clock ([WP-39](mncore/status/WP-39.md)).
- **Board**: one M3 bitstream runs the M2 set with 0 E_UNSUPPORTED, every program classified as the RTL ([WP-39](mncore/status/WP-39.md)). With the device-side hash (`HASH_MEM`, CRC-64, +9 LUT4) the host reads only the ranges whose hash matches no expected result: the M2 set went from 9,074 s to 110 s, the hardware `--quick` (15 programs) takes 7 s, and the 811-program 64-PE set takes 371 s, 811 / 811 as the RTL ([WP-44](mncore/status/WP-44.md)).
- **Speed** (clocks per word, shared / separate units): 6.43 on 64 PEs overall; 7.99 for integer + MAU words, 9.09 for integer + FP + MAU, 1.13 for L1BM / L2BM / MV only. 3.43 for 1 MAB with LM 2048, 8.41 for 4 PEs, 11.69 for 1 PE ([WP-39](mncore/status/WP-39.md)).

### M4 and mnist_train_step (WP45–WP47)

- **Goal reached**: `viz/core/benchmarks/mnist_train_step.vsm` (1,395 words, matrix + L1BM + L2BM + MV + MAU + bfn) runs to the end on the board, on one M4 bitstream (design 0x08), and every one of the 141,568 compared long words equals the zero-rule reduced Rust and the RTL (class pass c; against the official only the 4,096 LM0 long words fed by absent L1Bs differ). Board time 1.3–1.9 s: instruction writes 0.4–0.5 s, execution 0.8 s (about 14.9 M clocks at 27 MHz), check 0.1–0.6 s ([WP-47](mncore/status/WP-47.md)).
- **What it took**: the L2BM in the SDRAM at the chip's 32,768 long words and the L1BM at 2,048 ([WP-45](mncore/status/WP-45.md)); the matrix on the 16 virtual MABs, its registers swapped through the SDRAM ([WP-46](mncore/status/WP-46.md)); the SDRAM controller on the core clock, which removed the clock-crossing FIFOs ([WP-47](mncore/status/WP-47.md)).
- **Resources**: LUT4 16,606 (80.1 %, routed, 27 MHz met at 31.7 MHz and checked on the board, the contract's conditional range), BSRAM 44 / 46. The M2 set on the board: 247 / 247 as the RTL ([WP-47](mncore/status/WP-47.md)).

### Virtual PEs (WP34)

- All PE state (LM0 / LM1 / GRF0 / GRF1, T, `$omr`, `$mb` / `$nb`, `$aluf`, `$mauf`) is in the SDRAM; one time-multiplexed 4-PE datapath runs MAB 0..15 for every word and swaps only the state the word uses ([WP-34](mncore/status/WP-34.md)).
- With LM 2048, 26 programs that stopped with `E_RANGE` at LM 256 run further. On 64 PEs, 43 programs of the M2 set move from pass c to pass b: the L1BM reductions and gathers now see 16 real MABs, as on the chip ([WP-34](mncore/status/WP-34.md)).
- RTL simulation, 811 programs on 64 PEs: pass b 424, pass c 76, value mismatches 0; 280 stop at a matrix word (no matrix registers on 64 PEs), 31 with `E_RANGE` ([WP-34](mncore/status/WP-34.md)).
- Board: V64 (64 PEs, no units, LUT4 47 %, core 41.9 MHz) 63 / 63 and V64L1 (64 PEs + the 16-MAB L1BM, LUT4 66 %, 40.0 MHz) 37 / 37 programs match the official emulator, about 9.9 million long words in all, with no link errors ([WP-34](mncore/status/WP-34.md)).
- Speed: 615 clocks per word for 1 virtual MAB and 3,683 for 16 (M2 with BSRAM: 400). On the board, 2,700 to 3,000 clocks per word on 64 PEs, about 9,000 to 10,000 words per second ([WP-34](mncore/status/WP-34.md)).

### Automatic bitstream switching (WP38)

- `mnrun.py` finds the units each word needs and the hidden state (`$aluf`, `$mauf`, `$lbf`, `$lbi`) that is live between words, splits the program into the fewest segments at points where nothing hidden is live, loads one bitstream of the set (`mncore/fpga/multi/set.json`: M2a, M2aR, MAU, MAUF3, L1MAU) per segment, and carries PE state, L1BM, L2BM and MV tags across through the host ([WP-38](mncore/status/WP-38.md)).
- hello_world in one `mnrun.py run`: zero rule (MAU → M2a) equals the reduced Rust run on all 15,632 long words; replica rule (MAU → M2aR) equals the official emulator on all 15,632, with "Hello, world!" in DRAM ([WP-38](mncore/status/WP-38.md)).
- M2 set on the board: pass b 94, pass c 76, `E_RANGE` as Rust 50, `E_UNSUPPORTED` 27, value mismatches 0, every result as the plan predicted; 2,782 s ([WP-38](mncore/status/WP-38.md)). The 27 use an M2 unit and the MAU / FP ALU in the same word, which no member of the set has, or keep hidden state live at every possible switch point. M3 runs all 247 without `E_UNSUPPORTED` ([WP-39](mncore/status/WP-39.md)).
- The SDRAM is not refreshed while the FPGA is being configured: one switch flipped 3 bits of 12.6 Mbit. The host therefore holds the PDM / DRAM writes back until the MV word that needs them ([WP-38](mncore/status/WP-38.md)).

### Demos (WP41)

| Command | Bitstreams | Output on the board | Checked against | Time | Source |
| --- | --- | --- | --- | --- | --- |
| `python mncore/demo/hello.py` | MAU (words 0–3), M2aR (4–8) | DRAM n0 `48656c6c6f2c2077 6f726c64212afe00` = "Hello, world!" | official emulator, 2 / 2 long words | 9.2 s (6.8 s of it loading 2 bitstreams) | [WP-41](mncore/status/WP-41.md) |
| `python mncore/demo/fizzbuzz.py` | L1MAU (4 PEs) | FizzBuzz of 1..32 | official 16 / 16 long words, Python 32 / 32 | 8.3 s | [WP-41](mncore/status/WP-41.md) |
| `python mncore/demo/fizzbuzz.py --program int` | V64 (64 PEs) | FizzBuzz of 1..512 (an integer-only answer written for the demo, 27 words) | official 256 / 256 long words, Python 512 / 512 | 15.1 s | [WP-41](mncore/status/WP-41.md) |

All three also run without the official tools (`--no-official`): they then use the committed assembler output and the recorded emulator output in `mncore/demo/programs/` ([WP-41](mncore/status/WP-41.md)).

### Earlier bitstreams on the board

| Bitstream (units) | Programs | Result | Same as RTL sim | Value mismatches | Source |
| --- | --- | --- | ---: | ---: | --- |
| **M1**: 1 PE, FP ALU subset `FPALU=3`, MAU | 260 (1-PE set) | 256 match the official emulator; 4 stop with `E_UNSUPPORTED` (floor ×2, fmax, bfn) | 260/260 | 0 | [WP-21](mncore/status/WP-21.md) |
| 1 PE, all PE units (`FPALU=1`, MAU), after the area work | 260 | 259 match; 1 needs 4 PEs (bfn) | 260/260 | 0 | [WP-35](mncore/status/WP-35.md) |
| 1 MAB (4 PEs), bitstream A: integer ALU + MAU | 260 (1-MAB set) | 242 match; 18 `E_UNSUPPORTED` (FP ALU ops, bfn) | 260/260 | 0 | [WP-30](mncore/status/WP-30.md) |
| 1 MAB, bitstream B: FP ALU `FPALU=3` + bfn, no MAU | 260 | 167 match; 93 `E_UNSUPPORTED` (MAU 92, fmax 1) | 260/260 | 0 | [WP-30](mncore/status/WP-30.md) |
| 1 MAB + matrix unit (no FP ALU, no vector MAU) | 122 matrix programs | 109 match; 13 `E_UNSUPPORTED` (vector MAU) | 122/122 | 0 | [WP-36](mncore/status/WP-36.md) |
| **M2a**: 1 MAB + L1BM + L2BM + MV (integer ALU only), zero rule | 247 (M2 set) | 79 match the official emulator; 55 match the reduced-topology Rust simulator; 31 `E_RANGE` at the same word as the Rust simulator; 82 `E_UNSUPPORTED` (MAU 73, FP ALU 9) | 247/247 | 0 | [WP-37](mncore/status/WP-37.md) |
| **M2a-R**: same units, replica rule | 247 | 85 match the official emulator (4096-PE cut); 31 `E_RANGE`; 82 `E_UNSUPPORTED`; 49 differ from the official run (programs whose units hold different data, so the replica does not reproduce them; the RTL simulation gives the same values) | 247/247 | n/a | [WP-37](mncore/status/WP-37.md) |
| V64: 64 virtual PEs, integer ALU only | 63 | 63 match the official emulator | 63/63 | 0 | [WP-34](mncore/status/WP-34.md) |
| V64L1: V64 + L1BM of 16 MABs | 37 | 37 match the official emulator | 37/37 | 0 | [WP-34](mncore/status/WP-34.md) |
| mnrun set (M2a, MAU, MAUF3, L1MAU), zero rule | 247 (M2 set) | 94 pass b, 76 pass c, 50 `E_RANGE` as Rust, 27 `E_UNSUPPORTED` | 220/247 (the 27 as planned) | 0 | [WP-38](mncore/status/WP-38.md), [WP-40](mncore/status/WP-40.md) |

**hello_world at M2** ([WP-37](mncore/status/WP-37.md)): the official problem (`problems/challenge/21.hello-world/main.vsm`) uses the vector MAU in words 0–3 and L1BM / L2BM / MV in words 4–8. It first ran in two parts with a manual hand-over of the PE state (4,196 long words). Under the replica rule DRAM n0 holds "Hello, world!" and all 15,632 compared long words match the official emulator; under the zero rule they match the reduced Rust run. A MAU-free version from the upstream compiler (`mncompile/benchmarks/results/21.hello-world/kernel.vsm`) runs on M2a alone.

### RTL simulation

The 8 configurations of `mncore/sim/regress/all.py` (Verilator or iverilog, the same results). "Match" is the sum of pass, pass b and pass c ([docs/conformance.md](docs/conformance.md) section 3, [WP-40](mncore/status/WP-40.md)).

| Config | PEs, LM | Units | Programs | Match | Mismatch (explained) | `E_UNSUPPORTED` | `E_RANGE` |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| `pes1` | 1, 512 | all PE units | 260 | 259 | 0 | 1 (bfn needs 4 PEs) | 0 |
| `pes4` | 4, 256 | all PE units | 260 | 260 | 0 | 0 | 0 |
| `mat` | 4, 256 | + matrix unit | 122 | 122 | 0 | 0 | 0 |
| `m2` | 4, 256 | + L1BM, L2BM, MV | 247 | 195 | 0 | 0 | 52 |
| `m2rep` | 4, 256 | `m2`, replica rule | 247 | 125 | 70 (replica rule) | 0 | 52 |
| `vpe1` | 4 virtual, 2048 | `m2` units | 247 | 205 | 13 (Rust `fvfma` divergence) | 0 | 29 |
| `vpe16` | 64 virtual, 2048 | `m2` units, separate | 811 | 500 | 0 | 280 (matrix words) | 31 |
| `m3` | 64 virtual, 2048 | `m2` units on `mn_ux` | 811 | 500 | 0 | 280 (matrix words) | 31 |

The 13 `vpe1` mismatches are one `fvfma` result (y extended with `e`) where the Rust simulator, which is the zero-rule reference here, is 1 ULP off and the RTL equals the official emulator ([docs/divergences.md](docs/divergences.md), [WP-34](mncore/status/WP-34.md)). `E_RANGE` in the M2 set at LM 256: 26 programs address LM beyond 256 long words (one is the FizzBuzz answer), 20 move more MV data than L2BM / PDM / DRAM hold, and 6 address L1BM beyond 1024 ([WP-37](mncore/status/WP-37.md)).

### Units and infrastructure

| Item | Result | Source |
| --- | --- | --- |
| ISA schema (`mncore/spec/isa/`) | 110 `j` fields and 12 `m` fields. Over 840 corpus programs (22,835 `j` and 727 `m` words), decode / encode round-trips with 0 mismatches against `assemble3 --print-csv` | [WP-01](mncore/status/WP-01.md) |
| Official emulator vs Rust simulator, whole corpus | 959 programs; 809 run on both; 801 identical. Of the 8 differences, 6 were an MV regression in the Rust simulator (fixed on the `topo-param` branch, after which all 146 problem checks agree) and 2 are the `d get $p` difference | [WP-02](mncore/status/WP-02.md), [WP-06](mncore/status/WP-06.md) |
| Unit test vectors | 584,743 rows. 34,685 rows where the Rust simulator differs (4 kinds) carry the official emulator's output as the expected value; every row is checked against the official emulator | [WP-03](mncore/status/WP-03.md) |
| Decoder (generated from the schema) | 8,926 `j` words and 1,220 `m` words, 0 mismatches | [WP-10](mncore/status/WP-10.md) |
| Integer ALU | 144,645 vector rows × 2 configurations | [WP-11](mncore/status/WP-11.md) |
| FMA and vector MAU | fp 62,340 rows, mau 52,480 rows, 39,669 boundary rows | [WP-12](mncore/status/WP-12.md) |
| FP ALU and block float | 151,856 rows | [WP-13](mncore/status/WP-13.md) |
| PE memories and masks | 86 programs, 29,568 long words, expected values from the official emulator | [WP-14](mncore/status/WP-14.md) |
| L1BM | 96 programs (64 PEs) and 49 programs (1 MAB); 186,396 reduction-network rows | [WP-31](mncore/status/WP-31.md) |
| L2BM | 105 programs | [WP-32](mncore/status/WP-32.md) |
| MV + SDRAM | 64 programs in simulation; on a test bitstream through SDRAM, 192 runs + 160 stress runs, all matching | [WP-33](mncore/status/WP-33.md) |
| Virtual PEs | 64-PE directed test: 19 programs, 7,323 checks against the official emulator; 23 of 23 mutations caught | [WP-34](mncore/status/WP-34.md) |
| Shared unit `mn_ux` | Unit vectors as above; directed tests of the 4-PE, L1BM, L2BM and 64-PE units with the shared unit all pass | [WP-39](mncore/status/WP-39.md) |
| Host link (UART through the BL616) | 22 hardware tests pass. Up to 3 Mbaud; reads from the FPGA are limited to about 70 KiB/s by the bridge | [WP-04](mncore/status/WP-04.md) |
| SDRAM controller | Whole 8 MiB × 100 passes without error at 54, 99 and 108 MHz; 99 MHz CL2: 387 MB/s sequential, 167 MB/s random | [WP-05](mncore/status/WP-05.md) |

### Resources and clocks

GW2AR-LV18 has 20,736 LUT4s and 46 BSRAM blocks. The working limit is 75 % of the LUT4s: designs at 77 % and 83 % failed to place with nextpnr-himbaechel ([WP-21](mncore/status/WP-21.md)), although an earlier M3 at 79.6 % did place and run ([WP-39](mncore/status/WP-39.md)). The core runs at 27 MHz (the board oscillator); Fmax below is nextpnr's post-route estimate.

| Bitstream | Design ID | LUT4 | BSRAM | Core Fmax | Source |
| --- | --- | --- | --- | --- | --- |
| 1 PE, `FPALU=3` (M1) | 0x02 | 15,582 (75 %) | 23 | 48.07 MHz | [WP-21](mncore/status/WP-21.md) |
| 1 PE, all PE units | 0x02 | 14,703 (70.9 %) | 23 | 43.87 MHz | [WP-35](mncore/status/WP-35.md) |
| 1 MAB, A (integer ALU + MAU) | 0x03 | 15,552 (75 %) | 33 | 48.0 MHz | [WP-30](mncore/status/WP-30.md) |
| 1 MAB, A, rebuilt with the M2 RTL | 0x03 | 13,420 (65 %) | 31 | 41.99 MHz | [WP-37](mncore/status/WP-37.md) |
| 1 MAB, B (FP ALU + bfn) | 0x03 | 14,737 (71 %) | 33 | 49.4 MHz | [WP-30](mncore/status/WP-30.md) |
| 1 MAB + matrix unit | 0x03 | 14,956 (72 %) | 36 | 43.6 MHz | [WP-36](mncore/status/WP-36.md) |
| M2a (SDRAM at 54 MHz) | 0x04 | 14,928 (72 %) | 43 | 32.94 MHz | [WP-37](mncore/status/WP-37.md) |
| M2a-R (replica rule) | 0x04 | 15,493 (74.7 %) | 43 | 27.78 MHz | [WP-37](mncore/status/WP-37.md) |
| M2 with the vector MAU | — | does not fit: 19,825 LUT-equivalent in yosys (95.6 %) | 43 | — | [WP-37](mncore/status/WP-37.md) |
| mnrun set: M2a / M2aR / MAU / MAUF3 / L1MAU | 0x05 | 14,897 (71.8 %) / 15,474 (74.6 %) / 14,489 (69.9 %) / 14,216 (68.6 %) / 15,371 (74.1 %) | 43 / 43 / 31 / 31 / 35 | 30.34 / 27.72 / 44.49 / 44.09 / 40.41 MHz | [WP-38](mncore/status/WP-38.md) |
| V64: 64 virtual PEs, no units | 0x06 | 9,708 (47 %) | 15 | 41.89 MHz | [WP-34](mncore/status/WP-34.md) |
| V64L1: V64 + L1BM | 0x06 | 13,588 (66 %) | 31 | 40.0 MHz | [WP-34](mncore/status/WP-34.md) |
| **M3** | 0x07 | **15,419 (74.4 %)** | **46** | 37.98 MHz | [WP-39](mncore/status/WP-39.md) |

The bitstreams with an SDRAM controller run the SDRAM at 54 MHz, because the controller did not reach 99 MHz after place and route in the full design ([WP-37](mncore/status/WP-37.md)); in M3 the SDRAM clock domain closes at 92.75 MHz ([WP-39](mncore/status/WP-39.md)). The BSRAM counts of the mnrun set are from `mncore/fpga/multi/logs/summary_*.txt`. V64 and V64L1 were built while `mn_top_vpe` still reported design ID 0x05; rebuilt, they report 0x06 (contract §7). The bitstreams and their design IDs are listed in [docs/architecture.md](docs/architecture.md#9-bitstreams).

## Requirements

- **Board**: Sipeed Tang Nano 20K (GW2AR-LV18QN88C8/I7, family GW2A-18C) on USB. The UART goes through the on-board BL616 (FTDI-compatible, VID:PID 0403:6010).
- **FPGA tools**: [OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build) (yosys, nextpnr-himbaechel, gowin_pack, openFPGALoader, iverilog, verilator). Developed with the 2026-11-23 release on Windows 11. The fast regression runs the Linux build of Verilator in WSL ([docs/tools.md](docs/tools.md)).
- **Python**: developed with Python 3.13; packages in [`mncore/requirements.txt`](mncore/requirements.txt) (`pyyaml`, `pyserial`).
- **Rust** (`cargo`): builds the reference dumpers that link the Rust simulator (`mncore/golden_rs`, `mncore/sim/regress/topo_rs`) and the vector generator (`mncore/vecgen`).
- **Official tools**: `assemble3` and `gpfn3_package_main` (the 2024 distribution, judge v20240826). **They are not included in this repository and are never redistributed.** Obtain them from the MN-Core Challenge distribution (the `setup_judge.sh` of [wogikaze/mncore](https://github.com/wogikaze/mncore) downloads it). They are used only inside WSL (Ubuntu), and only to make the reference results and to assemble `.vsm` sources into the `.asm` input. Building and loading bitstreams, running an `.asm` on the board and the committed demos (`--no-official`) do not need them. The scripts find them through `MNCORE_EMUENV` or in `~/mncore/judge/judge-py/mncore2_emuenv` (or one directory deeper) inside WSL ([docs/tools.md](docs/tools.md)).
- **Submodule**: `third_party/mncore` ([wogikaze/mncore](https://github.com/wogikaze/mncore), branch `topo-param`) supplies the Rust simulator (`viz/core`), the SDM text (`docs/mncore_llm`) and the program corpus.

## Try it

From the repository root. The scripts are Python; there is no makefile. Machine-specific settings (board lock, WSL distribution, official tools, Verilator) are environment variables with defaults, listed in [docs/tools.md](docs/tools.md).

```sh
git clone --recursive https://github.com/wogikaze/mncore-fpga
cd mncore-fpga                  # or, in an existing clone: git submodule update --init third_party/mncore
python -m pip install -r mncore/requirements.txt
```

**Simulation only** (no board, no official tools; the committed test scripts carry the expected values):

```sh
python mncore/tools/simrun.py core             # 1 PE, directed tests
python mncore/tools/simrun.py ux               # the shared unit mn_ux of M3
python mncore/tools/simrun.py ux_m64 --sim verilator   # 64 virtual PEs on the shared unit (Verilator in WSL)
```

**Build M3 and load it.** `--program` writes the FPGA SRAM only (volatile; the Flash is never written). One place-and-route run takes 15 to 120 minutes ([WP-41](mncore/status/WP-41.md)).

```sh
python mncore/fpga/top_m3/build.py --program     # yosys, nextpnr, gowin_pack, then openFPGALoader -b tangnano20k
python mncore/fpga/top_m3/build.py --fs mncore/fpga/top_m3/build/<tag>/top_m3.fs   # load an existing bitstream
python mncore/tools/host/mnhost.py info          # design 0x07, topology 1/1/1/16/4, LM 2048, units
```

**Run programs on M3.** The reference results come first (official emulator in WSL, reduced-topology Rust simulator, RTL simulation of M3), then the board runs the same `.asm` files and compares:

```sh
python mncore/sim/regress/run.py --vpe 16 --define TB_UX=3 --list mncore/fpga/top_m3/list_m2.txt
python mncore/fpga/top_m3/hwrun.py --list mncore/fpga/top_m3/list_m2.txt --no-lock-check
python mncore/fpga/top_m3/hwrun.py problems/challenge/20.fizzbuzz/answer.vsm --no-lock-check   # FizzBuzz
```

**Demos** (WP41). They plan the bitstreams they need with `mnrun`, build the missing ones, run on the board and print the output next to the official emulator's:

```sh
python mncore/demo/hello.py                      # "Hello, world!" (bitstreams MAU and M2aR)
python mncore/demo/fizzbuzz.py                   # FizzBuzz 1..32 on 4 PEs (L1MAU)
python mncore/demo/fizzbuzz.py --program int     # FizzBuzz 1..512 on 64 PEs (V64)
python mncore/demo/hello.py --no-official        # without WSL: committed assembler output, recorded result
```

**A program across several bitstreams** (WP38): `python mncore/tools/host/mnrun.py --no-lock-check plan X.asm` shows the segments, `... run X.asm -o X.ndmp` runs them. An `.asm` is the whole emulator input made by `python mncore/tools/golden/run_official.py X.vsm`. `mncore/tools/golden/ndiff.py` compares two dumps.

**Regression** (RTL simulation of every configuration):

```sh
python mncore/sim/regress/all.py --quick         # 8 configurations, 154 programs, about 1.5 minutes
python mncore/sim/regress/all.py                 # all 3,005 programs, about 15 minutes
python mncore/sim/regress/conformance.py --check # docs/conformance.md is up to date with the tables
```

`all.py` compares with cached official and Rust results in `mncore/sim/regress/build/` (git-ignored). A fresh clone has none: `all.py` then lists the missing results, prints the command that makes them (`python mncore/sim/regress/run.py <configuration> --official-only`, with the official tools in WSL and `cargo`) and stops with exit status 3 instead of reporting every program as failed.

Notes:

- The hardware scripts take a board lock so that several jobs can share one board: `mncore/.board.lock` of the main checkout, or the file in `NANO20K_BOARD_LOCK`. Pass `--no-lock-check` to skip the check.
- Do not send Ctrl-X or Ctrl-C on their own to the COM port: the BL616 enters its shell and stops forwarding FPGA output. `python mncore/tools/host/mnhost.py bridge reboot` recovers it. That reboot reloads the FPGA from Flash, so load the bitstream again ([WP-04](mncore/status/WP-04.md), [`mncore/rtl/board/PROTOCOL.md`](mncore/rtl/board/PROTOCOL.md)).
- On Windows with `core.autocrlf=true`, the submodule's `.vsm` files are checked out with CRLF, which `assemble3` rejects. The scripts strip CR before calling it.

## Repository layout

| Path | Contents |
| --- | --- |
| `mncore/spec/isa/` | Field definitions of the `j` and `m` words (`j_flat.yaml`, `m.yaml`) and the open questions (`UNKNOWN.md`) |
| `mncore/rtl/` | Verilog-2005 RTL: `board` (UART, host protocol), `dec` (generated decoder), `alu`, `fpu` (with the shared unit `mn_ux` and its microcode in `fpu/ux/`), `pe`, `mab`, `vpe` (virtual PEs), `core`, `l1bm`, `l2bm`, `mv`, `sdram`, `top` |
| `mncore/fpga/` | Board designs (`top_1pe`, `top_mab`, `top_m2`, `multi`, `top_vpe`, `top_m3`), test designs, RAM / DSP recipes, place-and-route and hardware logs |
| `mncore/sim/` | Testbenches (`tb/<unit>/`), fixed test vectors, the corpus regression (`regress/`, with `all.py` and `conformance.py`), the Verilator backend (`verilator/`) |
| `mncore/tools/` | `simrun.py` (simulation, lint, synthesis), `sitepaths.py` (machine settings), `scrub_paths.py` (machine paths out of logs), `mnisa` (Python decoder), `golden` (reference runs and dump comparison), `host/` (`mnhost.py` host tool, `mnrun.py` / `mnplan.py` bitstream switching) |
| `mncore/demo/` | The hello_world and FizzBuzz demos |
| `mncore/vecgen/`, `mncore/golden_rs/` | Rust: test vector generator and reference dumper (use the Rust simulator in the submodule) |
| `mncore/status/` | Reports of each work package (Japanese). The numbers above come from these |
| `mncore/*.md`, `mncore/wp/` | Plan, schedule, shared contract, work package briefs (Japanese) |
| `docs/` | This documentation (`docs/ja/`: Japanese) |

## License and acknowledgements

The code and documents in this repository are under the MIT License ([LICENSE](LICENSE)). The submodule `third_party/mncore` is a separate repository.

This work builds on:

- Preferred Networks: MN-Core 2, its Software Developer's Manual (SDM), and the official assembler and emulator from the MN-Core Challenge distribution. The emulator is the final reference for every result here. The binaries are not redistributed.
- [wogikaze/mncore](https://github.com/wogikaze/mncore): the Rust reference simulator (`viz/core`), the SDM text (`docs/mncore_llm`) and the program corpus.
- The Scrapbox notes [mncore/機械語](https://scrapbox.io/mncore/機械語): observed field layouts of the machine code.
- [nand2mario/sdram-tang-nano-20k](https://github.com/nand2mario/sdram-tang-nano-20k) (Apache-2.0): reference for the embedded SDRAM organization, port names and clock phase. No code was copied ([`mncore/rtl/sdram/README.md`](mncore/rtl/sdram/README.md)).
- [YosysHQ/apicula](https://github.com/YosysHQ/apicula) (MIT): SDRAM pin list and rPLL / IOB settings of the GW2AR-18. YosysHQ OSS CAD Suite: the whole FPGA flow.
- [sipeed/TangNano-20K-example](https://github.com/sipeed/TangNano-20K-example): UART pin assignment ([`mncore/fpga/board_test/README.md`](mncore/fpga/board_test/README.md)).
- Gowin datasheets and user guides (DS226, DS102, UG285, UG286, UG287) and the Sipeed Tang Nano 20K wiki: device resources ([`mncore/07-device-budget.md`](mncore/07-device-budget.md)).

## 日本語の要約

MN-Core 2 の公式アセンブラ `assemble3` が出力した flat 形式の機械語（`j` 426bit、`m` 82bit）を、Tang Nano 20K 上の縮小トポロジでそのまま実行し、公式エミュレータと比べる試みです。M3（2026-12-01）では、64 PE（PE の状態を SDRAM に置く仮想 PE）、LM 2048 長語、L1BM / L2BM / MV と、行列を除く全ユニット（共有のマイクロコード演算器 `mn_ux`）を 1 本のビットストリーム（LUT4 74.4 %）に載せ、実機で M2 の 247 本を E_UNSUPPORTED 0 で実行し、FizzBuzz の解答も最後まで動きました。全構成の一致率は [docs/ja/conformance.md](docs/ja/conformance.md)、数字は上の [Results](#results) にまとめています。公式のバイナリは同梱していません。詳しくは [docs/ja/README.md](docs/ja/README.md) を見てください。
