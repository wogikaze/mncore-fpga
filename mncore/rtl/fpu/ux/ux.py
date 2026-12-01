"""mn_ux: the micro-coded shared execution unit of M3 (WP39) -- ISA, assembler, simulator.

The RTL (mncore/rtl/fpu/mn_ux.v) executes the micro-instructions defined here; this module is the
bit-exact reference of that datapath (one micro-instruction per clock) and the assembler of the
microcode (mncore/rtl/fpu/ux/ucode.py), which gen_rom.py turns into mncore/rtl/fpu/mn_ux_rom.v.

Datapath (32 bits)
  R[0..31]  register file (LUT RAM, 2 asynchronous read ports A / B, 1 write port)
  Z C N     flags of the last instruction with fe = 1 (C only from the arithmetic operations)
  S         sticky flag (so field)
  K         shift amount (6 bits), X index (5 bits): set by SETK / SETX, effective the next clock
  P         product of the last MUL (16 x 16 bits, a DSP with registers before and after it):
            readable as operand B two clocks after the MUL, stable until two clocks after the next
  J         the job word (from the client at start)
  XI, EV    the external index (5 bits, an output; SETI) and the external value (64 bits, an input latched
            every clock): the client answers an index with a clock of latency (a BSRAM read), so EV holds
            the value of the XI of two clocks before and the value of an index set by SETI is readable
            three clocks later as operand B: EH / EL
  ZA[0..3] ZM[0..3] FA FM: the result registers (outputs), written by WZ / WF
Micro-instruction (63 bits = 7 BSRAMs of 2048 x 9; see FIELDS):
  res = f(opc, A, B); A by am (R[ra], R[ra + X], a half of R[ra + (X >> 1)]); B by bsel: R[rb], imm,
  imm << 16, P, J, 0
  we: R[rd (+X if xd)] = res; fe: Z = res == 0, N = res[31], C = carry (ADD .. RSC; else kept)
  so: 1 S |= res != 0, 2 S = res != 0, 3 S = 0
  branch: cond with the flags after this instruction; DISP jumps to tgt + res[4:0]; CALL / RET use a
  two-entry return stack; JB / NJB test J[amt].
Shifts: FSR res = ({A, B} >> n)[31:0], FSL res = ({A, B} << n)[63:32], n = amt or K (0..32).
MUL: P <- (amt[1] ? A[31:16] : A[15:0]) * (amt[0] ? B[31:16] : B[15:0]).
"""
from __future__ import annotations

from dataclasses import dataclass

# ---------------------------------------------------------------------------------------- opcodes
OPS = ["NOP", "MOV", "ADD", "ADC", "SUB", "SBC", "RSB", "RSC", "AND", "OR", "XOR", "ANDN",
       "FSR", "FSL", "LZC", "MUL", "SETK", "SETX", "WZ", "WF", "RSQ", "DONE", "YIELD", "SETI"]
OPC = {n: i for i, n in enumerate(OPS)}
WRITES = {"MOV", "ADD", "ADC", "SUB", "SBC", "RSB", "RSC", "AND", "OR", "XOR", "ANDN", "FSR", "FSL",
          "LZC", "RSQ"}

# B operand (EH / EL: the external value EV, high / low word)
BSEL = {"R": 0, "I": 1, "IH": 2, "P": 3, "J": 4, "Z": 5, "EH": 6, "EL": 7}
# branch conditions (evaluated with the flags after the instruction)
CONDS = ["SEQ", "JMP", "Z", "NZ", "C", "NC", "N", "NN", "S", "NS", "JB", "NJB", "CALL", "RET", "DISP",
         "XZ", "NXZ"]
COND = {n: i for i, n in enumerate(CONDS)}

# instruction fields: name -> (lsb, width). am: A address mode, 0 ra, 1 ra + X, 2 ra + (X >> 1) with the
# half X[0] (0: bits 31:16, 1: bits 15:0) zero-extended. xd: rd + X; SETX: X + B; WZ: the word imm[1:0] + X
# (+ (X >> 1) with imm[3]). JB / NJB test J[amt[4:0]]. amt shares the bits of imm[5:0]: an instruction
# uses at most one of them (amt: FSR / FSL without ka, MUL, JB / NJB; imm: B = I / IH, WZ, WF; checked by
# the assembler).
FIELDS = {
    "imm": (0, 16), "amt": (0, 6), "tgt": (16, 11), "cond": (27, 5), "ka": (32, 1),
    "so": (33, 2), "fe": (35, 1), "we": (36, 1), "bsel": (37, 3), "am": (40, 2), "xd": (42, 1),
    "rb": (43, 5), "ra": (48, 5), "rd": (53, 5), "opc": (58, 5),
}
WIDTH = 63
M32 = 0xFFFFFFFF


