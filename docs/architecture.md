# Architecture

How the FPGA design runs MN-Core 2 machine code, as of milestone M3 (2026-12-01). Japanese: [ja/architecture.md](ja/architecture.md).

Measured results and bitstream totals are kept in [README.md#results](../README.md#results), and the conformance of every configuration in the generated [conformance.md](conformance.md). This document describes the structure, the rules for the reduced topology, and how the resources divide among the units. Sources are the work package reports in [`mncore/status/`](../mncore/status/) and the shared contract [`mncore/06-contracts.md`](../mncore/06-contracts.md) (both Japanese).

## 1. Overview

```mermaid
flowchart LR
  subgraph PC["Host PC"]
    H["mnhost.py / mnrun.py<br/>(.asm -> frames, ndmp)"]
  end
  subgraph Board["Tang Nano 20K"]
    B["BL616<br/>USB-UART bridge"]
    subgraph FPGA["GW2AR-LV18 (27 MHz core clock)"]
      IF["brd_host_if<br/>frames, CRC-8"]
      subgraph CORE["mn_core (M3: VPE = 1, N_MAB = 16, UX = 3)"]
        IM["instruction memory<br/>448 bit x 512"]
        SEQ["sequencer"]
        VPE["mn_vpe: MAB 0..15 in turn<br/>mn_vpe_ctx (context swap)"]
        MAB["mn_mab: 4 PEs, time-multiplexed<br/>mn_pe_core + mn_mab_mem"]
        UX["mn_ux<br/>shared micro-coded unit"]
        L1["mn_l1bm<br/>L1BM 1024 lw, 16 MABs"]
        L2["mn_l2bm<br/>L2BM 2048 lw"]
        MV["mn_mv<br/>m words, tags"]
        ARB["mn_vpe_arb"]
      end
      SB["sdr_bus64 + sdr_ctrl<br/>(54 MHz)"]
    end
    SD["on-package SDR SDRAM 8 MiB<br/>DRAM 4 MiB, PDM 1 MiB,<br/>PE state of 64 PEs"]
  end
  H <-->|USB| B
  B <-->|"UART, 2 Mbaud"| IF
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
  L1 -. reductions .-> UX
  L2 -. reductions .-> UX
  VPE <--> ARB
  MV <--> ARB
  ARB <--> SB
  SB <--> SD
```

The same structure as text, for M3 ([WP-34](../mncore/status/WP-34.md), [WP-39](../mncore/status/WP-39.md)):

```
brd_host_if ── mn_core ─┬─ instruction memory (448 bit x 512, 12 BSRAM), sequencer
                        ├─ mn_vpe ─┬─ mn_mab (4 PEs time-multiplexed; vm = the current virtual MAB)
                        │          │    ├─ mn_pe_core ── mn_ux (shared unit: ALU, FP ALU, MAU, bfn, reductions)
                        │          │    └─ mn_mab_mem (VPE = 1) ── mn_vpe_store (GRF0 / GRF1 / LM0 / LM1 -> SDRAM)
                        │          ├─ mn_vpe_ctx (context: T / $omr / $mb, $nb / $aluf / $mauf <-> SDRAM)
                        │          └─ host engine (outside RUN: the PE spaces <-> SDRAM)
                        ├─ mn_l1bm (16 MABs, BS = 1: buffers in BSRAM; RRN = 3: reductions on mn_ux)
                        ├─ mn_l2bm (1 L1B, L2BM 2048 long words; RRN = 3), mn_mv (m words, tags, PDM / DRAM)
                        └─ mn_vpe_arb (MV and the virtual PEs) ── sd_* ── sdr_bus64 (board top, async) ── SDRAM
```

- One clock domain for the core: the 27 MHz board oscillator, without a PLL. Clock domain crossings exist only in `rtl/board` and `rtl/sdram` (contract §6). The SDRAM controller runs at 54 MHz from the rPLL ([WP-37](../mncore/status/WP-37.md)).
- The RTL is Verilog-2005, one module per file, prefix `mn_` (board: `brd_`, SDRAM: `sdr_`). Each unit passes iverilog `-Wall`, `verilator --lint-only -Wall` and `yosys synth_gowin` before it is merged (contract §6).
- The same RTL builds the smaller bitstreams of the earlier milestones through parameters (section 9): `VPE = 0` keeps the PE state in BSRAM (1 PE or one MAB of 4 PEs), `UX = 0` keeps separate execution units, `M2 = 0` drops L1BM / L2BM / MV. The default parameters give the earlier designs unchanged, clock for clock ([WP-34](../mncore/status/WP-34.md), [WP-39](../mncore/status/WP-39.md)).

## 2. Host link

Specification: [`mncore/rtl/board/PROTOCOL.md`](../mncore/rtl/board/PROTOCOL.md) (version 1, Japanese). Measurements: [WP-04](../mncore/status/WP-04.md).

- Physical: UART 8N1 through the BL616 on the board (pins 69 = FPGA TX, 70 = FPGA RX). 1 Mbaud after reset; `SET_BAUD` switches to 2 Mbaud (recommended) or up to 3 Mbaud. If no valid frame arrives within one second after the switch, the FPGA falls back to the previous rate.
- Frame: `0xA5 | cmd u8 | len u16le | payload | crc8` (CRC-8/SMBUS). Commands: `PING` 0x01, `INFO` 0x02, `WR_IMEM` 0x03, `WR_MEM` 0x04, `RD_MEM` 0x05, `RUN` 0x06, `STATUS` 0x07, `RESET` 0x08, `SET_BAUD` 0x09. A payload is executed only after its CRC checks.
- Memory spaces (all addresses in 64-bit long words): 0 IMEM, 1 LM0, 2 LM1, 3 GRF0, 4 GRF1, 5 T, 6 L1BM, 7 L2BM, 8 PDM, 9 DRAM, 15 TEST, 0x10 OMR, 0x11 BAR (`$mb` / `$nb`), and on the virtual-PE designs 0x12 `$aluf` and 0x13 `$mauf` (8 long words per PE, used to hand state over). Location: `loc = n<<10 | c<<9 | b<<6 | m<<2 | p`, in chip coordinates.
- `INFO` reports the design ID (section 9), the implemented topology (M3: 1/1/1/16/4), the depth of each space, and flags for the units in the bitstream: bits 3..2 FPALU, bit 4 MAU, bit 5 BFN, bit 6 MAT, bit 7 REPLICA. The host uses them to expand `d set` to the implemented PEs and to pick the RTL results of the same configuration.
- Bridge limits: reads from the FPGA run at about 70 KiB/s at any baud rate. The host keeps at most 6,300 bytes of responses outstanding, because the bridge drops bytes beyond about 8–10 KB. The FPGA never sends without a request. Ctrl-X or Ctrl-C sent alone puts the BL616 into its shell; `mnhost.py bridge reboot` recovers it.

`mnhost.py run X.asm` turns an `.asm` file into commands: `RESET`, `j` / `m` words → `WR_IMEM` (in windows of 512 entries for longer programs), `d set` and `r` lines → `WR_MEM`, `RUN` split at each `d` line, `d get` → `RD_MEM`. The result is written as a normalized dump (`.ndmp`) in the same format as the reference tools, so `ndiff.py` compares them directly. The 64-PE regression probe reads 109,824 long words per program, so the bridge's read rate dominates the board regressions ([WP-39](../mncore/status/WP-39.md)).

## 3. Instruction memory and sequencing

- Each entry is 448 bits: `[447:446]` the kind (01 `j`, 10 `m`) and `[425:0]` the word (`m` words in `[81:0]`). The host writes the 7 lanes of an entry in order. 512 entries use 12 BSRAM blocks ([WP-07](../mncore/status/WP-07.md), [WP-20](../mncore/status/WP-20.md)).
- Bit order: position 0 is the leftmost character of the `j` line; in Verilog, `jw[425-pos]` is position `pos` (contract §2).
- `RUN(start, count)` executes entries in order. Stop reasons in `STATUS`: 0 `OK`, 1 `E_RANGE` (info = entry), 2 `E_UNSUPPORTED` (info = field number; bit 7 set for an `m` field), 3 `E_DECODE` (`ll` = 10 or a bad entry kind), 4 `WAIT` (info = tag; the program waited for a tag that no MV has completed, where the official emulator stays stopped until the end).
- `ll` (the first two bits) controls the whole word: 01 normal, 11 noforward (writes happen but forwarding registers and `$lbi` keep their values), 00 nop (nothing is written, but the `wd` wait field still applies), 10 stops with `E_DECODE`.
- `RESET` sets the PE state (GRF, LM, T, OMR, `$mb` / `$nb`) to zero, so every program starts like the official emulator. From M2 on it also clears L1BM, `$lbi`, L2BM, the MV tags, and the DRAM / PDM area of the SDRAM; on the virtual-PE designs also the PE state area (`SDCLR`).

**One `j` word from M2 on** ([WP-37](../mncore/status/WP-37.md), `mn_core.v`):

| Step | What happens |
| --- | --- |
| 1 | If `wd` ≠ 0: wait until MV is idle, then check the tag. One completion: consume it and continue. None: stop with `WAIT`. Two or more: `E_UNSUPPORTED wd` (the official emulator aborts) |
| 2 | `ll` = 00: tell `mn_l2bm` to skip, go to the next word. Check the unit ranges; on failure stop with `E_RANGE` before anything is written. A word with an L2BM part waits until MV is idle (the official emulator completes MV at issue) |
| 3 | `mn_mab` (or, on the virtual PEs, `mn_vpe` for each MAB in turn, section 6) runs the word on PE 0..3: a check-only pass (range and unsupported checks for all 4 PEs), then the normal pass. In the normal pass each PE sends its operand to L1BM, receives L1BM values, and reads or writes `$lbf` |
| 4 | `mn_l2bm` first half (read L1BM, write L2BM) → `mn_l1bm` commit (L1BM and `$lbi`) → `mn_l2bm` commit (write L1BM). This is the order inside a word that the official emulator uses |
| 5 | Words without an L2BM part still tell `mn_l2bm` that a word went by (needed for consecutive `l2bmdars`) |

An `m` word starts `mn_mv`, waits for its check (OK, `E_RANGE` or `E_UNSUPPORTED`), and continues while the transfer runs in the background. PE and L1BM words may execute during a transfer. `RUN` reports completion only after all transfers have finished.

## 4. PE core

`mn_pe_core` executes one PE step through `mn_pe_lsu` in three phases ([WP-14](../mncore/status/WP-14.md), [WP-20](../mncore/status/WP-20.md)):

1. **start**: compute the LM addresses of all 4 cycles (flat cycle-0..3 address fields, `$mb` / `$nb`, T-indirect, `j<madpe>`) and check every access against the reduced capacities. On failure nothing is read or written, and the core stops with `E_RANGE`. Writes that the mask suppresses are checked too.
2. **READ**: read the memories the word uses as inputs (GRF0, GRF1, LM0, LM1) into a buffer. All reads in a step see the state before the step.
3. **EXEC**: for cycles 0..3, gather the operands on a shared 128-bit bus, issue them to the integer ALU, the FP ALU and the vector MAU (with `UX` ≥ 1: to the shared unit, section 7), and write the results through the masks, the zero flush and `$omr`.

- The decoder `mn_dec_j` / `mn_dec_m` is generated from the ISA schema by `mncore/tools/gen_dec.py` and is not edited by hand ([WP-10](../mncore/status/WP-10.md)).
- Separate units (`UX = 0`): integer ALU `mn_alu_int` ([WP-11](../mncore/status/WP-11.md)), FP ALU `mn_fp_alu` and block-float conversion `mn_fp_alu_bfn` ([WP-13](../mncore/status/WP-13.md)), FMA `mn_fp_fma` and vector MAU `mn_mau_vec` ([WP-12](../mncore/status/WP-12.md)). All follow the official emulator where it differs from the Rust simulator ([divergences.md](divergences.md)).
- Forwarding registers `$aluf` / `$mauf` / `$lbf` / `$mreadf` are kept per PE and cycle in LUT RAM or BSRAM.
- Speed at 27 MHz: about 33 clocks per executed word for 1 PE with separate units ([WP-20](../mncore/status/WP-20.md)). The UART transfer dominates the run time on the board.

## 5. MAB: 4 PEs on one datapath

One PE already takes 71–75 % of the LUT4s with separate units, so the 4 PEs of a MAB share one datapath and run one after another ([`mncore/wp/WP-3x.md`](../mncore/wp/WP-3x.md), [WP-30](../mncore/status/WP-30.md)).

- **Check-only pass**: for words that touch LM, cross PEs (`msl` / `msr` / `bfn` / `bfe`), or use the L1BM / L2BM units or the matrix MAU, PE 0..3 are first run without writing. This collects the operands that other PEs need and checks ranges. If any PE is out of range, no PE writes anything (`E_RANGE`).
- **Normal pass**: PE 0..3 execute the word. Cross-PE results come from the exchange buffer: `msl` / `msr` give {the neighbour's MSB long word, 0} with zero flags into `$aluf`; `bfn` / `bfe` convert the 4 PEs' values together.
- **PE state** (`VPE = 0`): LM0 / LM1 / GRF0 / GRF1 for 4 PEs in BSRAM, addressed by {PE, address} (16 blocks with LM of 256 long words). T, the mask registers and `$mb` / `$nb` are per-PE registers inside `mn_pe_lsu` (`NPE = 4`, [WP-35](../mncore/status/WP-35.md), [WP-37](../mncore/status/WP-37.md)).
- **Matrix unit** (`MAT = 1`, `mn_mab_mat`, [WP-36](../mncore/status/WP-36.md)): the X / Y matrix registers of the MAB (one per MAB, zero after reset, not visible to the host), `?mwrite`, the transposed read for `?mread` and `$mreadf`, and the block-float `?mfma` / `?mmul` for f, g and h. Products are summed exactly with one 18×18 multiplier and rounded once at the end. The d-precision matrix MAU is not implemented (`E_UNSUPPORTED`). The matrix unit exists only with one MAB and separate units, so M3 has none.
- Speed: about 183 clocks per word for all 4 PEs ([WP-37](../mncore/status/WP-37.md)). A half-precision matrix multiply word takes about 9,400 clocks ([WP-36](../mncore/status/WP-36.md)).

## 6. Virtual PEs: the PE state in the SDRAM

`mn_core` with `VPE = 1` ([WP-34](../mncore/status/WP-34.md), [`mncore/rtl/vpe/README.md`](../mncore/rtl/vpe/README.md), Japanese) runs up to the 16 MABs (64 PEs) of one L1B on the single 4-PE datapath of section 5. All PE state lives in the SDRAM, so LM can have the chip's 2048 long words. Parameters: `N_MAB` 1–16, `LM_AW` 8–11.

- **One word**: for m = 0 .. N_MAB−1: load the context of MAB m's 4 PEs, run the word on them (`mn_mab` with `vm` = m), write the context back. The datapath holds only a working copy of one MAB's context (T, `$omr`, `$mb` / `$nb` in `mn_pe_lsu`, the forwarding registers in `mn_pe_core`). LM and GRF have no copy: `mn_vpe_store` sends the load / store requests of `mn_pe_lsu` straight to the SDRAM.
- **Only what the word uses moves**: `mn_pe_core` reports `cx_use` (reads or writes T, reads `$omr<imr>`, writes `$omr<omr>`, uses `$mb` / `$nb`, reads or writes `$aluf` / `$mauf`). Only what is read is loaded, and only what is loaded or completely written is written back.
- **Stops**: `E_UNSUPPORTED` is found in MAB 0's check-only pass, before anything is written. MAB 1 and later skip the check-only pass unless the data needs it (`msl` / `msr` / `bfn` / `bfe`, the matrix MAU). With `LM_AW` < 11 a word that uses LM is first checked on every MAB, so that no PE of the 64 writes when one of them is out of range.
- **L1BM of 16 MABs**: `mn_l1bm` with `BS = 1` keeps the source buffer, `$lbf` and `$lbi` of the 16 MABs in BSRAM (in LUT RAM they would need 1,536 RAM16SDP4, more than the device's 648). The units start with MAB 0's pass and commit after the last MAB, as in section 3.
- **Host access**: outside `RUN` the host engine of `mn_vpe` reads and writes the PE spaces (0x01–0x05, 0x10–0x13) directly in the SDRAM, at locations `n0c0b0m<m>p<p>`.
- **SDRAM arbitration**: `mn_vpe_arb` shares the SDRAM bus between the virtual PEs and MV (round robin, a FIFO returns each read response to its master).

SDRAM layout of the PE state (long-word addresses, behind DRAM and PDM of section 8):

| Range | Size | Contents | Address |
| --- | --- | --- | --- |
| 0xA0000–0xA7FFF | 2^15 | GRF0 / GRF1 | `GRF_BASE \| {pe[5:0], g, a[7:0]}` |
| 0xA8000–0xA8FFF | 2^12 | context, 64 long words per PE: T 0–7, `$mb` 8, `$nb` 9, `$omr<e>` 16+e, `$aluf` 32–39, `$mauf` 40–47 | `CTX_BASE \| {pe[5:0], slot[5:0]}` |
| 0xA9000–0xBFFFF | | free | |
| 0xC0000–0xFFFFF | 2^18 | LM0 / LM1 | `LM_BASE \| {pe[5:0], l, a[10:0]}` |

`pe` = {MAB m, PE p}. 64 PEs × (2 × 2048 + 2 × 256 + 64) long words = 2.3 MiB ([WP-34](../mncore/status/WP-34.md)).

- **Cost**: per word, 615 clocks for 1 virtual MAB and 3,683 for 16 MABs, against 400 for the BSRAM MAB of M2 (the same 195 programs). On 64 PEs two thirds of the time is the MAB passes, mostly waiting for LM / GRF operands from the SDRAM (one long word at a time), and one third the context swap (load 12.6 %, write-back 20.5 %) ([WP-34](../mncore/status/WP-34.md)). On the board: 2,700 to 3,000 clocks per word on 64 PEs ([WP-34](../mncore/status/WP-34.md)).
- Not done: an LM / GRF cache, overlapping reads across memories, or running several words per MAB before switching (that needs a dependency check) ([WP-34](../mncore/status/WP-34.md)).

## 7. The shared unit `mn_ux` (M3)

`mn_ux` ([WP-39](../mncore/status/WP-39.md); `mncore/rtl/fpu/mn_ux.v`, microcode in `mncore/rtl/fpu/ux/`) replaces the separate execution units by one small machine that runs microcode:

- **Datapath**: 32 bits wide; 32 registers in LUT RAM, an adder / subtracter, a funnel shifter, a leading-zero counter and one 16×16 multiplier in a DSP. One micro-instruction per clock.
- **Microcode**: 63-bit instructions, 1,965 of 2,048 words used, in a ROM of 7 BSRAM blocks (`mn_ux_rom.v` is generated by `gen_rom.py` from `ucode.py`). The shift amount and the low 6 immediate bits share one field; the assembler checks that no instruction needs both. Entry points: MAU (743 words, including the shared rounding), ALU (FP and integer, 460), `bfn` / `bfe` (298), `imm` (14), and the reduction of one L1BM / L2BM output long word (about 440).
- **What runs on it**: the vector MAU (d / f / h FMA, mul, add, passa), every FP ALU instruction (rsqrt, floor / ftoi, pack, relu / lrelu, max / min), `bfn` / `bfe`, the integer ALU and `imm`, and the reductions of L1BM and L2BM. The rules of each operation (the alignment grids of the FMA, the single rounding, the per-stage rounding of the reduction network) are written as instruction sequences and checked against every unit vector: 267,138 rows for MAU / FP / FP ALU / bfn, 131,671 for the integer ALU, 186,396 for the reductions, on the reference model in `ux.py` and on the RTL ([WP-39](../mncore/status/WP-39.md)).
- **Clients**: `mn_pe_core` gathers the ports a word uses (x / y, a / b / c) into the unit's registers, one long word per clock, then runs the ALU job and the MAU job of each cycle. `mn_mab` collects the 4 PEs × 4 cycles of `bfn` / `bfe` inputs in LUT RAM and runs one job per cycle. The L1BM reduction runs at the L1BM commit and the L2BM reduction after the PE pass of the word; the PE word is finished then, so the whole unit is free. The unit reads L1BM's source buffer (BSRAM) itself.
- **Levels** (`UX` parameter of `mn_core` / `mn_vpe` / `mn_mab` / `mn_pe_core`): 0 separate units (the default; earlier designs unchanged), 1 FP ALU + MAU + bfn, 2 also the integer ALU, 3 also the L1BM / L2BM reductions of the virtual PEs (`mn_l1bm` / `mn_l2bm` with `RRN = 3`).
- **Job lengths** (clocks): MAU slot d about 85, f about 170, h about 330; FP ALU 30–200; `bfn` / `bfe` 200–1,270 per cycle; integer ALU 87 on average; one reduced L1BM long word 709 (4 inputs, f fadd, 2 lanes) to 8,139 (h fadd, 4 lanes), against about 100 per lane in the dedicated network ([WP-39](../mncore/status/WP-39.md)).
- **Speed**: 6.43 times the clocks per word of separate units on 64 PEs; 7.99 for integer + MAU words, 9.09 for integer + FP + MAU words, 1.13 for words that only use L1BM / L2BM / MV. The ratio is larger where the rest of the word is short: 8.41 for 4 PEs, 11.69 for 1 PE ([WP-39](../mncore/status/WP-39.md)). On the board the UART dominates, so the slowdown is hardly visible there.

## 8. L1BM, L2BM, MV and SDRAM

**L1BM** (`mn_l1bm`, [WP-31](../mncore/status/WP-31.md), [`mncore/rtl/l1bm/README.md`](../mncore/rtl/l1bm/README.md)):

- L1BM of 1024 long words (4 BSRAM), the turnaround register `$lbi` and `$lbf`.
- Reductions (RRN): a small network specialised for one MAB (`RRN = 2`, M2); a general 16-MAB network (`RRN = 1`, the 64-PE designs with separate units); the shared unit (`RRN = 3`, M3), which reduces one output long word per job ([WP-39](../mncore/status/WP-39.md)).
- L1BM and `$lbi` are written only at commit, after all PEs, so every read in the word sees the state before it.
- The PE → L1BM operand with `isel` = 111 is `$lbf` ([WP-37](../mncore/status/WP-37.md)).
- With 16 MABs (`BS = 1`) the source buffer, `$lbf` and `$lbi` are in BSRAM (section 6).

**L2BM** (`mn_l2bm`, [WP-32](../mncore/status/WP-32.md), [`mncore/rtl/l2bm/README.md`](../mncore/rtl/l2bm/README.md)):

- L2BM of 2048 long words (8 BSRAM), the 9 L2BM instruction forms, and reductions over the L1B set (on the shared unit in M3).
- DAR and the DAR buffer are built with `DAR = 0` (3 BSRAM saved). `l2bmdars` / `l2bmdarw` therefore stop with `E_UNSUPPORTED`, and indirect MV addressing reads DAR as 0. The 19 corpus programs that use `$di` need a `DAR = 1` bitstream ([WP-33](../mncore/status/WP-33.md)).

**MV** (`mn_mv`, [WP-33](../mncore/status/WP-33.md), [`mncore/rtl/mv/README.md`](../mncore/rtl/mv/README.md)):

- Decodes `m` words, including the 4 forms that the official emulator runs but `assemble3` never emits.
- Moves data in chunks of 16 long words through a LUT-RAM buffer, with reductions and DRAM indirect addressing.
- Counts 256 tags ("completed and not yet waited for": 0, 1, or 2 or more).
- A transfer takes about 2.3–2.8 core clocks per long word between L2BM and SDRAM.

**SDRAM** (`sdr_bus64` + `sdr_ctrl`, [WP-05](../mncore/status/WP-05.md), [`mncore/rtl/sdram/README.md`](../mncore/rtl/sdram/README.md)):

- The on-package 64 Mbit SDR SDRAM, organized as 2^20 long words; one long word is a burst of two 32-bit columns.
- The designs use 54 MHz, CL2, phase 11, `cfg_rdx` = 1. That setting passed the whole-memory test on the board ([WP-05](../mncore/status/WP-05.md)); 99 MHz was not reached after place and route in the full design ([WP-37](../mncore/status/WP-37.md)).
- The core side is single-clock; `sdr_bus64` crosses to the SDRAM clock with asynchronous FIFOs.
- The SDRAM is not refreshed while the FPGA is being configured (one switch of bitstreams flipped 3 of 12.6 Mbit). Data that must survive a switch is kept by the host, or the leaving bitstream puts the SDRAM into self refresh ([WP-38](../mncore/status/WP-38.md)).

| SDRAM long-word address | Size | Use |
| --- | --- | --- |
| 0x00000–0x7FFFF | 2^19 long words (4 MiB) | DRAM of group 0 (`DRAM_DEPTH`) |
| 0x80000–0x9FFFF | 2^17 long words (1 MiB) | PDM of group 0 (`PDM_DEPTH`) |
| 0xA0000–0xFFFFF | 3 MiB | PE state of the virtual PEs (section 6) |

These depths hold everything the corpus touches: at most 208,064 DRAM long words and 32,768 PDM long words ([WP-33](../mncore/status/WP-33.md)).

## 9. Bitstreams

The board tops share the core; parameters choose the units, and `INFO` reports the design ID and the units (section 2). Design IDs are fixed in contract §7.

| Design ID | Top (directory) | Bitstreams built | PEs, LM | Units | Source |
| --- | --- | --- | --- | --- | --- |
| 0x02 | `mn_top_1pe` (`mncore/fpga/top_1pe`) | M1 (`FPALU=3`), `FPALU=0`, all PE units (`FPALU=1`) | 1, 512 | integer ALU, MAU, FP ALU subset | [WP-21](../mncore/status/WP-21.md), [WP-35](../mncore/status/WP-35.md) |
| 0x03 | `mn_top_mab` (`mncore/fpga/top_mab`) | A (MAU), B (`FPALU=3`, bfn), matrix (bfn, `MAT=1`) | 4, 256 | integer ALU plus one group of units | [WP-30](../mncore/status/WP-30.md), [WP-36](../mncore/status/WP-36.md) |
| 0x04 | `mn_top_m2` (`mncore/fpga/top_m2`) | M2a, M2a-R (`REPLICA=1`) | 4, 256 | integer ALU, L1BM, L2BM, MV | [WP-37](../mncore/status/WP-37.md) |
| 0x05 | `mn_top_multi` (`mncore/fpga/multi`, `set.json`) | M2a, M2aR, MAU, MAUF3, L1MAU | 4, 256 | one member per program segment, switched by `mnrun.py` | [WP-38](../mncore/status/WP-38.md) |
| 0x06 | `mn_top_vpe` (`mncore/fpga/top_vpe`) | V64, V64L1 (`M2=1 L2MV=0`) | 64 virtual, 2048 | integer ALU; V64L1 also the 16-MAB L1BM | [WP-34](../mncore/status/WP-34.md) |
| 0x07 | `mn_top_m3` (`mncore/fpga/top_m3`) | **M3** | 64 virtual, 2048 | every unit but the matrix, on `mn_ux` (`UX = 3`): integer ALU, FP ALU, MAU, bfn, L1BM, L2BM, MV | [WP-39](../mncore/status/WP-39.md) |

`mn_top_multi` clears PDM / DRAM only on the `RESET` command, not on configuration, so that they survive a switch; its members without an SDRAM controller put the SDRAM into self refresh. V64 / V64L1 were built while `mn_top_vpe` still reported 0x05; rebuilt they report 0x06 (contract §7). The measured LUT4 and Fmax of every bitstream are in [README.md#results](../README.md#results).

Unit parameters of the board tops:

| Parameter | Values |
| --- | --- |
| `FPALU` | 0 no FP ALU; 1 full; 2 without floor / ftoi; 3 also without fmax / fmin (keeps relu, lrelu, rsqrt) |
| `MAU` | vector MAU (FMA, 8 DSP) on / off |
| `BFN` | block-float conversion `bfn` / `bfe` (needs 4 PEs) |
| `MAT` | matrix unit (one MAB only) |
| `REPLICA` | replica rule for missing MABs / L1Bs |
| `M2`, `L2MV` | L1BM + L2BM + MV; `L2MV = 0` keeps only the L1BM unit |
| `VPE`, `N_MAB`, `LM_AW` | virtual PEs (section 6) |
| `UX` | the shared unit (section 7) |

**Running across bitstreams** (`mncore/tools/host/mnrun.py`, `mnplan.py`, [WP-38](../mncore/status/WP-38.md)): the planner reads the fields of every word to find the units it needs and the state the host cannot transfer (`$aluf`, `$mauf`, `$lbf`, `$lbi`, matrix registers). A backward liveness pass marks the boundaries where none of that state is live; the program is split greedily into the fewest segments that one member can run. The runner loads each member into the SRAM, carries the PE state (GRF0 / GRF1 / LM0 / LM1 / T / OMR / `$mb` / `$nb`), L1BM, L2BM and the MV tags across through the host, and keeps PDM / DRAM writes back until the MV word that needs them, because configuration can flip SDRAM bits. A word that needs units no member has stops with `E_UNSUPPORTED`, as on a single bitstream. M3 makes this unnecessary for everything but the matrix programs.

## 10. Reduced topology

Contract §3; the Rust simulator defines the same semantics in `third_party/mncore/viz/core/docs/topology.md` ([WP-06](../mncore/status/WP-06.md)).

| Parameter | MN-Core 2 | M2 bitstreams | M3 |
| --- | --- | --- | --- |
| Groups (with PDM / DRAM / DAR) | 4 | 1 (group 0) | 1 (group 0) |
| L2B per chip / L1B per L2B / MAB per L1B / PE per MAB | 8 / 8 / 16 / 4 | 1 / 1 / 1 / 4 | 1 / 1 / 16 / 4 |
| LM0 / LM1 per PE | 2048 long words | 256 long words | 2048 long words |
| GRF0 / GRF1 per PE | 256 long words | 256 long words | 256 long words |
| L1BM / L2BM | 8192 / 32768 long words | 1024 / 2048 long words | 1024 / 2048 long words |
| PDM / DRAM per group | 2^19 / 2^29 long words (4 MiB / 4 GiB) | 2^17 / 2^19 long words (1 MiB / 4 MiB) | same as M2 |

- **Coordinates**: the implemented units are the first ones in chip order: PEs `n0c0b0m0p0`..`n0c0b0m15p3` (M2: `..m0p3`), L1B `n0c0b0`, L2B `n0c0`, group 0. `$peid`, `$l1bid`, `$l2bid`, `$mabid` and `$subpeid` return chip values.
- **Capacity**: an address is first wrapped at the chip size (L2BM 2^15, PDM 2^19, DRAM 2^29 long words for MV), then compared with the reduced capacity. Only accesses that actually happen are checked; `assemble3` fills unused address fields too, so field values alone decide nothing. Writes suppressed by a mask are checked. On a failure the program stops with `E_RANGE` and the entry number; nothing of that word is written by any implemented PE.
- **Missing units** (the other MABs, L1Bs, L2Bs and groups):
  - Transfers to a missing unit are dropped.
  - **Zero rule** (default): a reduction or gather input from a missing unit is the value zero, not the identity element. L1BM gathers write 0 at the positions of missing MABs. The exception: in `l2bmr`, L1Bs outside the instruction's set send the identity element, as on the chip.
  - **Replica rule** (`REPLICA = 1`, [WP-37](../mncore/status/WP-37.md)): a missing MAB m is a copy of MAB `m mod N_MAB`, a missing L1B b a copy of L1B `b mod N_L1B`. Reduction, gather and `l2bmi` inputs and `$lbi` reads take the copy's value; writes to missing units are dropped. A reduction of n equal values is computed from one value: fadd adds log2 n to the exponent (exact, one rounding), iadd multiplies by n, max / min / band / bor return the value, and / or return 1 if the value is non-zero.
- **Which reference applies**:
  - The official emulator always runs 4096 PEs, and the implemented part is cut out of its dump.
  - When the data stays inside the implemented units, that cut is the reference under both rules ("pass b").
  - Otherwise the zero-rule reference is the Rust simulator run on the reduced topology ("pass c", `mncore/sim/regress/topo_rs`). For instructions where the Rust simulator is known to differ from the official emulator, the RTL follows the official rule.
  - The replica-rule reference is the official cut. It matches only programs in which every unit holds the same data.
  - With 16 real MABs, L1BM reductions and gathers no longer involve missing units: 43 programs of the M2 set that were pass c on one MAB are pass b on 64 PEs ([WP-34](../mncore/status/WP-34.md)).

## 11. Resource breakdown

Totals per bitstream are in [README.md#results](../README.md#results). "LUT-equivalent" = LUT + ALU + 8 × RAM16SDP4, because nextpnr counts one RAM16SDP4 as 8 LUT sites ([WP-21](../mncore/status/WP-21.md)); nextpnr's LUT4 count is a little higher again, about 1.9 per carry chain ([WP-39](../mncore/status/WP-39.md)).

### M3

After place and route (`mncore/fpga/top_m3/logs/summary_m3.txt`, [WP-39](../mncore/status/WP-39.md)): LUT4 15,419 / 20,736 (74.4 %), ALU 1,868, DFF 5,792 (37 %), RAM16SDP4 283 / 648 (44 %), BSRAM 46 / 46, MULT18X18 1 / 48, core 37.98 MHz, SDRAM clock 92.75 MHz. yosys: 15,141 LUT-equivalents (73.0 %).

How sharing made it fit (yosys LUT-equivalent of the M3 configuration, [WP-39](../mncore/status/WP-39.md)):

| Step | LUT-equivalent | Share of 20,736 |
| --- | ---: | ---: |
| Separate units (`UX = 0`) | 27,102 | 130.7 % |
| `UX = 1`: FP ALU, MAU, bfn on the shared unit | 19,192 | 92.6 % |
| `UX = 2`: also the integer ALU | 17,723 | 85.5 % |
| `UX = 3`: also the reductions, one lane per job | 16,111 | 77.7 % |
| reductions one output long word per job (no staging copy and lane logic in `mn_l1bm`) | 15,404 | 74.3 % |
| also the L2BM reduction | 15,309 | 73.8 % |
| `mn_vpe_ctx` without carry chains (comparisons as logic; proven equal with yosys `equiv_induct`) | **15,141** | **73.0 %** |

BSRAM (46 of 46): instruction memory 12, host interface 3, L1BM of 16 MABs (L1BM, source buffer, `$lbf`, `$lbi`) 16, L2BM 8, microcode ROM 7. This follows from V64 (15 blocks: instruction memory and host interface), V64L1 (31 blocks, with the L1BM unit) ([WP-34](../mncore/status/WP-34.md)) and the ROM of 7 blocks ([WP-39](../mncore/status/WP-39.md)).

LUT-equivalent of the main modules (hierarchical synthesis of `mn_top_m3`, yosys `synth_gowin -nowidelut -noflatten`, the method of `mncore/sim/tb/ux/synth_hier.py`; the own cells of each module, each module counted once; run for this document, [WP-42b](../mncore/status/WP-42b.md)). Without optimisation across module boundaries the total is 16,242 rather than 15,141, so read it for the proportions:

| Part | Modules | LUT-equivalent |
| --- | --- | ---: |
| PE memory sequencing (4 PEs) | `mn_pe_lsu`, `mn_pe_agen`, `mn_pe_treg` | 3,062 |
| PE core (gather, forwarding, control) | `mn_pe_core`, `mn_alu_rnd`, `mn_alu_cls`, `mn_dec_j` | 2,568 |
| Host interface | `brd_host_if`, `brd_uart_rx`, `brd_uart_tx`, `brd_fifo` | 1,758 |
| Shared unit | `mn_ux` and its LUT-RAM register file | 1,687 |
| MV | `mn_mv`, `mn_mv_red`, `mn_mv_tags` | 1,329 |
| MAB and virtual-PE control | `mn_mab`, `mn_mab_mem`, `mn_vpe`, `mn_vpe_ctx`, `mn_vpe_arb`, `mn_vpe_store` | 1,293 |
| L2BM | `mn_l2bm` | 971 |
| `mn_core` (instruction memory, sequencing, clearing, host spaces) | `mn_core` | 966 |
| L1BM (16 MABs, reductions on `mn_ux`) | `mn_l1bm` | 962 |
| SDRAM | `sdr_ctrl`, `sdr_afifo`, `sdr_bus64`, `sdr_tmr` | 858 |
| Other LUT RAMs | `mn_ram_lut` outside `mn_ux` | 729 |
| Board top | `mn_top_m3` | 59 |

The margin is small: 133 LUT4s to 75 %, no BSRAM left, 83 free microcode words ([WP-39](../mncore/status/WP-39.md)).

### M2

The breakdown below is for M2 ([WP-37](../mncore/status/WP-37.md)), from yosys `synth_gowin -nowidelut`.

BSRAM in M2a (43 of 46):

| Use | Blocks |
| --- | ---: |
| Instruction memory (448 bit × 512) | 12 |
| PE memories of 4 PEs (LM0 / LM1 / GRF0 / GRF1, 256 long words each) | 16 |
| L1BM (1024 long words) | 4 |
| L2BM (2048 long words) | 8 |
| Host interface (`brd_host_if` FIFOs and receive buffer) | 3 |

LUT-equivalent of the main parts (hierarchical synthesis of the M2 configuration with the MAU, [WP-37](../mncore/status/WP-37.md)):

| Part | LUT-equivalent |
| --- | ---: |
| `mn_pe_lsu` (PE memory sequencing, 4 PEs) | 2,611 |
| `mn_fp_fma` (vector MAU FMA) | 2,471 |
| `mn_l1bm` | 1,765 |
| `mn_pe_core` (gather, forwarding, control) | 1,430 |
| `brd_host_if` | 1,372 |
| `mn_alu_int` | 1,366 |
| `mn_mv` (with its reduction and tag submodules: 1,329) | 1,132 |
| `mn_l2bm` | 1,131 |
| `mn_mau_vec` (own logic, without the FMA) | 1,062 |
| `mn_core` (instruction memory assembly, sequencing, clearing, host spaces) | 1,003 |
| SDRAM (`sdr_ctrl`, FIFOs, `sdr_bus64`) | about 860 |
| `mn_fp_mul53` | 453 |

- Adding the MAU to M2a costs about 5,000 LUT-equivalents, which is why M2 with the MAU does not fit.
- The replica rule adds 538 ([WP-37](../mncore/status/WP-37.md)).
- The matrix unit adds 2,379–2,763 at the board top, plus 3 BSRAM and 1 DSP ([WP-36](../mncore/status/WP-36.md)).
- The FP ALU is about 2,200 (about 1,200 without floor / ftoi), and block-float conversion about 3,500 ([WP-35](../mncore/status/WP-35.md), [WP-30](../mncore/status/WP-30.md)).
- The vector MAU uses 8 of the 48 18×18 multipliers ([WP-12](../mncore/status/WP-12.md)); M3 uses 1.

## 12. Verification flow

- **Unit level**: `.vec` files from `mncore/vecgen` (Rust, black-box runs of the Rust simulator). Rows where the simulator differs from the official emulator are replaced with the official output. The RTL testbenches read them. Small fixed samples are committed under `mncore/sim/vectors_fixed/` ([WP-03](../mncore/status/WP-03.md)). The shared unit is also checked on its bit-exact reference model (`mncore/rtl/fpu/ux/test_ucode.py`, [WP-39](../mncore/status/WP-39.md)).
- **Directed programs**: each unit has `.vsm` tests whose expected values come from the official emulator. They are stored as scripts (`fixed/*.scr`, `*.tst`), so `python mncore/tools/simrun.py <unit>` needs neither WSL nor the official tools.
- **Corpus regression**: `mncore/sim/regress/run.py` runs every comparable corpus program on the official emulator (cached), on the reduced Rust simulator (M2 and later), and on the RTL. It compares normalized dumps (`.ndmp`, contract §4). `all.py` runs the 8 configurations (`--quick`: the shortest program of each corpus group and result class) on Verilator in WSL or on iverilog, with the same results ([WP-43](../mncore/status/WP-43.md)). Without the cached official / Rust results it stops and prints how to make them.
- **Conformance**: `mncore/sim/regress/conformance.py` builds [conformance.md](conformance.md) from the committed tables and logs and classifies every mismatch; `--check` fails when the document is out of date ([WP-40](../mncore/status/WP-40.md)).
- **Board**: `mncore/fpga/*/hwrun.py` and `mnrun.py regress` run the same inputs on the board and also check that the board equals the RTL simulation of the same configuration.
- **Mutation tests**: `mutate.py` in the core, MAB, matrix, virtual-PE and decoder testbenches inserts faults and checks that the tests catch every one ([WP-37](../mncore/status/WP-37.md), [WP-34](../mncore/status/WP-34.md)).