def uses_amt(d: dict) -> bool:
    return ((d["opc"] in (OPC["FSR"], OPC["FSL"]) and d["ka"] == 0) or d["opc"] == OPC["MUL"] or
            d["cond"] in (COND["JB"], COND["NJB"]))


def uses_imm(d: dict) -> bool:
    return d["bsel"] in (BSEL["I"], BSEL["IH"]) or d["opc"] in (OPC["WZ"], OPC["WF"])


def enc(d: dict) -> int:
    if uses_amt(d) and uses_imm(d):
        raise ValueError(f"amt and imm share bits: {d}")
    if not uses_amt(d):
        assert d.get("amt", 0) == 0, d
    w = 0
    for k, v in d.items():
        lsb, n = FIELDS[k]
        assert 0 <= v < (1 << n), (k, v)
        w |= v << lsb
    return w


def dec(w: int) -> dict:
    return {k: (w >> lsb) & ((1 << n) - 1) for k, (lsb, n) in FIELDS.items()}


# rsqrt mantissa table (mncore/rtl/fpu/SPEC.md, WP13): index {e & 1, top 4 mantissa bits}
RSQ_TAB = [13, 11, 10, 9, 8, 7, 6, 5, 4, 4, 3, 2, 2, 1, 1, 0,
           31, 30, 28, 26, 25, 23, 22, 21, 20, 19, 18, 17, 16, 15, 14, 13]


def clz32(v: int) -> int:
    return 32 - v.bit_length() if v else 32


# ---------------------------------------------------------------------------------------- assembler
@dataclass
class Ins:
    f: dict
    label_ref: str | None = None      # tgt from a label
    src: str = ""


class Asm:
    def __init__(self):
        self.code: list[Ins] = []
        self.labels: dict[str, int] = {}

    def L(self, name: str):
        assert name not in self.labels, f"duplicate label {name}"
        self.labels[name] = len(self.code)

    def here(self) -> int:
        return len(self.code)

    def emit(self, opc, rd=0, ra=0, b=None, *, we=None, fe=0, so=0, am=0, xd=0, amt=0, ka=0,
             cond="SEQ", tgt=None, jb=None, src=""):
        """b: None (B = 0), int (R[b]), ('I', v), ('IH', v), 'P', 'J'. jb: the job bit of JB / NJB."""
        f = {"opc": OPC[opc], "rd": rd, "ra": ra, "rb": 0, "bsel": BSEL["Z"], "imm": 0,
             "fe": fe, "so": so, "am": am, "xd": xd, "amt": amt, "ka": ka,
             "cond": COND[cond], "tgt": 0}
        if jb is not None:
            assert cond in ("JB", "NJB")
            assert amt == 0 or amt == jb, "JB uses the amt field"
            f["amt"] = jb
        if b is None:
            pass
        elif isinstance(b, int):
            f["rb"], f["bsel"] = b, BSEL["R"]
        elif b == "P":
            f["bsel"] = BSEL["P"]
        elif b == "J":
            f["bsel"] = BSEL["J"]
        elif b in ("EH", "EL"):
            f["bsel"] = BSEL[b]
        elif isinstance(b, tuple) and b[0] in ("I", "IH"):
            assert 0 <= b[1] < 65536, b
            f["bsel"], f["imm"] = BSEL[b[0]], b[1]
        else:
            raise ValueError(b)
        if we is None:
            we = 1 if opc in WRITES else 0
        f["we"] = we
        ref = None
        if tgt is not None:
            if isinstance(tgt, str):
                ref = tgt
            else:
                f["tgt"] = tgt
        self.code.append(Ins(f, ref, src))
        return len(self.code) - 1

    def resolve(self) -> list[int]:
        out = []
        for i, ins in enumerate(self.code):
            f = dict(ins.f)
            if ins.label_ref is not None:
                if ins.label_ref not in self.labels:
                    raise KeyError(f"undefined label {ins.label_ref} at {i}")
                f["tgt"] = self.labels[ins.label_ref]
            out.append(enc(f))
        return out


# ---------------------------------------------------------------------------------------- simulator
class Sim:
    """One micro-instruction per clock, as mn_ux.v."""

    def __init__(self, rom: list[int]):
        self.dec = []
        for w in rom:
            d = dec(w)
            self.dec.append((d["opc"], d["rd"], d["ra"], d["rb"], d["bsel"], d["imm"], d["we"], d["fe"],
                             d["so"], d["am"], d["xd"], d["amt"], d["ka"], d["cond"], d["tgt"]))
        self.R = [0] * 32
        self.Z = self.C = self.N = self.S = 0
        self.K = 0
        self.X = 0
        self.P = 0
        self.mi = (0, 0)       # DSP input registers
        self.J = 0
        self.ZA = [0] * 4
        self.ZM = [0] * 4
        self.FA = 0
        self.FM = 0
        self.stack = [0, 0]
        self.cycles = 0
        self.trace = None
        self.XI = 0
        self.XI_D = 0              # XI of the clock before (the address of the client's BSRAM read)
        self.EV = 0
        self.ext = None            # the external value of an index: a function (the L1BM's inputs)

    def run(self, job: int, entry: int, max_cycles: int = 200_000, on_yield=None) -> int:
        """Run one job from entry until DONE; returns the clocks taken (DONE included)."""
        self.J = job & M32
        pc = entry
        R = self.R
        n = 0
        dec_ = self.dec
        while True:
            n += 1
            if n > max_cycles:
                raise RuntimeError(f"job {job:#x} did not finish (pc {pc})")
            (opc, rd, ra, rb, bsel, imm, we, fe, so, am, xd, amt, ka, cond, tgt) = dec_[pc]
            if self.trace is not None:
                self.trace.append(pc)
            x_old = self.X
            if am == 0:
                A = R[ra]
            elif am == 1:
                A = R[(ra + x_old) & 31]
            else:
                w = R[(ra + (x_old >> 1)) & 31]
                A = (w & 0xFFFF) if (x_old & 1) else (w >> 16)
            if bsel == 0:
                B = R[rb]
            elif bsel == 1:
                B = imm
            elif bsel == 2:
                B = imm << 16
            elif bsel == 3:
                B = self.P
            elif bsel == 4:
                B = self.J
            elif bsel == 6:
                B = self.EV >> 32
            elif bsel == 7:
                B = self.EV & M32
            else:
                B = 0
            carry = None
            res = 0
            newmi = None
            if opc == 1:      # MOV
                res = B
            elif opc == 2:    # ADD
                s = A + B
                res, carry = s & M32, s >> 32
            elif opc == 3:    # ADC
                s = A + B + self.C
                res, carry = s & M32, s >> 32
            elif opc == 4:    # SUB
                s = A + (B ^ M32) + 1
                res, carry = s & M32, s >> 32
            elif opc == 5:    # SBC
                s = A + (B ^ M32) + self.C
                res, carry = s & M32, s >> 32
            elif opc == 6:    # RSB
                s = B + (A ^ M32) + 1
                res, carry = s & M32, s >> 32
            elif opc == 7:    # RSC
                s = B + (A ^ M32) + self.C
                res, carry = s & M32, s >> 32
            elif opc == 8:
                res = A & B
            elif opc == 9:
                res = A | B
            elif opc == 10:
                res = A ^ B
            elif opc == 11:
                res = A & (B ^ M32)
            elif opc == 12 or opc == 13:   # FSR / FSL
                k = (self.K if ka else amt) & 63
                if k > 32:
                    raise RuntimeError(f"shift amount {k} at {pc}")
                if opc == 13:
                    k = 32 - k
                res = (((A << 32) | B) >> k) & M32
            elif opc == 14:   # LZC
                res = clz32(A)
            elif opc == 15:   # MUL
                ah = (A >> 16) if (amt & 2) else (A & 0xFFFF)
                bh = (B >> 16) if (amt & 1) else (B & 0xFFFF)
                newmi = (ah, bh)
            elif opc == 16 or opc == 17 or opc == 18 or opc == 19:   # SETK SETX WZ WF
                res = 0
            elif opc == 20:   # RSQ
                res = RSQ_TAB[A & 31]
            elif opc in (0, 21, 22, 23):
                res = 0
            else:
                raise ValueError(f"bad opcode {opc} at {pc}")
            if we:
                R[(rd + x_old) & 31 if xd else rd] = res
            if fe:
                self.Z = int(res == 0)
                self.N = res >> 31
                if carry is not None:
                    self.C = carry
            if so == 1:
                self.S |= int(res != 0)
            elif so == 2:
                self.S = int(res != 0)
            elif so == 3:
                self.S = 0
            # registers effective the next clock
            self.P = self.mi[0] * self.mi[1]
            self.EV = self.ext(self.XI_D) if self.ext is not None else 0
            self.XI_D = self.XI
            if opc == 23:
                self.XI = B & 31
            if newmi is not None:
                self.mi = newmi
            if opc == 16:
                self.K = B & 63
            elif opc == 17:     # SETX: X = B, or X + B with xd
                self.X = ((x_old if xd else 0) + B) & 31
            elif opc == 18:     # WZ: word imm[1:0] (+ X, or + (X >> 1) with imm[3], when xd)
                w = imm & 3
                if xd:
                    w = (w + ((x_old >> 1) if (imm & 8) else x_old)) & 3
                if imm & 4:
                    self.ZM[w] = A
                else:
                    self.ZA[w] = A
            elif opc == 19:
                if imm & 1:
                    self.FM = A & 15
                else:
                    self.FA = A & 15
            # next pc (XZ / NXZ see X before this instruction)
            c = cond
            if c == 13:        # RET
                nxt = self.stack[0]
                self.stack = [self.stack[1], self.stack[1]]
            elif c == 14:      # DISP (index: the instruction's result)
                nxt = (tgt + (res & 31)) & 2047
            else:
                if c == 0:
                    t = False
                elif c == 1 or c == 12:
                    t = True
                elif c == 2:
                    t = self.Z == 1
                elif c == 3:
                    t = self.Z == 0
                elif c == 4:
                    t = self.C == 1
                elif c == 5:
                    t = self.C == 0
                elif c == 6:
                    t = self.N == 1
                elif c == 7:
                    t = self.N == 0
                elif c == 8:
                    t = self.S == 1
                elif c == 9:
                    t = self.S == 0
                elif c == 10:
                    t = (self.J >> (amt & 31)) & 1 == 1
                elif c == 11:
                    t = (self.J >> (amt & 31)) & 1 == 0
                elif c == 15:
                    t = x_old == 0
                elif c == 16:
                    t = x_old != 0
                else:
                    raise ValueError(f"bad cond {c} at {pc}")
                if c == 12:    # CALL
                    self.stack = [pc + 1, self.stack[0]]
                nxt = tgt if t else pc + 1
            if opc == 21:      # DONE
                break
            if opc == 22 and on_yield is not None:
                on_yield(self)
            pc = nxt
        self.cycles += n
        return n


def rom_verilog(rom: list[int], depth: int, name: str = "mn_ux_rom", src: str = "") -> str:
    """The ROM module: a synchronous-read memory with the microcode as its initial contents."""
    aw = (depth - 1).bit_length()
    lines = [
        f"// {name}: the microcode of mn_ux (WP39), {len(rom)} of {depth} words. GENERATED by",
        "// mncore/rtl/fpu/ux/gen_rom.py from mncore/rtl/fpu/ux/ucode.py -- do not edit by hand.",
        f"// {src}",
        "// Synchronous read (BSRAM): q is the word at the address of the clock before.",
        "`default_nettype none",
        f"module {name} (",
        "    input  wire        clk,",
        f"    input  wire [{aw - 1}:0]  addr,",
        f"    output reg  [{WIDTH - 1}:0] q",
        ");",
        f"    reg [{WIDTH - 1}:0] rom [0:{depth - 1}];",
        "    integer i;",
        "    initial begin",
        f"        for (i = 0; i < {depth}; i = i + 1) rom[i] = {WIDTH}'d0;",
    ]
    for i, w in enumerate(rom):
        lines.append(f"        rom[{i}] = {WIDTH}'h{w:016x};")
    lines += [
        "    end",
        "    always @(posedge clk) q <= rom[addr];",
        "endmodule",
        "`default_nettype wire",
        "",
    ]
    return "\n".join(lines)
