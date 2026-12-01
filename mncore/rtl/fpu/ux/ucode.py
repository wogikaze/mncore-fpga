"""The microcode of mn_ux (WP39): MAU vector slots, FP ALU instructions, block-float conversion.

Generated with the assembler of ux.py; gen_rom.py writes mncore/rtl/fpu/mn_ux_rom.v. The semantics are
those of mncore/rtl/fpu/SPEC.md (the official emulator); every routine is checked against the unit
vectors by test_ucode.py before it goes into the ROM.

Jobs (the client writes the operand words into R[0..19], then starts kind k at address k):
  0 MAU slot   a = R8..R11, b = R12..R15, c = R16..R19 (word 0 = bus bits 127:96); result ZM, FM
  1 FP ALU     x = R0..R3, y = R4..R7 (already rounded for `r`); result ZA, FA. Keeps R8..R19.
  2 BFN        x of PE p = R[4p .. 4p+3]; results replace them, YIELD after each PE with ZA = its
               result (the client copies ZA)
Job word J:
  [2:0] kind, [4:3] dmode
  MAU:   [5] round_out [6] passa [7] zeroc [8] nomul (dvfma u/d: this PE does not multiply)
         [9] signa [10] signb [11] signc [12] exta [13] extb [14] extc
  FPALU: [9:5] aluop [10] is_unsigned [13:11] iselb
  BFN:   [9:5] aluop [13:11] iselb
"""
from __future__ import annotations

from ux import Asm

# ------------------------------------------------------------------------------------------ job bits
J_DM0, J_DM1, J_RND, J_PA, J_ZC, J_NOMUL = 3, 4, 5, 6, 7, 8
J_SA, J_SB, J_SC, J_EA, J_EB, J_EC = 9, 10, 11, 12, 13, 14
J_UNS = 10
# kinds (entry addresses): 0 MAU slot, 1 ALU (FP and integer), 2 block float, 3 / 4 imm (J = the payload;
# 4: with u), 5 an L1BM reduction item (gen_rrn)

# ------------------------------------------------------------------------------------------ registers
X0, Y0, A0, B0, C0 = 0, 4, 8, 12, 16
W = [20, 21, 22, 23, 24]
ZR = 31


def I(v):
    return ("I", v)


def IH(v):
    return ("IH", v)


class Gen:
    def __init__(self):
        self.a = Asm()
        self.k = 0

    def lab(self, base: str) -> str:
        self.k += 1
        return f"{base}.{self.k}"

    def L(self, name):
        self.a.L(name)

    # ---- instructions
    def op(self, opc, rd=0, ra=0, b=None, **kw):
        return self.a.emit(opc, rd, ra, b, **kw)

    def mov(self, rd, b, **kw):
        return self.op("MOV", rd, 0, b, **kw)

    def add(self, rd, ra, b, **kw):
        return self.op("ADD", rd, ra, b, **kw)

    def adc(self, rd, ra, b, **kw):
        return self.op("ADC", rd, ra, b, **kw)

    def sub(self, rd, ra, b, **kw):
        return self.op("SUB", rd, ra, b, **kw)

    def sbc(self, rd, ra, b, **kw):
        return self.op("SBC", rd, ra, b, **kw)

    def rsb(self, rd, ra, b, **kw):
        return self.op("RSB", rd, ra, b, **kw)

    def rsc(self, rd, ra, b, **kw):
        return self.op("RSC", rd, ra, b, **kw)

    def and_(self, rd, ra, b, **kw):
        return self.op("AND", rd, ra, b, **kw)

    def or_(self, rd, ra, b, **kw):
        return self.op("OR", rd, ra, b, **kw)

    def xor(self, rd, ra, b, **kw):
        return self.op("XOR", rd, ra, b, **kw)

    def andn(self, rd, ra, b, **kw):
        return self.op("ANDN", rd, ra, b, **kw)

    def fsr(self, rd, hi, lo, n, **kw):
        """rd = ({hi, lo} >> n)[31:0]; n an int or 'K'."""
        if n == "K":
            return self.op("FSR", rd, hi, lo, ka=1, **kw)
        return self.op("FSR", rd, hi, lo, amt=n, **kw)

    def fsl(self, rd, hi, lo, n, **kw):
        """rd = ({hi, lo} << n)[63:32]."""
        if n == "K":
            return self.op("FSL", rd, hi, lo, ka=1, **kw)
        return self.op("FSL", rd, hi, lo, amt=n, **kw)

    def shr(self, rd, a, n, **kw):      # rd = a >> n (logical)
        return self.fsr(rd, ZR, a, n, **kw)

    def shl(self, rd, a, n, **kw):      # rd = a << n
        return self.fsl(rd, a, ZR, n, **kw)

    def lzc(self, rd, ra, **kw):
        return self.op("LZC", rd, ra, None, **kw)

    def mul(self, ra, rb, hsel, **kw):
        """P <- A half x B half; hsel 'll' 'lh' 'hl' 'hh' (A, B)."""
        amt = {"ll": 0, "lh": 1, "hl": 2, "hh": 3}[hsel]
        return self.op("MUL", 0, ra, rb, amt=amt, **kw)

    def setk(self, b, **kw):
        return self.op("SETK", 0, 0, b, **kw)

    def setx(self, b, **kw):
        return self.op("SETX", 0, 0, b, **kw)

    def wz(self, word, ra, zm=True, half_x=False, **kw):
        """ZM / ZA word (word + X with xd = 1, + (X >> 1) with half_x) <- R[ra]."""
        return self.op("WZ", 0, ra, I((4 if zm else 0) | (8 if half_x else 0) | word), **kw)

    def wf(self, ra, fm=True, **kw):
        return self.op("WF", 0, ra, I(1 if fm else 0), **kw)

    def nop(self, **kw):
        return self.op("NOP", **kw)

    def seti(self, b, **kw):            # external index XI = B[3:0] (EV two clocks later)
        return self.op("SETI", 0, 0, b, **kw)

    def jmp(self, t):
        return self.op("NOP", cond="JMP", tgt=t)

    def jb(self, bit, t):
        return self.op("NOP", cond="JB", tgt=t, jb=bit)

    def njb(self, bit, t):
        return self.op("NOP", cond="NJB", tgt=t, jb=bit)

    def call(self, t):
        return self.op("NOP", cond="CALL", tgt=t)

    def ret(self):
        return self.op("NOP", cond="RET")

    def done(self):
        return self.op("DONE")

    # ---------------------------------------------------------------------------------- decoding
    # A decoded operand: CL (bit 31 sign, bit 0 zero, bit 1 infinity), E (biased exponent field of its
    # format), M (significand with the hidden bit; d: M1 the high 21 bits, M0 the low 32).
    def dec_s(self, w, CL, E, M, nxt, t):
        """single in register w (all 32 bits)."""
        z, i = self.lab("ds_z"), self.lab("ds_i")
        self.and_(CL, w, IH(0x8000))
        self.shr(E, w, 23)
        self.and_(E, E, I(0xFF), fe=1, cond="Z", tgt=z)
        self.sub(t, E, I(0xFF), fe=1, cond="Z", tgt=i)
        self.andn(M, w, IH(0xFF80))
        self.or_(M, M, IH(0x0080), cond="JMP", tgt=nxt)
        self.L(z)
        self.or_(CL, CL, I(1), cond="JMP", tgt=nxt)
        self.L(i)
        self.or_(CL, CL, I(2), cond="JMP", tgt=nxt)

    def dec_h(self, w, CL, E, M, nxt, t):
        """half in the low 16 bits of register w (upper bits 0)."""
        z, i = self.lab("dh_z"), self.lab("dh_i")
        self.shl(CL, w, 16)
        self.and_(CL, CL, IH(0x8000))
        self.shr(E, w, 9)
        self.and_(E, E, I(0x3F), fe=1, cond="Z", tgt=z)
        self.sub(t, E, I(0x3F), fe=1, cond="Z", tgt=i)
        self.and_(M, w, I(0x1FF))
        self.or_(M, M, I(0x200), cond="JMP", tgt=nxt)
        self.L(z)
        self.or_(CL, CL, I(1), cond="JMP", tgt=nxt)
        self.L(i)
        self.or_(CL, CL, I(2), cond="JMP", tgt=nxt)

    def dec_d(self, hi, lo, CL, E, M1, M0, nxt, t):
        z, i = self.lab("dd_z"), self.lab("dd_i")
        self.and_(CL, hi, IH(0x8000))
        self.shr(E, hi, 20)
        self.and_(E, E, I(0x7FF), fe=1, cond="Z", tgt=z)
        self.sub(t, E, I(0x7FF), fe=1, cond="Z", tgt=i)
        self.andn(M1, hi, IH(0xFFF0))
        self.or_(M1, M1, IH(0x0010))
        self.or_(M0, lo, ZR, cond="JMP", tgt=nxt)
        self.L(z)
        self.or_(CL, CL, I(1), cond="JMP", tgt=nxt)
        self.L(i)
        self.or_(CL, CL, I(2), cond="JMP", tgt=nxt)

    def dec_r(self, w, CL, E, M, nxt, t):
        """half from the single in w with the `r` option (official r_round: clamp(E - 96 + carry, 0, 63),
        mantissa 23 -> 9 bits nearest even)."""
        z, i, nc = self.lab("dr_z"), self.lab("dr_i"), self.lab("dr_nc")
        self.and_(CL, w, IH(0x8000))
        self.shr(E, w, 23)
        self.and_(E, E, I(0xFF), fe=1, cond="Z", tgt=z)
        self.andn(M, w, IH(0xFF80))
        self.or_(M, M, IH(0x0080))                 # 24-bit significand
        self.shr(t, M, 14)
        self.and_(t, t, I(1))                       # lsb of the kept 10 bits
        self.add(t, t, I(0x1FFF))
        self.add(M, M, t)
        self.shr(M, M, 14)                          # 10 bits, or 0x400 on a carry
        self.sub(t, M, I(0x400), fe=1, cond="NZ", tgt=nc)
        self.mov(M, I(0x200))
        self.add(E, E, I(1))
        self.L(nc)
        self.sub(E, E, I(96), fe=1, cond="N", tgt=z)
        self.op("NOP", cond="Z", tgt=z)
        self.sub(t, E, I(63), fe=1, cond="NN", tgt=i, src="E_h >= 63: infinity")
        self.jmp(nxt)
        self.L(z)
        self.or_(CL, CL, I(1), cond="JMP", tgt=nxt)
        self.L(i)
        self.or_(CL, CL, I(2), cond="JMP", tgt=nxt)

    # ---------------------------------------------------------------------------------- rounding
    # ROUND: the value sign SG * W * 2^EG (W = the window words W0..W4, EG the unbiased exponent of
    # W0 bit 0) rounded to nearest even into the output format of the job (d / s / h by FO: 0, 1, 2),
    # overflow -> signed infinity, underflow and zero -> +0. Result: RES (s: 32 bits; h: 16 bits low),
    # d: RH, RL.
    def gen_round(self):
        g = self
        H, L, LZ, E, SG, EG, FO, RES, RL, t, t2 = R_H, R_L, R_LZ, R_E, R_SG, R_EG, R_FO, R_RES, R_RL, R_T, R_T2
        g.L("ROUND5")
        g.mov(t, W[4], we=0, fe=1, cond="NZ", tgt="RT4")
        g.mov(t, W[3], we=0, fe=1, cond="NZ", tgt="RT3")
        g.L("ROUND3")
        g.mov(t, W[2], we=0, fe=1, cond="NZ", tgt="RT2")
        g.L("ROUND2")
        g.mov(t, W[1], we=0, fe=1, cond="NZ", tgt="RT1")
        g.mov(t, W[0], we=0, fe=1, cond="NZ", tgt="RT0")
        g.jmp("RZERO")
        for k in (4, 3, 2, 1, 0):
            g.L(f"RT{k}")
            g.lzc(LZ, W[k], so=3)
            g.setk(LZ)
            g.fsl(H, W[k], W[k - 1] if k >= 1 else ZR, "K")
            if k >= 1:
                g.fsl(L, W[k - 1], W[k - 2] if k >= 2 else ZR, "K")
            else:
                g.mov(L, I(0))
            if k >= 2:
                g.fsl(t, W[k - 2], ZR, "K", so=1)
            for j in range(k - 3, -1, -1):
                g.mov(t, W[j], so=1)
            g.sub(E, EG, LZ)
            g.add(E, E, I(32 * k + 31))
            g.mov(t, FO, we=0, cond="DISP", tgt="RFMT")
        g.L("RFMT")
        g.jmp("R_D")
        g.jmp("R_S")
        g.jmp("R_H")
        # ---- double: kept {H, L[31:11]}, round L[10], sticky L[9:0] | S
        g.L("R_D")
        nx = g.lab("rd")
        g.op("NOP", cond="NS", tgt=nx)
        g.or_(L, L, I(1))
        g.L(nx)
        g.shr(t, L, 11)
        g.and_(t, t, I(1))
        g.add(t, t, I(0x3FF))
        g.add(L, L, t, fe=1)
        g.adc(H, H, I(0), fe=1)
        nc = g.lab("rd_nc")
        g.add(E, E, I(1023), cond="NC", tgt=nc)
        g.add(E, E, I(1))
        g.L(nc)
        g.sub(t, E, I(2047), fe=1, cond="NN", tgt="R_INF")
        g.sub(t, E, I(1), fe=1, cond="N", tgt="RZERO")
        g.fsr(RL, H, L, 11)
        g.shr(t, H, 11)
        g.andn(t, t, IH(0xFFF0))
        g.shl(t2, E, 20)
        g.or_(t, t, t2)
        g.and_(t2, SG, IH(0x8000))
        g.or_(RES, t, t2)
        g.ret()
        # ---- single: kept H[31:8], round H[7], sticky H[6:0] | L | S
        g.L("R_S")
        nx = g.lab("rs")
        g.mov(t, L, so=1, cond="NS", tgt=nx)
        g.or_(H, H, I(1))
        g.L(nx)
        g.shr(t, H, 8)
        g.and_(t, t, I(1))
        g.add(t, t, I(0x7F))
        g.add(H, H, t, fe=1)
        nc = g.lab("rs_nc")
        g.add(E, E, I(127), cond="NC", tgt=nc)
        g.add(E, E, I(1))
        g.L(nc)
        g.sub(t, E, I(255), fe=1, cond="NN", tgt="R_INF")
        g.sub(t, E, I(1), fe=1, cond="N", tgt="RZERO")
        g.shr(t, H, 8)
        g.andn(t, t, IH(0xFF80))
        g.shl(t2, E, 23)
        g.or_(t, t, t2)
        g.and_(t2, SG, IH(0x8000))
        g.or_(RES, t, t2)
        g.ret()
        # ---- half: kept H[31:22], round H[21], sticky H[20:0] | L | S
        g.L("R_H")
        nx = g.lab("rh")
        g.mov(t, L, so=1, cond="NS", tgt=nx)
        g.or_(H, H, I(1))
        g.L(nx)
        g.shr(t, H, 22)
        g.and_(t, t, I(1))
        g.add(t, t, I(0xFFFF))
        g.add(t, t, IH(0x1F))
        g.add(H, H, t, fe=1)
        nc = g.lab("rh_nc")
        g.add(E, E, I(31), cond="NC", tgt=nc)
        g.add(E, E, I(1))
        g.L(nc)
        g.sub(t, E, I(63), fe=1, cond="NN", tgt="R_INF")
        g.sub(t, E, I(1), fe=1, cond="N", tgt="RZERO")
        g.shr(t, H, 22)
        g.and_(t, t, I(0x1FF))
        g.shl(t2, E, 9)
        g.or_(t, t, t2)
        g.shr(t2, SG, 16)
        g.and_(t2, t2, I(0x8000))
        g.or_(RES, t, t2)
        g.ret()
        # ---- infinity with sign SG; +0
        g.L("R_INF")
        g.and_(t2, SG, IH(0x8000))
        g.mov(RL, I(0))
        g.mov(t, FO, we=0, cond="DISP", tgt="RINFT")
        g.L("RINFT")
        g.or_(RES, t2, IH(0x7FF0), cond="RET")
        g.or_(RES, t2, IH(0x7F80), cond="RET")
        g.shr(t2, t2, 16)
        g.or_(RES, t2, I(0x7E00), cond="RET")
        g.L("RZERO")
        g.mov(RL, I(0))
        g.mov(RES, I(0), cond="RET")


# ROUND registers (shared by all the MAU paths; see the register plan in gen_mau)
R_H, R_L, R_LZ, R_E, R_SG, R_EG, R_FO, R_RES, R_RL, R_T, R_T2 = 1, 4, 2, 27, 26, 27, 30, 5, 0, 23, 3


def gen_mau(g: Gen):
    """MAU vector slot (SPEC.md WP12 section 3)."""
    # dispatch on dmode: 00 d, 01 f, 10 h, 11 g (as f)
    t = R_T
    g.L("MAU")
    g.mov(t, "J")
    g.shr(t, t, 3)
    g.and_(t, t, I(3), cond="DISP", tgt="MAUT")
    g.L("MAUT")
    g.jmp("D_SLOT")
    g.jmp("F_SLOT")
    g.jmp("H_SLOT")
    g.jmp("F_SLOT")
    gen_d_slot(g)
    gen_fh_slot(g, "F")
    gen_fh_slot(g, "H")


# ------------------------------------------------------------------------------------------ d slot
def gen_d_slot(g: Gen):
    # registers: a, b, c decoded; product G (3 words) and O (odd columns); window W0..W4
    CLa, Ea, Ma0, Ma1, CLb, Eb, Mb0, Mb1 = 0, 1, 2, 3, 4, 5, 6, 7
    G0, G1, G2, O0, O1, O2, T, T2 = 8, 9, 10, 11, 12, 13, 14, 15
    SP, DD, EP = 16, 17, 18
    CLc, Ec, Mc0, Mc1 = 25, 19, 28, 29
    FO, SG, EG, RES, RL = R_FO, R_SG, R_EG, R_RES, R_RL
    g.L("D_SLOT")
    # output format: d (0) or single (1) with round_out
    g.mov(FO, I(0))
    nr = g.lab("d_nr")
    g.njb(J_RND, nr)
    g.mov(FO, I(1))
    g.L(nr)
    # ---- a
    l_ad, l_aok, l_as = g.lab("da_d"), g.lab("da_ok"), g.lab("da_s")
    g.njb(J_EA, l_ad)
    g.dec_s(A0, CLa, Ea, Ma0, l_as, T)
    g.L(l_ad)
    g.dec_d(A0, A0 + 1, CLa, Ea, Ma1, Ma0, l_aok, T)
    g.L(l_as)            # single -> double: E + 896, significand << 29
    g.add(Ea, Ea, I(896))
    g.shr(Ma1, Ma0, 3)
    g.shl(Ma0, Ma0, 29)
    g.L(l_aok)
    # ---- b (passa: 1.0)
    l_bd, l_bok, l_bs, l_b1 = g.lab("db_d"), g.lab("db_ok"), g.lab("db_s"), g.lab("db_1")
    g.jb(J_PA, l_b1)
    g.njb(J_EB, l_bd)
    g.dec_s(B0, CLb, Eb, Mb0, l_bs, T)
    g.L(l_bd)
    g.dec_d(B0, B0 + 1, CLb, Eb, Mb1, Mb0, l_bok, T)
    g.L(l_bs)
    g.add(Eb, Eb, I(896))
    g.shr(Mb1, Mb0, 3)
    g.shl(Mb0, Mb0, 29, cond="JMP", tgt=l_bok)
    g.L(l_b1)
    g.mov(CLb, I(0))
    g.mov(Eb, I(1023))
    g.mov(Mb1, IH(0x0010))
    g.mov(Mb0, I(0))
    g.L(l_bok)
    # ---- c (zeroc: +0)
    l_cd, l_cok, l_cs, l_c0 = g.lab("dc_d"), g.lab("dc_ok"), g.lab("dc_s"), g.lab("dc_0")
    g.jb(J_ZC, l_c0)
    g.njb(J_EC, l_cd)
    g.dec_s(C0, CLc, Ec, Mc0, l_cs, T)
    g.L(l_cd)
    g.dec_d(C0, C0 + 1, CLc, Ec, Mc1, Mc0, l_cok, T)
    g.L(l_cs)
    g.add(Ec, Ec, I(896))
    g.shr(Mc1, Mc0, 3)
    g.shl(Mc0, Mc0, 29, cond="JMP", tgt=l_cok)
    g.L(l_c0)
    g.mov(CLc, I(1))
    g.L(l_cok)
    # ---- signs (not for passa's b, zeroc's c); nomul: a = b = +0
    l = g.lab("d_sa")
    g.njb(J_SA, l)
    g.xor(CLa, CLa, IH(0x8000))
    g.L(l)
    l = g.lab("d_sb")
    g.jb(J_PA, l)
    g.njb(J_SB, l)
    g.xor(CLb, CLb, IH(0x8000))
    g.L(l)
    l = g.lab("d_sc")
    g.jb(J_ZC, l)
    g.njb(J_SC, l)
    g.xor(CLc, CLc, IH(0x8000))
    g.L(l)
    l = g.lab("d_mul")
    g.njb(J_NOMUL, l)
    g.mov(CLa, I(1))
    g.mov(CLb, I(1))
    g.L(l)
    # ---- classes
    g.xor(SP, CLa, CLb)
    g.or_(T, CLa, CLb)
    g.and_(T2, T, I(1), fe=1, cond="NZ", tgt="D_PZ")
    g.and_(T2, T, I(2), fe=1, cond="NZ", tgt="D_PI")
    g.and_(T2, CLc, I(2), fe=1, cond="NZ", tgt="D_CINF")
    g.and_(T2, CLc, I(1), fe=1, cond="NZ", tgt="D_PONLY")
    # ---- both finite: d = Ec - Ea - Eb + 1023
    g.add(EP, Ea, Eb)
    g.sub(DD, Ec, EP)
    g.add(DD, DD, I(1023))
    g.sub(T, DD, I(55), fe=1, cond="NN", tgt="D_CONLY")     # product dropped
    g.call("D_PROD")
    for k in range(5):
        g.mov(W[k], I(0))
    # c dropped when d <= -90
    g.add(T, DD, I(89), fe=1, cond="N", tgt="D_ADD")
    # e = d + 36: left shift by e, or right shift by -e with the jam
    g.add(T, DD, I(36), fe=1, cond="N", tgt="D_CR")
    g.and_(T2, T, I(31))
    g.setk(T2)
    g.shr(T2, T, 5)
    g.setx(T2)
    g.fsl(W[0], Mc0, ZR, "K", xd=1)
    g.fsl(W[1], Mc1, Mc0, "K", xd=1)
    g.fsl(W[2], ZR, Mc1, "K", xd=1, cond="JMP", tgt="D_ADD")
    g.L("D_CR")
    g.rsb(T, T, I(0))                       # s = -e (1 .. 53)
    g.sub(T2, T, I(32), fe=1, cond="NN", tgt="D_CR32")
    g.setk(T)
    g.fsr(W[0], Mc1, Mc0, "K")
    g.fsr(W[1], ZR, Mc1, "K")
    g.fsr(T, Mc0, ZR, "K", so=2, cond="NS", tgt="D_ADD")
    g.or_(W[0], W[0], I(1), cond="JMP", tgt="D_ADD")
    g.L("D_CR32")
    g.setk(T2)                              # s - 32 (0 .. 21)
    g.fsr(W[0], ZR, Mc1, "K")
    g.fsr(T, Mc1, ZR, "K", so=2)
    g.mov(T, Mc0, so=1, cond="NS", tgt="D_ADD")
    g.or_(W[0], W[0], I(1))
    g.L("D_ADD")
    g.xor(T, SP, CLc, fe=1, cond="N", tgt="D_SUB")
    g.add(W[0], W[0], G0, fe=1)
    g.adc(W[1], W[1], G1, fe=1)
    g.adc(W[2], W[2], G2, fe=1)
    g.adc(W[3], W[3], I(0), fe=1)
    g.adc(W[4], W[4], I(0))
    g.mov(SG, SP, cond="JMP", tgt="D_EG")
    g.L("D_SUB")
    g.rsb(W[0], W[0], G0, fe=1)
    g.rsc(W[1], W[1], G1, fe=1)
    g.rsc(W[2], W[2], G2, fe=1)
    g.rsc(W[3], W[3], I(0), fe=1)
    g.rsc(W[4], W[4], I(0), fe=1)
    g.mov(SG, SP, cond="C", tgt="D_EG")
    for k in range(5):
        g.op("RSB" if k == 0 else "RSC", W[k], W[k], I(0), fe=1)
    g.mov(SG, CLc)
    g.L("D_EG")                             # grid exponent: Ea + Eb - 2046 - 88
    g.sub(EG, EP, I(2134))
    g.call("ROUND5")
    g.jmp("D_OUT")
    # ---- product only (c = 0)
    g.L("D_PONLY")
    g.add(EP, Ea, Eb)
    g.call("D_PROD")
    g.mov(W[0], G0)
    g.mov(W[1], G1)
    g.mov(W[2], G2)
    g.mov(W[3], I(0))
    g.mov(W[4], I(0))
    g.mov(SG, SP, cond="JMP", tgt="D_EG")
    # ---- c only (product 0 or dropped)
    g.L("D_CONLY")
    g.mov(W[0], Mc0)
    g.mov(W[1], Mc1)
    g.mov(W[2], I(0))
    g.mov(W[3], I(0))
    g.mov(W[4], I(0))
    g.mov(SG, CLc)
    g.sub(EG, Ec, I(1075))                  # 1023 + 52
    g.call("ROUND5")
    g.jmp("D_OUT")
    # ---- product zero: c inf -> inf(sc); c zero -> +0; else c only
    g.L("D_PZ")
    g.and_(T2, CLc, I(2), fe=1, cond="NZ", tgt="D_CINF")
    g.and_(T2, CLc, I(1), fe=1, cond="Z", tgt="D_CONLY")
    g.call("RZERO")
    g.jmp("D_OUT")
    # ---- product infinite: c inf -> sign sp & sc; else sp
    g.L("D_PI")
    g.mov(SG, SP)
    g.and_(T2, CLc, I(2), fe=1, cond="Z", tgt="D_INF")
    g.and_(SG, SP, CLc, cond="JMP", tgt="D_INF")
    g.L("D_CINF")
    g.mov(SG, CLc)
    g.L("D_INF")
    g.call("R_INF")
    g.L("D_OUT")
    # result: d -> ZM0 = RES, ZM1 = RL; s -> ZM0 = RES; flags p = sign 0: d {4{p}}, dr {p, p, 0, 0}
    g.wz(0, RES)
    l1, l2 = g.lab("d_o1"), g.lab("d_o2")
    g.mov(T, FO, we=0, fe=1, cond="NZ", tgt=l1)
    g.wz(1, RL, cond="JMP", tgt=l2)
    g.L(l1)
    g.wz(1, ZR)
    g.L(l2)
    g.wz(2, ZR)
    g.wz(3, ZR)
    lf = g.lab("d_neg")
    g.mov(T, I(0))
    g.and_(T2, RES, IH(0x8000), fe=1, cond="NZ", tgt=lf)
    g.mov(T, I(0xF))
    g.mov(T2, FO, fe=1, cond="Z", tgt=lf)
    g.mov(T, I(0xC))
    g.L(lf)
    g.wf(T)
    g.done()
    # ---- the product P_g = (Sa * Sb - a0 b0 + 2^30 [a0 b0 != 0]) >> 16 into G0..G2 (digits of 16
    # bits: a0 a1 = Ma0 lo hi, a2 a3 = Ma1 lo hi). Columns k = i + j - 1: even k in G[k / 2], odd k in
    # O[(k - 1) / 2] (weight 2^16 more), then G += O << 16.
    g.L("D_PROD")
    g.mul(Ma0, Mb0, "lh")          # a0 b1
    g.mul(Ma0, Mb0, "hl")          # a1 b0
    g.mov(G0, "P")
    g.add(G0, G0, "P", fe=1)
    g.mul(Ma0, Mb1, "ll")          # a0 b2
    g.adc(G1, ZR, I(0))
    g.mov(O0, "P")
    g.mul(Ma0, Mb0, "hh")          # a1 b1
    g.mul(Ma1, Mb0, "ll")          # a2 b0
    g.add(O0, O0, "P", fe=1)
    g.adc(O1, ZR, I(0))
    g.add(O0, O0, "P", fe=1)
    g.adc(O1, O1, I(0))
    g.mul(Ma0, Mb1, "lh")          # a0 b3
    g.mul(Ma0, Mb1, "hl")          # a1 b2
    g.add(G1, G1, "P", fe=1)
    g.adc(G2, ZR, I(0))
    g.add(G1, G1, "P", fe=1)
    g.mul(Ma1, Mb0, "lh")          # a2 b1
    g.adc(G2, G2, I(0))
    g.mul(Ma1, Mb0, "hl")          # a3 b0
    g.add(G1, G1, "P", fe=1)
    g.adc(G2, G2, I(0))
    g.add(G1, G1, "P", fe=1)
    g.adc(G2, G2, I(0))
    g.mul(Ma0, Mb1, "hh")          # a1 b3
    g.mul(Ma1, Mb1, "ll")          # a2 b2
    g.add(O1, O1, "P", fe=1)
    g.adc(O2, ZR, I(0))
    g.add(O1, O1, "P", fe=1)
    g.mul(Ma1, Mb0, "hh")          # a3 b1
    g.adc(O2, O2, I(0))
    g.mul(Ma1, Mb1, "lh")          # a2 b3
    g.add(O1, O1, "P", fe=1)
    g.adc(O2, O2, I(0))
    g.add(G2, G2, "P")
    g.mul(Ma1, Mb1, "hl")          # a3 b2
    g.mul(Ma1, Mb1, "hh")          # a3 b3
    g.add(G2, G2, "P")
    g.add(O2, O2, "P")
    # G += O << 16
    g.shl(T, O0, 16)
    g.add(G0, G0, T, fe=1)
    g.fsl(T, O1, O0, 16)
    g.adc(G1, G1, T, fe=1)
    g.fsl(T, O2, O1, 16)
    g.adc(G2, G2, T)
    # the dropped a0 b0: + 2^14 when both are non-zero
    l = g.lab("dp_nc")
    g.and_(T, Ma0, I(0xFFFF), fe=1, cond="Z", tgt=l)
    g.and_(T, Mb0, I(0xFFFF), fe=1, cond="Z", tgt=l)
    g.add(G0, G0, I(0x4000), fe=1)
    g.adc(G1, G1, I(0), fe=1)
    g.adc(G2, G2, I(0))
    g.L(l)
    g.ret()


# ------------------------------------------------------------------------------------------ f / h slots
def gen_fh_slot(g: Gen, m: str):
    """f (2 lanes of single) or h (4 lanes: a, b half, c single) slots.

    The lanes run from the last to the first, X = the lane (operands: word X, or half X of the bus).
    Registers: decoded a, b, c in R0..R7 / R25; the product G0 = R28, G1 = R0 (CLa is dead by then);
    window W0..W2; ZW = R24 assembles two half results (ZW = {res, ZW[31:16]}); FLG = R29 collects the
    flags from the top ({p, FLG[31:1]}); FO = R30 the output format (1 single, 2 half).
    """
    CLa, Ea, Ma, CLb, Eb, Mb, CLc, Ec = 0, 1, 2, 3, 4, 5, 6, 7
    ZW, Mc, SP, DD, G0, G1, FLG = 24, 25, 26, 27, 28, 0, 29
    FO, SG, EG, RES, t, t2 = R_FO, R_SG, R_EG, R_RES, R_T, R_T2
    T, T2, T3 = 1, 3, 4                      # product temporaries (Ea, CLb, Eb are dead by then)
    DT = W[0]                                # decoding temporary (the window is not in use yet)
    f = (m == "F")
    nl = 2 if f else 4
    P_ = m + "_"
    g.L(m + "_SLOT")
    g.mov(FO, I(1))
    nr = g.lab(P_ + "nr")
    g.njb(J_RND, nr)
    g.mov(FO, I(2))
    g.L(nr)
    for k in range(4):
        g.wz(k, ZR)
    g.mov(FLG, I(0))
    g.setx(I(nl - 1))
    g.L(P_ + "LANE")
    # ---- a: f: single word X, or (e) half X -> single; h: half X, or (r) single word X -> half
    la_alt, la_ok, la_cv = g.lab(P_ + "a2"), g.lab(P_ + "aok"), g.lab(P_ + "acv")
    g.jb(J_EA, la_alt)
    if f:
        g.or_(t, A0, ZR, am=1)
        g.dec_s(t, CLa, Ea, Ma, la_ok, DT)
        g.L(la_alt)
        g.or_(t, A0, ZR, am=2)
        g.dec_h(t, CLa, Ea, Ma, la_cv, DT)
        g.L(la_cv)
        g.add(Ea, Ea, I(96))
        g.shl(Ma, Ma, 14)
    else:
        g.or_(t, A0, ZR, am=2)
        g.dec_h(t, CLa, Ea, Ma, la_ok, DT)
        g.L(la_alt)
        g.or_(t, A0, ZR, am=1)
        g.dec_r(t, CLa, Ea, Ma, la_ok, DT)
        g.L(la_cv)
    g.L(la_ok)
    l = g.lab(P_ + "sa")
    g.njb(J_SA, l)
    g.xor(CLa, CLa, IH(0x8000))
    g.L(l)
    # ---- b (passa: 1.0)
    lb_alt, lb_ok, lb_cv, lb_1 = g.lab(P_ + "b2"), g.lab(P_ + "bok"), g.lab(P_ + "bcv"), g.lab(P_ + "b1")
    g.jb(J_PA, lb_1)
    g.jb(J_EB, lb_alt)
    if f:
        g.or_(t, B0, ZR, am=1)
        g.dec_s(t, CLb, Eb, Mb, lb_cv, DT)
        g.L(lb_alt)
        g.or_(t, B0, ZR, am=2)
        g.dec_h(t, CLb, Eb, Mb, lb_cv + "h", DT)
        g.L(lb_cv + "h")
        g.add(Eb, Eb, I(96))
        g.shl(Mb, Mb, 14)
        g.L(lb_cv)
    else:
        g.or_(t, B0, ZR, am=2)
        g.dec_h(t, CLb, Eb, Mb, lb_cv, DT)
        g.L(lb_alt)
        g.or_(t, B0, ZR, am=1)
        g.dec_r(t, CLb, Eb, Mb, lb_cv, DT)
        g.L(lb_cv)
    l = g.lab(P_ + "sb")
    g.njb(J_SB, l)
    g.xor(CLb, CLb, IH(0x8000), cond="JMP", tgt=lb_ok)
    g.L(l)
    g.jmp(lb_ok)
    g.L(lb_1)
    g.mov(CLb, I(0))
    if f:
        g.mov(Eb, I(127))
        g.mov(Mb, IH(0x0080))
    else:
        g.mov(Eb, I(31))
        g.mov(Mb, I(0x200))
    g.L(lb_ok)
    # ---- c (single, or (e) half -> single; zeroc: +0)
    lc_alt, lc_ok, lc_cv, lc_0 = g.lab(P_ + "c2"), g.lab(P_ + "cok"), g.lab(P_ + "ccv"), g.lab(P_ + "c0")
    g.jb(J_ZC, lc_0)
    g.jb(J_EC, lc_alt)
    g.or_(t, C0, ZR, am=1)
    g.dec_s(t, CLc, Ec, Mc, lc_cv, DT)
    g.L(lc_alt)
    g.or_(t, C0, ZR, am=2)
    g.dec_h(t, CLc, Ec, Mc, lc_cv + "h", DT)
    g.L(lc_cv + "h")
    g.add(Ec, Ec, I(96))
    g.shl(Mc, Mc, 14)
    g.L(lc_cv)
    l = g.lab(P_ + "sc")
    g.njb(J_SC, l)
    g.xor(CLc, CLc, IH(0x8000))
    g.L(l)
    g.jmp(lc_ok)
    g.L(lc_0)
    g.mov(CLc, I(1))
    g.L(lc_ok)
    # ---- classes
    g.xor(SP, CLa, CLb)
    g.or_(t, CLa, CLb)
    g.and_(t2, t, I(1), fe=1, cond="NZ", tgt=P_ + "PZ")
    g.and_(t2, t, I(2), fe=1, cond="NZ", tgt=P_ + "PI")
    g.and_(t2, CLc, I(2), fe=1, cond="NZ", tgt=P_ + "CINF")
    g.and_(t2, CLc, I(1), fe=1, cond="NZ", tgt=P_ + "PONLY")
    # ---- both finite: d = Ec - Ea - Eb + kd (f 127, h -65); product dropped when d >= 26
    g.add(DD, Ea, Eb)
    g.sub(DD, Ec, DD)
    if f:
        g.add(DD, DD, I(127))
    else:
        g.sub(DD, DD, I(65))
    g.sub(t, DD, I(26), fe=1, cond="NN", tgt=P_ + "CONLY")
    g.call(P_ + "PROD")
    g.mov(W[0], I(0))
    g.mov(W[1], I(0))
    g.mov(W[2], I(0))
    # c dropped when d <= -(K + 2): f -43, h -30
    g.add(t, DD, I(42 if f else 29), fe=1, cond="N", tgt=P_ + "ADD")
    # e = d + 18 (f) / d + 5 (h)
    g.add(t, DD, I(18 if f else 5), fe=1, cond="N", tgt=P_ + "CR")
    g.and_(t2, t, I(31))
    g.setk(t2)
    if f:
        g.sub(t2, t, I(32), fe=1, cond="NN", tgt=P_ + "CQ1")
    g.fsl(W[0], Mc, ZR, "K")
    g.fsl(W[1], ZR, Mc, "K", cond="JMP", tgt=P_ + "ADD")
    if f:
        g.L(P_ + "CQ1")
        g.fsl(W[1], Mc, ZR, "K")
        g.fsl(W[2], ZR, Mc, "K", cond="JMP", tgt=P_ + "ADD")
    g.L(P_ + "CR")
    g.rsb(t, t, I(0))                        # s = -e (1 .. 24)
    g.setk(t)
    g.fsr(W[0], ZR, Mc, "K")
    g.fsr(t, Mc, ZR, "K", so=2, cond="NS", tgt=P_ + "ADD")
    g.or_(W[0], W[0], I(1))
    g.L(P_ + "ADD")
    g.xor(t, SP, CLc, fe=1, cond="N", tgt=P_ + "SUB")
    g.add(W[0], W[0], G0, fe=1)
    g.adc(W[1], W[1], G1, fe=1)
    if f:
        g.adc(W[2], W[2], I(0))
    g.mov(SG, SP, cond="JMP", tgt=P_ + "EG")
    g.L(P_ + "SUB")
    g.rsb(W[0], W[0], G0, fe=1)
    g.rsc(W[1], W[1], G1, fe=1)
    if f:
        g.rsc(W[2], W[2], I(0), fe=1)
    g.mov(SG, SP, cond="C", tgt=P_ + "EG")
    g.rsb(W[0], W[0], I(0), fe=1)
    g.rsc(W[1], W[1], I(0), fe=1)
    if f:
        g.rsc(W[2], W[2], I(0))
    g.mov(SG, CLc)
    g.L(P_ + "EG")
    # grid exponent Ea + Eb - 2 bias - K = Ec - d + kd - 2 bias - K: f -168, h -155
    g.sub(EG, Ec, DD)
    g.sub(EG, EG, I(168 if f else 155))
    g.call("ROUND3" if f else "ROUND2")
    g.jmp(P_ + "OUT")
    # ---- product only (c = 0): EG before the product (it clobbers Ea / Eb)
    g.L(P_ + "PONLY")
    g.add(EG, Ea, Eb)
    g.sub(EG, EG, I(295 if f else 90))        # 2 bias + K: f 254 + 41, h 62 + 28
    g.call(P_ + "PROD")
    g.mov(W[0], G0)
    g.mov(W[1], G1)
    g.mov(W[2], I(0))
    g.mov(SG, SP)
    g.call("ROUND3" if f else "ROUND2")
    g.jmp(P_ + "OUT")
    # ---- c only
    g.L(P_ + "CONLY")
    g.mov(W[0], Mc)
    g.mov(W[1], I(0))
    g.mov(W[2], I(0))
    g.mov(SG, CLc)
    g.sub(EG, Ec, I(150))                    # 127 + 23
    g.call("ROUND3" if f else "ROUND2")
    g.jmp(P_ + "OUT")
    g.L(P_ + "PZ")
    g.and_(t2, CLc, I(2), fe=1, cond="NZ", tgt=P_ + "CINF")
    g.and_(t2, CLc, I(1), fe=1, cond="Z", tgt=P_ + "CONLY")
    g.call("RZERO")
    g.jmp(P_ + "OUT")
    g.L(P_ + "PI")
    g.mov(SG, SP)
    g.and_(t2, CLc, I(2), fe=1, cond="Z", tgt=P_ + "INF")
    g.and_(SG, SP, CLc, cond="JMP", tgt=P_ + "INF")
    g.L(P_ + "CINF")
    g.mov(SG, CLc)
    g.L(P_ + "INF")
    g.call("R_INF")
    # ---- the lane's result: single -> ZM[X], two flag bits (f) or one (h); half -> ZW = {res, ZW[31:16]}
    # -> ZM[X >> 1], one flag bit
    g.L(P_ + "OUT")
    lh = g.lab(P_ + "oh")
    g.sub(t, FO, I(2), fe=1, cond="Z", tgt=lh)
    g.wz(0, RES, xd=1)
    g.xor(t, RES, IH(0x8000))
    g.shr(t, t, 31)
    g.fsr(FLG, t, FLG, 1)
    if f:
        g.fsr(FLG, t, FLG, 1)
    g.jmp(P_ + "NEXT")
    g.L(lh)
    g.fsr(ZW, RES, ZW, 16)
    g.wz(0, ZW, xd=1, half_x=True)
    g.xor(t, RES, I(0x8000))
    g.shr(t, t, 15)
    g.fsr(FLG, t, FLG, 1)
    g.L(P_ + "NEXT")
    g.setx(I(31), xd=1, cond="NXZ", tgt=P_ + "LANE")      # X - 1, again unless X was 0
    g.shr(FLG, FLG, 28)
    g.wf(FLG)
    g.done()
    # ---- products into G0, G1
    g.L(P_ + "PROD")
    if f:
        # P_int = Sa * Sb - (ma & 31)(mb & 31) + 2^8 [both != 0]; G = P_int >> 5
        g.mul(Ma, Mb, "ll")
        g.mul(Ma, Mb, "hh")
        g.mov(G0, "P")
        g.mov(G1, "P")
        g.mul(Ma, Mb, "lh")
        g.mul(Ma, Mb, "hl")
        g.mov(T, "P")
        g.add(T, T, "P", fe=1)
        g.adc(T2, ZR, I(0))
        g.shl(T3, T, 16)
        g.add(G0, G0, T3, fe=1)
        g.fsr(T3, T2, T, 16)
        g.adc(G1, G1, T3)
        l = g.lab("fp_nc")
        g.and_(T, Ma, I(0x1F), fe=1, cond="Z", tgt=l)
        g.and_(T2, Mb, I(0x1F), fe=1, cond="Z", tgt=l)
        g.mul(T, T2, "ll")
        g.nop()
        g.sub(G0, G0, "P", fe=1)
        g.sbc(G1, G1, I(0))
        g.add(G0, G0, I(256), fe=1)
        g.adc(G1, G1, I(0))
        g.L(l)
        g.fsr(G0, G1, G0, 5)
        g.shr(G1, G1, 5, cond="RET")
    else:
        g.mul(Ma, Mb, "ll")
        g.mov(G1, I(0))
        g.mov(G0, "P")
        g.shl(G0, G0, 10, cond="RET")


# ------------------------------------------------------------------------------------------ FP ALU
def gen_fpalu(g: Gen):
    """FP ALU instructions (SPEC.md WP13) on the MSB long word of x / y, one element at a time.

    An element is held MSB-aligned in two words (XH:XL; f: XL = 0; h: the half in XH[31:16]), so the
    operations are written once for d / f / h with the format in SE (31 - exponent bits), BIAS and MM
    (mantissa bits). Elements run from the last to the first (X); the result is left in XH:XL, its flag
    bit in PF[0]. R8..R19 (the MAU operands) are kept.
    """
    XH, XL, YH, YL, ZW, FLG, SE, BIAS, MM, T, T2 = 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30
    T3, T4, T5, PF = 2, 3, 6, 7              # free once ZA2 / ZA3 hold the LSB long word of x
    g.L("FPALU")
    g.wz(2, 2, zm=False)
    g.wz(3, 3, zm=False)
    g.mov(FLG, I(0))
    g.mov(ZW, I(0))
    g.jb(J_DM0, "FAF")                           # f, and g (dmode 11) as f
    g.jb(J_DM1, "FAH")
    g.mov(SE, I(20))
    g.mov(BIAS, I(1023))
    g.mov(MM, I(52))
    g.mov(XH, 0)
    g.mov(XL, 1)
    g.mov(YH, 4)
    g.mov(YL, 5, cond="JMP", tgt="FA_OP")
    g.L("FAF")
    g.mov(SE, I(23))
    g.mov(BIAS, I(127))
    g.mov(MM, I(23))
    g.setx(I(1))
    g.L("FAF_EL")
    g.or_(XH, X0, ZR, am=1)
    g.mov(XL, I(0))
    g.or_(YH, Y0, ZR, am=1)
    g.mov(YL, I(0), cond="JMP", tgt="FA_OP")
    g.L("FAH")
    g.mov(SE, I(25))
    g.mov(BIAS, I(31))
    g.mov(MM, I(9))
    g.setx(I(3))
    g.L("FAH_EL")
    g.or_(T, X0, ZR, am=2)
    g.shl(XH, T, 16)
    g.mov(XL, I(0))
    g.or_(T, Y0, ZR, am=2)
    g.shl(YH, T, 16)
    g.mov(YL, I(0))
    g.L("FA_OP")
    g.mov(T, "J")
    g.shr(T, T, 5)
    g.and_(T, T, I(31), cond="DISP", tgt="FA_TAB")
    g.L("FA_TAB")
    tab = {0b01010: "FA_PASSA", 0b10000: "FA_RSQ", 0b10011: "FA_PACK", 0b10100: "FA_RELU",
           0b10101: "FA_RELU", 0b10110: "FA_RELU", 0b10111: "FA_RELU", 0b11000: "FA_LRELU",
           0b11001: "FA_LRELU", 0b11010: "FA_LRELU", 0b11011: "FA_MM", 0b11100: "FA_MM",
           0b11110: "FA_FT",
           # the integer instructions (mn_alu_int, WP11): lanes l / i / s = the widths of d / f / h
           0b00000: "IA_ADD", 0b00001: "IA_SUB", 0b00010: "IA_INC", 0b00011: "IA_DEC",
           0b00100: "IA_NOT", 0b00101: "IA_AND", 0b00110: "IA_OR", 0b00111: "IA_XOR",
           0b01000: "IA_MM", 0b01001: "IA_MM", 0b01011: "IA_LSL", 0b01100: "IA_LSR",
           0b01101: "IA_BSL", 0b01110: "IA_BSR", 0b01111: "IA_LNOT", 0b11101: "IA_ZERO"}
    for k in range(32):
        g.jmp(tab.get(k, "FA_BAD"))
    gen_intalu(g, XH, XL, YH, YL, T, T2, T3, T4, T5, PF)
    # ---- insert the result element, its flag; next element
    g.L("FA_INS")
    g.jb(J_DM0, "FAF_INS")
    g.jb(J_DM1, "FAH_INS")
    g.wz(0, XH, zm=False)
    g.wz(1, XL, zm=False)
    g.mov(T, I(0))
    l = g.lab("fa_d")
    g.and_(PF, PF, I(1), fe=1, cond="Z", tgt=l)
    g.mov(T, I(15))
    g.L(l)
    g.wf(T, fm=False)
    g.done()
    g.L("FAF_INS")
    g.wz(0, XH, zm=False, xd=1)
    g.fsr(FLG, PF, FLG, 1)
    g.fsr(FLG, PF, FLG, 1)
    g.setx(I(31), xd=1, cond="NXZ", tgt="FAF_EL")
    g.jmp("FA_FIN")
    g.L("FAH_INS")
    g.shr(T, XH, 16)
    g.fsr(ZW, T, ZW, 16)
    g.wz(0, ZW, zm=False, xd=1, half_x=True)
    g.fsr(FLG, PF, FLG, 1)
    g.setx(I(31), xd=1, cond="NXZ", tgt="FAH_EL")
    g.L("FA_FIN")
    g.shr(FLG, FLG, 28)
    g.wf(FLG, fm=False)
    g.done()
    # ---- unknown aluop: 0
    g.L("FA_BAD")
    g.mov(PF, I(0))
    g.mov(XH, I(0))
    g.mov(XL, I(0), cond="JMP", tgt="FA_INS")
    # ---- passa: x, flag x == 0
    g.L("FA_PASSA")
    g.mov(PF, I(0))
    g.or_(T, XH, XL, fe=1, cond="NZ", tgt="FA_INS")
    g.mov(PF, I(1), cond="JMP", tgt="FA_INS")
    # ---- packbit: x << 1 with the MSB of y at the element's LSB; flag: that MSB is 0
    g.L("FA_PACK")
    g.fsl(XH, XH, XL, 1)
    g.shl(XL, XL, 1)
    g.shr(T, YH, 31)
    g.xor(PF, T, I(1))
    l1, l2 = g.lab("pk_h"), g.lab("pk_f")
    g.jb(J_DM0, l2)
    g.jb(J_DM1, l1)
    g.or_(XL, XL, T, cond="JMP", tgt="FA_INS")
    g.L(l2)
    g.or_(XH, XH, T, cond="JMP", tgt="FA_INS")
    g.L(l1)
    g.shl(T, T, 16)
    g.or_(XH, XH, T, cond="JMP", tgt="FA_INS")
    # ---- relu0..3: bit (W - 1 - k) of x set: -0, else y; flag: that bit is 0
    g.L("FA_RELU")
    g.mov(T, "J")
    g.shr(T, T, 5)
    g.and_(T, T, I(3))
    g.setk(T)
    g.mov(PF, I(1))
    l = g.lab("rl_m0")
    g.fsl(T, XH, ZR, "K", fe=1, cond="N", tgt=l)
    g.mov(XH, YH)
    g.mov(XL, YL, cond="JMP", tgt="FA_INS")
    g.L(l)
    g.mov(PF, I(0))
    g.mov(XH, IH(0x8000))
    g.mov(XL, I(0), cond="JMP", tgt="FA_INS")
    # ---- lrelud / lreluo / ilrelud: x >= 0: y; else y with exponent -1 / -3 / +1 (infinity kept,
    # an underflow to exponent <= 1 / <= 3 gives -0); flag: x >= 0
    g.L("FA_LRELU")
    ly, lm0 = g.lab("lr_y"), g.lab("lr_m0")
    g.shr(PF, XH, 31)
    g.xor(PF, PF, I(1), fe=1, cond="NZ", tgt=ly)
    g.add(T, SE, I(1))
    g.setk(T)
    g.fsl(T, YH, ZR, 1)
    g.fsr(T, ZR, T, "K")                         # exponent of y
    g.add(T2, BIAS, BIAS)
    g.sub(T2, T, T2, fe=1)                       # e - (2 bias + 1) + 1 == 0 <=> e = emax
    g.sub(T2, T2, I(1), fe=1, cond="Z", tgt=ly)
    g.setk(SE)
    g.mov(T2, I(1))
    g.fsl(T2, T2, ZR, "K")                       # the exponent's unit 1 << SE
    g.mov(T3, "J")
    g.shr(T3, T3, 5)
    g.and_(T3, T3, I(3), cond="DISP", tgt=g.lab("lr_t"))
    lt = f"lr_t.{g.k}"
    g.L(lt)
    ld, lo, li = g.lab("lr_d"), g.lab("lr_o"), g.lab("lr_i")
    g.jmp(ld)
    g.jmp(lo)
    g.jmp(li)
    g.jmp(ly)
    g.L(ld)
    g.sub(T4, T, I(2), fe=1, cond="N", tgt=lm0)
    g.sub(YH, YH, T2, cond="JMP", tgt=ly)
    g.L(lo)
    g.sub(T4, T, I(4), fe=1, cond="N", tgt=lm0)
    g.sub(YH, YH, T2)
    g.sub(YH, YH, T2)
    g.sub(YH, YH, T2, cond="JMP", tgt=ly)
    g.L(li)
    g.add(YH, YH, T2, cond="JMP", tgt=ly)
    g.L(lm0)
    g.mov(XH, IH(0x8000))
    g.mov(XL, I(0), cond="JMP", tgt="FA_INS")
    g.L(ly)
    g.mov(XH, YH)
    g.mov(XL, YL, cond="JMP", tgt="FA_INS")
    # ---- max / min: sign-magnitude keys (0 for exponent 0); ties pick x; flag: x picked
    g.L("FA_MM")
    m1, m2, m2z, m3, mdiff, mle, mpick = (g.lab(s) for s in ("mm1", "mm2", "mm2z", "mm3", "mmd", "mml", "mmp"))
    g.add(T, SE, I(1))
    g.setk(T)
    g.mov(T3, I(0))
    g.mov(T4, I(0))
    g.mov(T5, I(0))
    g.fsl(T, XH, ZR, 1)
    g.fsr(T, ZR, T, "K", fe=1, cond="Z", tgt=m1)
    g.andn(T3, XH, IH(0x8000))                   # |x|
    g.mov(T4, XL)
    g.shr(T5, XH, 31)                            # x < 0
    g.L(m1)
    g.fsl(PF, YH, ZR, 1)
    g.fsr(PF, ZR, PF, "K", fe=1, cond="Z", tgt=m2z)
    g.andn(T, YH, IH(0x8000))                    # |y|
    g.mov(T2, YL)
    g.shr(PF, YH, 31, cond="JMP", tgt=m2)        # y < 0
    g.L(m2z)
    g.mov(T, I(0))
    g.mov(T2, I(0))
    g.mov(PF, I(0))
    g.L(m2)
    g.sub(T4, T4, T2, fe=1)
    g.sbc(T3, T3, T, fe=1)                       # C: |x| >= |y|
    g.adc(T2, ZR, I(0))                          # ge
    g.or_(T3, T3, T4, fe=1)                      # Z: |x| == |y|
    g.mov(T, I(1), cond="Z", tgt=m3)             # le = 1 when equal
    g.xor(T, T2, I(1))                           # else le = ~ge
    g.L(m3)
    g.mov(T3, "J")
    g.shr(T3, T3, 5)
    g.and_(T3, T3, I(1))                         # max
    g.xor(T3, T3, T5)                            # q = max ^ (x < 0)
    g.xor(T4, T5, PF, fe=1, cond="NZ", tgt=mpick)   # signs differ: pick = q
    g.mov(T4, T3, fe=1, cond="Z", tgt=mle)
    g.mov(T3, T2, cond="JMP", tgt=mpick)         # q: ge
    g.L(mle)
    g.mov(T3, T)                                 # ~q: le
    g.L(mpick)
    g.mov(PF, T3, fe=1, cond="NZ", tgt="FA_INS")
    g.mov(XH, YH)
    g.mov(XL, YL, cond="JMP", tgt="FA_INS")
    # ---- floor (iselb 110) / ftoi (111)
    g.L("FA_FT")
    g.mov(PF, I(0))
    g.jb(11, "FA_FTOI")
    fsmall, fzero, flo, fm, ftr = (g.lab(s) for s in ("fl_s", "fl_z", "fl_lo", "fl_m", "fl_t"))
    g.add(T, SE, I(1))
    g.setk(T)
    g.fsl(T, XH, ZR, 1)
    g.fsr(T, ZR, T, "K", fe=1, cond="Z", tgt="FA_INS")   # zero: kept
    g.add(T2, BIAS, BIAS)
    g.sub(T2, T, T2, fe=1)
    g.sub(T2, T2, I(1), fe=1, cond="Z", tgt="FA_INS")    # infinity: kept
    g.sub(T, T, BIAS, fe=1, cond="N", tgt=fsmall)        # E < 0
    g.sub(T2, T, MM, fe=1, cond="NN", tgt="FA_INS")      # E >= M: an integer
    g.sub(T2, T, SE)
    g.add(T2, T2, I(32))                                 # kept bits 1 + EB + E
    g.mov(T4, IH(0xFFFF))
    g.or_(T4, T4, I(0xFFFF))                             # all ones
    g.sub(T5, T2, I(32), fe=1, cond="NN", tgt=flo)
    g.setk(T2)
    g.fsr(T3, ZR, T4, "K", cond="JMP", tgt=fm)           # fraction mask: high word ones >> kept, low all
    g.L(flo)
    g.setk(T5)
    g.mov(T3, I(0))
    g.fsr(T4, ZR, T4, "K")                               # low word ones >> (kept - 32)
    g.L(fm)
    g.and_(T, XH, T3)
    g.and_(T2, XL, T4)
    g.or_(T, T, T2, fe=1, cond="Z", tgt="FA_INS")        # no fraction: kept
    g.shr(T, XH, 31, fe=1, cond="Z", tgt=ftr)            # positive: truncate
    g.or_(XL, XL, T4)
    g.or_(XH, XH, T3)
    g.add(XL, XL, I(1), fe=1)
    g.adc(XH, XH, I(0), cond="JMP", tgt="FA_INS")        # negative: (x | m) + 1
    g.L(ftr)
    g.andn(XH, XH, T3)
    g.andn(XL, XL, T4, cond="JMP", tgt="FA_INS")
    g.L(fsmall)                                          # 0 < |x| < 1: +0, or -1.0
    g.shr(T, XH, 31, fe=1, cond="Z", tgt=fzero)
    g.setk(SE)
    g.mov(XL, I(0))
    g.fsl(T2, BIAS, ZR, "K")
    g.or_(XH, T2, IH(0x8000), cond="JMP", tgt="FA_INS")
    g.L(fzero)
    g.mov(XH, I(0))
    g.mov(XL, I(0), cond="JMP", tgt="FA_INS")
    # ftoi: the integer part of |x| in W bits, signed (saturating) or unsigned (the sign is ignored)
    g.L("FA_FTOI")
    fz, fsat, fones, fmag, fs32, fneg, fal, fh_, ff_, fmin, fu = (
        g.lab(s) for s in ("ft_z", "ft_sat", "ft_ones", "ft_mag", "ft_s32", "ft_neg", "ft_al", "ft_h",
                           "ft_f", "ft_min", "ft_u"))
    g.add(T, SE, I(1))
    g.setk(T)
    g.fsl(T, XH, ZR, 1)
    g.fsr(T, ZR, T, "K")
    g.sub(T, T, BIAS, fe=1, cond="N", tgt=fz)            # E < 0: 0
    g.add(T2, MM, I(32))
    g.sub(T2, T2, SE)                                    # W
    g.jb(J_UNS, fu)
    g.sub(T3, T2, I(1))
    g.sub(T3, T, T3, fe=1, cond="NN", tgt=fsat)          # E >= W - 1: saturate
    g.jmp(fmag)
    g.L(fu)
    g.sub(T3, T, T2, fe=1, cond="NN", tgt=fones)         # E >= W: all ones
    g.L(fmag)
    g.rsb(T3, SE, I(31))
    g.setk(T3)                                           # EB: x << EB puts the mantissa below bit 63
    g.rsb(T2, T, I(63))                                  # s = 63 - E
    g.fsl(T4, XH, XL, "K")
    g.fsl(T5, XL, ZR, "K")
    g.or_(T4, T4, IH(0x8000))                            # significand at the top of T4:T5
    g.sub(T3, T2, I(32), fe=1, cond="NN", tgt=fs32)
    g.setk(T2)
    g.fsr(T5, T4, T5, "K")
    g.fsr(T4, ZR, T4, "K", cond="JMP", tgt=fneg)
    g.L(fs32)
    g.setk(T3)
    g.fsr(T5, ZR, T4, "K")
    g.mov(T4, I(0))
    g.L(fneg)
    g.jb(J_UNS, fal)
    g.shr(T, XH, 31, fe=1, cond="Z", tgt=fal)
    g.rsb(T5, T5, I(0), fe=1)
    g.rsc(T4, T4, I(0))
    g.L(fal)                                             # the W-bit integer T4:T5 to the top
    g.jb(J_DM0, ff_)
    g.jb(J_DM1, fh_)
    g.mov(XH, T4)
    g.mov(XL, T5, cond="JMP", tgt="FA_INS")
    g.L(ff_)
    g.mov(XH, T5)
    g.mov(XL, I(0), cond="JMP", tgt="FA_INS")
    g.L(fh_)
    g.shl(XH, T5, 16)
    g.mov(XL, I(0), cond="JMP", tgt="FA_INS")
    g.L(fz)
    g.mov(XH, I(0))
    g.mov(XL, I(0), cond="JMP", tgt="FA_INS")
    g.L(fsat)
    g.shr(T, XH, 31, fe=1, cond="NZ", tgt=fmin)
    g.mov(T4, IH(0x7FFF))
    g.or_(T4, T4, I(0xFFFF))
    g.mov(T5, IH(0xFFFF))
    g.or_(T5, T5, I(0xFFFF))
    g.jb(J_DM0, g.lab("fts_f"))
    lsf = f"fts_f.{g.k}"
    g.jb(J_DM1, g.lab("fts_h"))
    lsh = f"fts_h.{g.k}"
    g.mov(XH, T4)
    g.mov(XL, T5, cond="JMP", tgt="FA_INS")
    g.L(lsf)
    g.mov(XH, T4)
    g.mov(XL, I(0), cond="JMP", tgt="FA_INS")
    g.L(lsh)
    g.mov(XH, IH(0x7FFF))
    g.mov(XL, I(0), cond="JMP", tgt="FA_INS")
    g.L(fmin)
    g.mov(XH, IH(0x8000))
    g.mov(XL, I(0), cond="JMP", tgt="FA_INS")
    g.L(fones)
    g.mov(T5, IH(0xFFFF))
    g.or_(T5, T5, I(0xFFFF))
    g.jb(J_DM0, g.lab("fto_f"))
    lof = f"fto_f.{g.k}"
    g.jb(J_DM1, g.lab("fto_h"))
    loh = f"fto_h.{g.k}"
    g.mov(XH, T5)
    g.mov(XL, T5, cond="JMP", tgt="FA_INS")
    g.L(lof)
    g.mov(XH, T5)
    g.mov(XL, I(0), cond="JMP", tgt="FA_INS")
    g.L(loh)
    g.mov(XH, IH(0xFFFF))
    g.mov(XL, I(0), cond="JMP", tgt="FA_INS")
    # ---- rsqrt: exponent RS_C - ceil(e / 2) (mod 2^EB), mantissa table[e & 1][top 4 bits] << (M - 5)
    g.L("FA_RSQ")
    g.shr(PF, XH, 31)
    g.xor(PF, PF, I(1))
    g.add(T, SE, I(1))
    g.setk(T)
    g.fsl(T, XH, ZR, 1)
    g.fsr(T, ZR, T, "K")                         # e
    g.sub(T2, SE, I(4))
    g.setk(T2)
    g.and_(T3, T, I(1))
    g.fsr(T2, ZR, XH, "K")
    g.and_(T2, T2, I(15))
    g.shl(T3, T3, 4)
    g.or_(T2, T2, T3)
    g.op("RSQ", T2, T2)                          # 5-bit mantissa
    g.add(T3, BIAS, I(1))
    g.shr(T3, T3, 1)
    g.add(T3, T3, BIAS)
    g.sub(T3, T3, I(1))                          # RS_C = bias + (bias + 1) / 2 - 1
    g.add(T4, T, I(1))
    g.shr(T4, T4, 1)
    g.sub(T3, T3, T4)
    g.add(T4, BIAS, BIAS)
    g.add(T4, T4, I(1))
    g.and_(T3, T3, T4)                           # mod 2^EB
    g.setk(SE)
    g.sub(T4, SE, I(5))
    g.fsl(XH, T3, ZR, "K")
    g.setk(T4)
    g.mov(XL, I(0))
    g.fsl(T2, T2, ZR, "K")
    g.or_(XH, XH, T2, cond="JMP", tgt="FA_INS")


# ------------------------------------------------------------------------------------------ integer ALU
J_LANE16, J_LANE32 = J_DM1, J_DM0           # lanes s (dmode 10), i (01); l (00)


def gen_intalu(g: Gen, XH, XL, YH, YL, T, T2, T3, T4, T5, PF):
    """The integer instructions of mn_alu_int (WP11) on the element loop of the ALU job (gen_fpalu).

    A lane is MSB-aligned in XH:XL like an FP element, so the 64-bit operations give the lane's carry
    (out of bit 63), sign (bit 63), and leave the bits below the lane 0. LANEMASK / UNIT (the lane's LSB)
    come from I_LMASK / I_UNIT in T4:T5. passa, packbit: the FP ALU handlers (the same machine code).
    Flags (mn_alu_int): add / sub / inc / dec: result >= 0, or with u no carry (add) / no borrow (sub);
    max / min: x picked; not / and / or / xor / shifts / lnot / passa: result == 0.
    """
    def unit():
        g.call("I_UNIT")

    # ---- add sub inc dec
    g.L("IA_ADD")
    g.add(XL, XL, YL, fe=1)
    g.adc(XH, XH, YH, fe=1, cond="JMP", tgt="IA_AF")
    g.L("IA_SUB")
    g.sub(XL, XL, YL, fe=1)
    g.sbc(XH, XH, YH, fe=1, cond="JMP", tgt="IA_SF")
    g.L("IA_INC")
    unit()
    g.add(XL, XL, T5, fe=1)
    g.adc(XH, XH, T4, fe=1, cond="JMP", tgt="IA_AF")
    g.L("IA_DEC")
    unit()
    g.sub(XL, XL, T5, fe=1)
    g.sbc(XH, XH, T4, fe=1, cond="JMP", tgt="IA_SF")
    g.L("IA_AF")                                  # add / inc: u: no carry; else result >= 0
    g.jb(J_UNS, "IA_AFU")
    g.L("IA_SGN")
    g.shr(PF, XH, 31)
    g.xor(PF, PF, I(1), cond="JMP", tgt="FA_INS")
    g.L("IA_AFU")
    g.adc(PF, ZR, I(0))
    g.xor(PF, PF, I(1), cond="JMP", tgt="FA_INS")
    g.L("IA_SF")                                  # sub / dec: u: no borrow (C); else result >= 0
    g.jb(J_UNS, "IA_SFU")
    g.jmp("IA_SGN")
    g.L("IA_SFU")
    g.adc(PF, ZR, I(0), cond="JMP", tgt="FA_INS")
    # ---- not and or xor (flag: result == 0, the passa handler's)
    g.L("IA_NOT")
    g.call("I_LMASK")
    g.xor(XH, XH, T4)
    g.xor(XL, XL, T5, cond="JMP", tgt="FA_PASSA")
    g.L("IA_AND")
    g.and_(XH, XH, YH)
    g.and_(XL, XL, YL, cond="JMP", tgt="FA_PASSA")
    g.L("IA_OR")
    g.or_(XH, XH, YH)
    g.or_(XL, XL, YL, cond="JMP", tgt="FA_PASSA")
    g.L("IA_XOR")
    g.xor(XH, XH, YH)
    g.xor(XL, XL, YL, cond="JMP", tgt="FA_PASSA")
    # ---- max / min (signed, or unsigned with u): pick x when max ? x >= y : x <= y
    g.L("IA_MM")
    lu, lmin, lsel, leq = g.lab("im_u"), g.lab("im_min"), g.lab("im_sel"), g.lab("im_eq")
    g.sub(T5, XL, YL, fe=1)
    g.sbc(T4, XH, YH, fe=1)                       # C: x >= y unsigned
    g.adc(T2, ZR, I(0))
    g.mov(T, I(1))
    g.or_(T3, T4, T5, fe=1, cond="Z", tgt=leq)   # T: x == y
    g.mov(T, I(0))
    g.L(leq)
    g.jb(J_UNS, lu)
    g.xor(T3, XH, YH, fe=1, cond="NN", tgt=lu)    # same signs: the unsigned order
    g.shr(T2, XH, 31)
    g.xor(T2, T2, I(1))                           # different signs: x >= y <=> x >= 0
    g.L(lu)
    g.jb(5, lmin)                                 # aluop[0]: 1 min
    g.mov(PF, T2, cond="JMP", tgt=lsel)
    g.L(lmin)
    g.xor(T2, T2, I(1))
    g.or_(PF, T2, T)                              # x <= y
    g.L(lsel)
    g.mov(PF, PF, fe=1, cond="NZ", tgt="FA_INS")
    g.mov(XH, YH)
    g.mov(XL, YL, cond="JMP", tgt="FA_INS")
    # ---- shifts: s0 = the lane of y mod 2w; sw = s0 mod w; lsl / lsr: s0 >= w shifts everything out
    # (lsr without u: the sign); bsl / bsr rotate by sw
    def amount():
        g.call("I_AMT")                           # T3 = sw, T = 1 when s0 >= w, T2 = w

    g.L("IA_LSL")
    amount()
    g.mov(T, T, fe=1, cond="NZ", tgt="IA_ZERO2")
    g.call("I_SL64")
    g.jmp("FA_PASSA")
    g.L("IA_LSR")
    amount()
    g.mov(T, T, fe=1, cond="NZ", tgt="IA_LSRB")
    g.call("I_SR64A")
    g.call("I_LMASK")
    g.and_(XH, XH, T4)
    g.and_(XL, XL, T5, cond="JMP", tgt="FA_PASSA")
    g.L("IA_LSRB")                                # everything out: 0, or the sign everywhere
    g.jb(J_UNS, "IA_ZERO2")
    g.shr(T, XH, 31, fe=1, cond="Z", tgt="IA_ZERO2")
    g.call("I_LMASK")
    g.mov(XH, T4)
    g.mov(XL, T5, cond="JMP", tgt="FA_PASSA")
    g.L("IA_ZERO2")
    g.mov(XH, I(0))
    g.mov(XL, I(0), cond="JMP", tgt="FA_PASSA")
    g.L("IA_BSL")                                 # (x << sw) | (x >> (w - sw))
    amount()
    g.jmp("IA_ROT")
    g.L("IA_BSR")                                 # (x >> sw) | (x << (w - sw)) = rotate left by w - sw
    amount()
    g.sub(T3, T2, T3, fe=1)                       # w - sw (w when sw = 0)
    g.sub(T, T2, I(1))
    g.and_(T3, T3, T)                             # mod w
    g.L("IA_ROT")
    g.mov(T3, T3, fe=1, cond="Z", tgt="FA_PASSA")   # rotation by 0
    g.mov(YH, XH)
    g.mov(YL, XL)
    g.sub(T2, T2, T3)                             # w - r
    g.call("I_SL64")                              # x << r
    g.mov(T4, XH)
    g.mov(T5, XL)
    g.mov(XH, YH)
    g.mov(XL, YL)
    g.mov(T3, T2)
    g.mov(YH, T4)
    g.mov(YL, T5)
    g.call("I_SR64")                              # x >> (w - r)
    g.or_(XH, XH, YH)
    g.or_(XL, XL, YL)
    g.call("I_LMASK")
    g.and_(XH, XH, T4)
    g.and_(XL, XL, T5, cond="JMP", tgt="FA_PASSA")
    # ---- lnot: the lane's LSB set when x == 0; flag: result == 0
    g.L("IA_LNOT")
    lnz = g.lab("ln_nz")
    g.or_(T, XH, XL, fe=1, cond="NZ", tgt=lnz)
    unit()
    g.mov(XH, T4)
    g.mov(XL, T5)
    g.mov(PF, I(0), cond="JMP", tgt="FA_INS")
    g.L(lnz)
    g.mov(XH, I(0))
    g.mov(XL, I(0))
    g.mov(PF, I(1), cond="JMP", tgt="FA_INS")
    # ---- zero: the whole bus 0, flags 0
    g.L("IA_ZERO")
    for w in range(4):
        g.wz(w, ZR, zm=False)
    g.wf(ZR, fm=False)
    g.done()
    # ---- helpers
    g.L("I_UNIT")                                 # T4:T5 = the lane's LSB
    l32, l16 = g.lab("iu32"), g.lab("iu16")
    g.mov(T4, I(0))
    g.jb(J_LANE32, l32)
    g.jb(J_LANE16, l16)
    g.mov(T5, I(1), cond="RET")
    g.L(l32)
    g.mov(T4, I(1))
    g.mov(T5, I(0), cond="RET")
    g.L(l16)
    g.mov(T4, IH(1))
    g.mov(T5, I(0), cond="RET")
    g.L("I_LMASK")                                # T4:T5 = the lane's bits
    l32, l16 = g.lab("lm32"), g.lab("lm16")
    g.mov(T4, IH(0xFFFF))
    g.mov(T5, I(0))
    g.jb(J_LANE16, l16)
    g.or_(T4, T4, I(0xFFFF))
    g.jb(J_LANE32, l16)
    g.mov(T5, T4)
    g.L(l16)
    g.ret()
    g.L("I_AMT")                                  # T3 = sw, T = (s0 >= w), T2 = w
    l32, l16, lgo = g.lab("am32"), g.lab("am16"), g.lab("amgo")
    g.jb(J_LANE32, l32)
    g.jb(J_LANE16, l16)
    g.and_(T3, YL, I(127))
    g.mov(T2, I(64), cond="JMP", tgt=lgo)
    g.L(l32)
    g.and_(T3, YH, I(63))
    g.mov(T2, I(32), cond="JMP", tgt=lgo)
    g.L(l16)
    g.shr(T3, YH, 16)
    g.and_(T3, T3, I(31))
    g.mov(T2, I(16))
    g.L(lgo)
    g.mov(T, I(1))
    g.sub(T4, T3, T2, fe=1, cond="NN", tgt=g.lab("am_big"))
    lbig = f"am_big.{g.k}"
    g.mov(T, I(0))
    g.L(lbig)
    g.sub(T4, T2, I(1))
    g.and_(T3, T3, T4, cond="RET")
    g.L("I_SL64")                                 # XH:XL <<= T3 (0 .. 63)
    lhi = g.lab("sl_hi")
    g.sub(T4, T3, I(32), fe=1, cond="NN", tgt=lhi)
    g.setk(T3)
    g.fsl(XH, XH, XL, "K")
    g.fsl(XL, XL, ZR, "K", cond="RET")
    g.L(lhi)
    g.setk(T4)
    g.fsl(XH, XL, ZR, "K")
    g.mov(XL, I(0), cond="RET")
    g.L("I_SR64A")                                # XH:XL >>= T3 (0 .. 63): arithmetic, logical with u
    g.mov(T5, I(0))
    g.jb(J_UNS, "I_SR64F")
    g.shr(T5, XH, 31)
    g.rsb(T5, T5, I(0), cond="JMP", tgt="I_SR64F")   # the sign everywhere
    g.L("I_SR64")                                 # logical
    g.mov(T5, I(0))
    g.L("I_SR64F")                                # fill T5
    lhi = g.lab("sr_hi")
    g.sub(T4, T3, I(32), fe=1, cond="NN", tgt=lhi)
    g.setk(T3)
    g.fsr(XL, XH, XL, "K")
    g.fsr(XH, T5, XH, "K", cond="RET")
    g.L(lhi)
    g.setk(T4)
    g.fsr(XL, T5, XH, "K")
    g.mov(XH, T5, cond="RET")


def gen_imm(g: Gen):
    """imm (11111): the 32-bit payload J on every word, or (u) {imm, 0, imm, 0}; flags 0."""
    T = 29
    g.L("IMMS")
    g.mov(T, "J")
    for w in range(4):
        g.wz(w, T, zm=False)
    g.wf(ZR, fm=False)
    g.done()
    g.L("IMMU")
    g.mov(T, "J")
    g.wz(0, T, zm=False)
    g.wz(1, ZR, zm=False)
    g.wz(2, T, zm=False)
    g.wz(3, ZR, zm=False)
    g.wf(ZR, fm=False)
    g.done()


# ------------------------------------------------------------------------------------------ RRN
# An L1BM reduction item on the unit (kind 5, mn_l1bm RRN = 3): one output long word, all its lanes. Job word:
# J[2:0] op (0 fadd, 1 max, 2 min, 3 iadd, 4 band, 5 and, 6 bor, 7 or), J[4:3] fmt (the lane format of the
# reduction: 0 d / l, 1 f / i, 2 h / s), J[5] out_half (fadd: the result rounded to half), J[6] two_stage,
# J[10:7] nin_m1, J[14:11] zgrp, J[15] ext (the input halves extended to single), J[16] rnd (the singles
# rounded to half), J[17] k (the output long word of the item), J[18] an L2BM item (mn_l2bm RRN = 3: two
# inputs, input 0 of kind J[20:19], input 1 of kind J[22:21]: 0 the long word EV, 1 zero, 2 the identity of
# op in every lane). Input long word {h, i} (i the input of a
# stage: 4 g + i in a first stage of two, else i; h 0 the MSB long word, 1 the LSB one of the input) is read
# by SETI {h, i} as EH / EL three clocks later (the L1BM's source buffer is a BSRAM). The result long word
# goes to ZA words 2 / 3 (za[63:0]). The unit is the L1BM's alone while it commits (the PEs are done), so
# every register is free.
J_RF, J_RH, J_ROH, J_RTWO, J_RXT, J_RRN, J_RKK, J_RL2 = 3, 4, 5, 6, 15, 16, 17, 18


def gen_rrn(g: Gen):
    """mn_l1bm's reduction of one output long word (its lane layout) and mn_l1bm_rrn's arithmetic per lane.

    Lane layout (mn_l1bm): plain: 64 / width lanes, lane j of output long word k <- input long word k, lane
    j; ext: 2 single lanes, lane j <- input MSB long word, half 2k + j, extended; rnd: 4 half lanes <- input
    long word j / 2, single j % 2, rounded to half (fadd in the reduction, max / min with the ALU `r`
    rounding); ext and rnd: 4 half lanes <- input MSB long word, half j, extended, rounded to half.
    Per lane (viz/core rrn.rs): fadd: pass 1 finds the largest exponent field EMX and the infinities, pass 2
    aligns each input's significand with 3 zero bits (hidden bit set; a zero exponent field or a shift over
    dmax adds nothing) to EMX with round-to-nearest-even and adds it signed; the sum is normalised (MSB at
    bit 60), rounded once into the output format and packed. The other operations run on MSB-aligned lanes
    (the 64-bit operations then give the lane's wrap and sign) and return the lane in the low bits.
    """
    ST = 0                                               # R0..R7: first-stage results, group g at R[2g]
    VH, VL, AH, AL, EMX, FL, SH, SL = 8, 9, 10, 11, 12, 13, 14, 15
    IX, GG, NL, OFM = 16, 17, 18, 19                     # GG: group 0..3 of a first stage, 4 the second
    LANE, LSEL = 20, 21                                  # LSEL: bit 4 h, bit 1 the word, bit 0 the half
    SGN, EX = 22, 23                                     # EX: also nsh
    T, T2, T3, T4, T5 = 24, 25, 26, 27, 28
    OUTH, OUTL = 29, 30
    g.L("RRN")
    g.mov(OUTH, I(0))
    g.mov(OUTL, I(0))
    g.mov(LANE, I(0))
    # ---- a lane: its input (in_lo, in_ln) -> LSEL
    g.L("RR_LANE")
    lxt, lrn, lgo = g.lab("ln_xt"), g.lab("ln_rn"), g.lab("ln_go")
    g.jb(J_RXT, lxt)
    g.jb(J_RRN, lrn)
    g.mov(T, "J")                                        # plain: in_lo = k, in_ln = j
    g.shr(T, T, J_RKK)
    g.and_(T, T, I(1))
    g.or_(T2, LANE, ZR, cond="JMP", tgt=lgo)
    g.L(lrn)                                             # rnd: in_lo = j[1], in_ln = j[0]
    g.shr(T, LANE, 1)
    g.and_(T2, LANE, I(1), cond="JMP", tgt=lgo)
    g.L(lxt)                                             # ext: in_lo = 0, in_ln = rnd ? j : {k, j[0]}
    g.mov(T, I(0))
    g.or_(T2, LANE, ZR)
    g.jb(J_RRN, lgo)
    g.mov(T3, "J")
    g.shr(T3, T3, J_RKK - 1)
    g.and_(T3, T3, I(2))
    g.and_(T2, LANE, I(1))
    g.or_(T2, T2, T3)
    g.L(lgo)
    lh, lsd = g.lab("ls_h"), g.lab("ls_d")
    g.shl(LSEL, T, 4)
    g.jb(J_RXT, lh)                                      # input lanes of 16 bits: word in_ln[1], half in_ln[0]
    g.jb(J_RH, lh)
    g.njb(J_RF, lsd)                                     # 64: nothing to select
    g.shl(T3, T2, 1)                                     # 32: word in_ln[0]
    g.or_(LSEL, LSEL, T3, cond="JMP", tgt=lsd)
    g.L(lh)
    g.or_(LSEL, LSEL, T2)
    g.L(lsd)
    g.mov(GG, I(0))
    # ---- a stage
    g.L("RR_GS")
    g.mov(IX, I(0))
    g.mov(EMX, I(0))
    g.mov(FL, I(0))
    g.mov(AH, I(0))
    g.mov(AL, I(0))
    # output format: h with out_half in the second or only stage, else fmt
    lof, lof2 = g.lab("rr_of"), g.lab("rr_of2")
    g.mov(T, "J")
    g.shr(OFM, T, 3)
    g.and_(OFM, OFM, I(3))
    g.njb(J_ROH, lof)
    g.njb(J_RTWO, lof2)
    g.sub(T2, GG, I(4), fe=1, cond="NZ", tgt=lof)        # a first stage of two: fmt
    g.L(lof2)
    g.mov(OFM, I(2))
    g.L(lof)
    # inputs - 1
    lone = g.lab("rr_one")
    g.shr(NL, T, 7)
    g.and_(NL, NL, I(15))
    g.njb(J_RTWO, lone)
    g.mov(NL, I(3))
    g.sub(T2, GG, I(4), fe=1, cond="Z", tgt=lone)        # the second stage
    g.shr(T2, T, 11)                                     # first stage, group g: zgrp[g] gives 0
    g.setk(GG)
    g.fsr(T2, ZR, T2, "K")
    g.and_(T2, T2, I(1), fe=1, cond="NZ", tgt="RR_Z")
    g.L(lone)
    g.and_(T2, T, I(7), fe=1, cond="NZ", tgt="RR_OTH")
    # ---- fadd, pass 1: EMX, infinities (FL bit 0 any, bit 1 a positive one)
    g.L("RR_P1")
    g.call("RR_GETV")
    g.call("RR_UNPK")
    l1, l2 = g.lab("p1a"), g.lab("p1b")
    g.sub(T, EMX, EX, fe=1, cond="C", tgt=l1)
    g.mov(EMX, EX)
    g.L(l1)
    g.sub(T, EX, T3, fe=1, cond="NZ", tgt=l2)
    g.or_(FL, FL, I(1))
    g.or_(T, SGN, ZR, fe=1, cond="NZ", tgt=l2)
    g.or_(FL, FL, I(2))
    g.L(l2)
    g.sub(T, IX, NL, fe=1)
    g.add(IX, IX, I(1), cond="NZ", tgt="RR_P1")
    g.mov(IX, I(0))
    # ---- pass 2: align and add
    g.L("RR_P2")
    g.call("RR_GETV")
    g.call("RR_UNPK")
    lsk, lneg = g.lab("p2sk"), g.lab("p2neg")
    g.or_(T, EX, ZR, fe=1, cond="Z", tgt=lsk)
    g.sub(T, EMX, EX)
    g.sub(T2, T4, T, fe=1, cond="N", tgt=lsk)            # dsh > dmax
    g.call("RR_SHR")
    g.or_(T, SGN, ZR, fe=1, cond="NZ", tgt=lneg)
    g.add(AL, AL, SL, fe=1)
    g.adc(AH, AH, SH, cond="JMP", tgt=lsk)
    g.L(lneg)
    g.sub(AL, AL, SL, fe=1)
    g.sbc(AH, AH, SH)
    g.L(lsk)
    g.sub(T, IX, NL, fe=1)
    g.add(IX, IX, I(1), cond="NZ", tgt="RR_P2")
    # ---- the sum: infinity, zero, or normalised and rounded
    lninf, lpos, lhz, lsh, lbig, lrd = (g.lab(x) for x in ("f_ninf", "f_pos", "f_hz", "f_sh", "f_big", "f_rd"))
    g.and_(T, FL, I(1), fe=1, cond="Z", tgt=lninf)
    g.mov(SGN, I(0))
    g.and_(T, FL, I(2), fe=1, cond="NZ", tgt="RR_INF")   # negative only if every infinity is
    g.mov(SGN, I(1), cond="JMP", tgt="RR_INF")
    g.L(lninf)
    g.or_(T, AH, AL, fe=1, cond="Z", tgt="RR_Z")
    g.shr(SGN, AH, 31, fe=1, cond="Z", tgt=lpos)
    g.rsb(AL, AL, I(0), fe=1)
    g.rsc(AH, AH, I(0))
    g.L(lpos)
    g.or_(T, AH, ZR, fe=1, cond="Z", tgt=lhz)            # EX = nsh: MSB to bit 60
    g.lzc(EX, AH)
    g.sub(EX, EX, I(3), cond="JMP", tgt=lsh)
    g.L(lhz)
    g.lzc(T, AL)
    g.add(EX, T, I(29))
    g.L(lsh)
    g.sub(T, EX, I(33), fe=1, cond="NN", tgt=lbig)
    g.setk(EX)
    g.fsl(AH, AH, AL, "K")
    g.fsl(AL, AL, ZR, "K", cond="JMP", tgt=lrd)
    g.L(lbig)
    g.add(T, T, I(1))
    g.setk(T)
    g.fsl(AH, AL, ZR, "K")
    g.mov(AL, I(0))
    g.L(lrd)
    g.mov(SH, AH)
    g.mov(SL, AL)
    g.and_(T, OFM, I(3), cond="DISP", tgt="RR_FT")
    g.L("RR_FT")
    g.jmp("RR_FD")
    g.jmp("RR_FF")
    g.jmp("RR_FH")
    g.jmp("RR_FH")
    # d: 53 bits at 60..8; bex = EMX + 5 - nsh + carry
    g.L("RR_FD")
    g.mov(T, I(8))
    g.call("RR_SHR")
    g.shr(T2, SH, 21)
    g.add(T, EMX, T2)
    g.sub(T, T, EX)
    g.add(T, T, I(5))
    g.sub(T2, T, I(2047), fe=1, cond="NN", tgt="RR_INF")
    g.sub(T2, T, I(1), fe=1, cond="N", tgt="RR_Z")
    g.shl(T2, SH, 12)
    g.shr(T2, T2, 12)
    g.shl(T, T, 20)
    g.or_(T2, T2, T)
    g.shl(T, SGN, 31)
    g.or_(VH, T2, T)
    g.mov(VL, SL, cond="JMP", tgt="RR_ST")
    # f: 24 bits at 60..37; bex = EMX + 34 - nsh + carry
    g.L("RR_FF")
    g.mov(T, I(37))
    g.call("RR_SHR")
    g.shr(T2, SL, 24)
    g.add(T, EMX, T2)
    g.sub(T, T, EX)
    g.add(T, T, I(34))
    g.sub(T2, T, I(255), fe=1, cond="NN", tgt="RR_INF")
    g.sub(T2, T, I(1), fe=1, cond="N", tgt="RR_Z")
    g.shl(T2, SL, 9)
    g.shr(T2, T2, 9)
    g.shl(T, T, 23)
    g.or_(T2, T2, T)
    g.shl(T, SGN, 31)
    g.or_(VL, T2, T)
    g.mov(VH, I(0), cond="JMP", tgt="RR_ST")
    # h: 10 bits at 60..51; bex = EMX + 48 - nsh + carry (from single, out_half: EMX - 62 - nsh + carry)
    g.L("RR_FH")
    lkf, lk = g.lab("fh_f"), g.lab("fh_k")
    g.mov(T, I(51))
    g.call("RR_SHR")
    g.shr(T2, SL, 10)
    g.add(T, EMX, T2)
    g.sub(T, T, EX)
    g.jb(J_RF, lkf)
    g.add(T, T, I(48), cond="JMP", tgt=lk)
    g.L(lkf)
    g.sub(T, T, I(62))
    g.L(lk)
    g.sub(T2, T, I(63), fe=1, cond="NN", tgt="RR_INF")
    g.sub(T2, T, I(1), fe=1, cond="N", tgt="RR_Z")
    g.shl(T2, SL, 23)
    g.shr(T2, T2, 23)
    g.shl(T, T, 9)
    g.or_(T2, T2, T)
    g.shl(T, SGN, 15)
    g.or_(VL, T2, T)
    g.mov(VH, I(0), cond="JMP", tgt="RR_ST")
    # infinity of the output format, sign SGN
    g.L("RR_INF")
    g.and_(T, OFM, I(3), cond="DISP", tgt="RR_IT")
    g.L("RR_IT")
    g.jmp("RR_INFD")
    g.jmp("RR_INFF")
    g.jmp("RR_INFH")
    g.jmp("RR_INFH")
    g.L("RR_INFD")
    g.shl(T, SGN, 31)
    g.or_(VH, T, IH(0x7FF0))
    g.mov(VL, I(0), cond="JMP", tgt="RR_ST")
    g.L("RR_INFF")
    g.shl(T, SGN, 31)
    g.or_(VL, T, IH(0x7F80))
    g.mov(VH, I(0), cond="JMP", tgt="RR_ST")
    g.L("RR_INFH")
    g.shl(T, SGN, 15)
    g.or_(VL, T, I(0x7E00))
    g.mov(VH, I(0), cond="JMP", tgt="RR_ST")
    g.L("RR_Z")
    g.mov(VH, I(0))
    g.mov(VL, I(0))
    # ---- end of a stage: the result in VH:VL
    g.L("RR_ST")
    lfin = g.lab("st_fin")
    g.njb(J_RTWO, lfin)
    g.sub(T, GG, I(4), fe=1, cond="Z", tgt=lfin)
    g.add(T, GG, GG)
    g.setx(T)
    g.or_(ST, VH, ZR, xd=1)
    g.or_(ST + 1, VL, ZR, xd=1)
    g.add(GG, GG, I(1), cond="JMP", tgt="RR_GS")         # after group 3: GG = 4, the second stage
    # ---- the lane's result: max / min with rnd rounded to half, then into the output long word
    g.L(lfin)
    lnr = g.lab("ln_nr")
    g.njb(J_RRN, lnr)
    g.mov(T, "J")
    g.and_(T, T, I(7), fe=1, cond="Z", tgt=lnr)          # fadd: rounded by the reduction
    g.call("RR_RNDR")
    g.L(lnr)
    # o_fmt: rnd -> 16 bits, ext -> 32, else fmt
    lof, loh, lnx, lf1, lh1, lh2, lnf, lnh = (g.lab(x) for x in ("o_f", "o_h", "o_nx", "o_f1", "o_h1", "o_h2",
                                                                  "o_nf", "o_nh"))
    g.jb(J_RRN, loh)
    g.jb(J_RXT, lof)
    g.jb(J_RH, loh)
    g.jb(J_RF, lof)
    g.mov(OUTH, VH)                                      # 64: the one lane
    g.mov(OUTL, VL, cond="JMP", tgt="RR_OUT")
    g.L(lof)                                             # 32: lane 0 -> OUTH, 1 -> OUTL
    g.and_(T, LANE, I(1), fe=1, cond="NZ", tgt=lf1)
    g.mov(OUTH, VL, cond="JMP", tgt=lnf)
    g.L(lf1)
    g.mov(OUTL, VL, cond="JMP", tgt=lnf)
    g.L(loh)                                             # 16: lane j at bits 63 - 16 j
    g.and_(T, LANE, I(1), fe=1, cond="NZ", tgt=lh1)
    g.shl(VL, VL, 16)
    g.L(lh1)
    g.and_(T, LANE, I(2), fe=1, cond="NZ", tgt=lh2)
    g.or_(OUTH, OUTH, VL, cond="JMP", tgt=lnh)
    g.L(lh2)
    g.or_(OUTL, OUTL, VL)
    g.L(lnh)                                             # 4 lanes
    g.add(LANE, LANE, I(1))
    g.sub(T, LANE, I(4), fe=1, cond="NZ", tgt="RR_LANE")
    g.jmp("RR_OUT")
    g.L(lnf)                                             # 2 lanes
    g.add(LANE, LANE, I(1))
    g.sub(T, LANE, I(2), fe=1, cond="NZ", tgt="RR_LANE")
    g.L("RR_OUT")
    g.wz(2, OUTH, zm=False)
    g.wz(3, OUTL, zm=False)
    g.done()
    del lnx
    # ---- max min iadd band and bor or (FL: the and / or flag)
    g.L("RR_OTH")
    g.call("RR_GETV")
    g.call("RR_MSB")
    lz, lnx, lfo, lend, lmm, lsame, lsel = (g.lab(x) for x in ("o_z", "o_nx", "o_fo", "o_end", "o_mm", "o_same",
                                                                 "o_sel"))
    g.or_(T2, VH, VL, fe=1, cond="Z", tgt=lz)
    g.mov(T2, I(1))
    g.L(lz)                                              # T2 = v != 0
    g.or_(T, IX, ZR, fe=1, cond="NZ", tgt=lnx)
    g.mov(AH, VH)
    g.mov(AL, VL)
    g.mov(FL, T2, cond="JMP", tgt=lend)
    g.L(lnx)
    g.mov(T, "J")
    g.and_(T, T, I(7))
    g.sub(T3, T, I(5), fe=1, cond="NZ", tgt=lfo)
    g.and_(FL, FL, T2, cond="JMP", tgt=lend)            # and
    g.L(lfo)
    g.or_(FL, FL, T2)
    g.and_(T, T, I(7), cond="DISP", tgt="RR_OT")
    g.L("RR_OT")
    for h in (lend, "RR_MAX", "RR_MIN", "RR_IADD", "RR_BAND", lend, "RR_BOR", lend):
        g.jmp(h)
    g.L("RR_IADD")
    g.add(AL, AL, VL, fe=1)
    g.adc(AH, AH, VH, cond="JMP", tgt=lend)
    g.L("RR_BAND")
    g.and_(AH, AH, VH)
    g.and_(AL, AL, VL, cond="JMP", tgt=lend)
    g.L("RR_BOR")
    g.or_(AH, AH, VH)
    g.or_(AL, AL, VL, cond="JMP", tgt=lend)
    g.L("RR_MIN")
    g.mov(T5, I(1), cond="JMP", tgt=lmm)
    g.L("RR_MAX")
    g.mov(T5, I(0))
    g.L(lmm)                                             # T3 = v < acc (sign-magnitude, +0 > -0)
    g.xor(T, VH, AH)
    g.shr(T, T, 31, fe=1, cond="Z", tgt=lsame)
    g.shr(T3, VH, 31, cond="JMP", tgt=lsel)              # signs differ: v < acc when v is negative
    g.L(lsame)
    g.shl(T, VH, 1)
    g.shr(T, T, 1)
    g.shl(T2, AH, 1)
    g.shr(T2, T2, 1)
    g.sub(T4, VL, AL, fe=1)
    g.sbc(T4, T, T2, fe=1)                               # C: |v| >= |acc|
    g.adc(T3, ZR, ZR)
    g.shr(T, VH, 31)
    g.xor(T3, T3, T)
    g.xor(T3, T3, I(1))                                  # v negative: |v| >= |acc|; else |v| < |acc|
    g.L(lsel)
    g.xor(T3, T3, T5)                                    # max: take v when !(v < acc); min: when v < acc
    g.xor(T3, T3, I(1), fe=1, cond="Z", tgt=lend)
    g.mov(AH, VH)
    g.mov(AL, VL)
    g.L(lend)
    g.sub(T, IX, NL, fe=1)
    g.add(IX, IX, I(1), cond="NZ", tgt="RR_OTH")
    lfl = g.lab("o_fl")
    g.mov(T, "J")
    g.and_(T, T, I(7))
    g.sub(T2, T, I(5), fe=1, cond="Z", tgt=lfl)
    g.sub(T2, T, I(7), fe=1, cond="Z", tgt=lfl)
    g.mov(VH, AH)
    g.mov(VL, AL)
    g.call("RR_LSB")
    g.jmp("RR_ST")
    g.L(lfl)
    g.mov(VH, I(0))
    g.mov(VL, FL, cond="JMP", tgt="RR_ST")
    # ---- subroutines
    g.L("RR_GETV")                                       # VH:VL = input IX of the stage (the lane LSEL)
    lg2, lx, lfw, lw1, lw2, lpk, lnorm, lret = (g.lab(x) for x in ("gv2", "gv_x", "gv_fw", "gv_w1", "gv_w2",
                                                                    "gv_pk", "gv_n", "gv_r"))
    lrd, lk1 = g.lab("gv_rd"), g.lab("gv_k1")
    g.sub(T, GG, I(4), fe=1, cond="Z", tgt=lg2)
    g.njb(J_RL2, lrd)                                    # an L1BM item: read the input
    g.mov(T, "J")                                        # an L2BM item: the input's kind
    g.shr(T, T, 19)
    g.or_(T2, IX, ZR, fe=1, cond="Z", tgt=lk1)
    g.shr(T, T, 2)
    g.L(lk1)
    g.and_(T, T, I(3), fe=1, cond="Z", tgt=lrd)          # 0: the long word
    g.mov(VH, I(0))
    g.sub(T2, T, I(1), fe=1, cond="NZ", tgt="RR_IDW")    # 2: the identity
    g.mov(VL, I(0), cond="JMP", tgt="RR_GVX")            # 1: zero
    g.L(lrd)
    g.shl(T, GG, 2)
    g.add(T, T, IX)
    g.and_(T2, LSEL, I(16))
    g.or_(T, T, T2)
    g.seti(T)
    g.nop()
    g.nop()
    g.mov(VH, "EH")
    g.mov(VL, "EL")
    g.L("RR_GVX")                                        # the lane of the long word VH:VL
    g.jb(J_RXT, lx)
    g.jb(J_RH, lx)
    g.njb(J_RF, lret)                                    # 64-bit lanes: the long word
    g.and_(T, LSEL, I(2), fe=1, cond="NZ", tgt=lfw)      # 32: word LSEL[1]
    g.mov(VL, VH)
    g.L(lfw)
    g.mov(VH, I(0), cond="RET")
    g.L(lx)                                              # 16: word LSEL[1], half LSEL[0]
    g.and_(T, LSEL, I(2), fe=1, cond="NZ", tgt=lw1)
    g.mov(VL, VH)
    g.L(lw1)
    g.and_(T, LSEL, I(1), fe=1, cond="NZ", tgt=lw2)
    g.shr(VL, VL, 16)
    g.L(lw2)
    g.shl(VL, VL, 16)
    g.shr(VL, VL, 16)
    g.mov(VH, I(0))
    g.njb(J_RXT, lret)
    # ext: half -> single (mn_l1bm h2s): exponent 0 -> 0, 63 -> 255, else + 96; sign and mantissa kept
    g.shr(T, VL, 9)
    g.and_(T, T, I(63), fe=1, cond="Z", tgt=lpk)
    g.sub(T2, T, I(63), fe=1, cond="NZ", tgt=lnorm)
    g.mov(T, I(255), cond="JMP", tgt=lpk)
    g.L(lnorm)
    g.add(T, T, I(96))
    g.L(lpk)
    g.shr(T2, VL, 15)
    g.shl(T2, T2, 31)
    g.shl(T, T, 23)
    g.or_(T, T, T2)
    g.and_(T2, VL, I(0x1FF))
    g.shl(T2, T2, 14)
    g.or_(VL, T, T2)
    g.L(lret)
    g.ret()
    g.L(lg2)                                             # the second stage: the first-stage results
    g.add(T, IX, IX)
    g.setx(T)
    g.or_(VH, ST, ZR, am=1)
    g.or_(VL, ST + 1, ZR, am=1, cond="RET")
    g.L("RR_IDW")                                        # VH:VL = the identity in every lane (mn_l2bm identw):
    li1, lim, lia, lmf, lmh, laf, lah = (g.lab(x) for x in ("id1", "idm", "ida", "idmf", "idmh", "idaf", "idah"))
    g.mov(VL, I(0))                                      # max / band all ones, min all ones but the signs,
    g.mov(T, "J")                                        # and 1, the others 0
    g.and_(T, T, I(7), cond="DISP", tgt="RR_IDT")
    g.L("RR_IDT")
    for h in ("RR_GVX", li1, lim, "RR_GVX", li1, lia, "RR_GVX", "RR_GVX"):
        g.jmp(h)
    g.L(li1)
    g.sub(VH, ZR, I(1))
    g.mov(VL, VH, cond="JMP", tgt="RR_GVX")
    g.L(lim)
    g.sub(VL, ZR, I(1))
    g.shr(VH, VL, 1)
    g.jb(J_RF, lmf)
    g.jb(J_RH, lmh)
    g.jmp("RR_GVX")
    g.L(lmf)
    g.mov(VL, VH, cond="JMP", tgt="RR_GVX")
    g.L(lmh)
    g.mov(VH, IH(0x7FFF))
    g.or_(VH, VH, I(0x7FFF))
    g.mov(VL, VH, cond="JMP", tgt="RR_GVX")
    g.L(lia)
    g.mov(VL, I(1))
    g.jb(J_RF, laf)
    g.jb(J_RH, lah)
    g.jmp("RR_GVX")
    g.L(laf)
    g.mov(VH, I(1), cond="JMP", tgt="RR_GVX")
    g.L(lah)
    g.mov(VH, IH(1))
    g.or_(VH, VH, I(1))
    g.mov(VL, VH, cond="JMP", tgt="RR_GVX")
    g.L("RR_RNDR")                                       # VL = the single VL rounded to half (mn_l1bm rnd_r)
    lup, lnu, lz, lmx, le = g.lab("rn_up"), g.lab("rn_nu"), g.lab("rn_z"), g.lab("rn_mx"), g.lab("rn_e")
    g.shl(T, VL, 9)
    g.shr(T, T, 23)                                      # s[22:14]
    g.shr(T2, VL, 13)
    g.and_(T2, T2, I(1), fe=1, cond="Z", tgt=lnu)        # s[13] = 0: down
    g.shl(T3, VL, 19)
    g.or_(T3, T3, ZR, fe=1, cond="NZ", tgt=lup)          # s[12:0] != 0: up
    g.and_(T3, T, I(1), fe=1, cond="Z", tgt=lnu)         # a tie: up when s[14] is odd
    g.L(lup)
    g.add(T, T, I(1))                                    # k (10 bits)
    g.L(lnu)
    g.shl(T2, VL, 1)
    g.shr(T2, T2, 24)                                    # s[30:23]
    g.shr(T3, T, 9)
    g.add(T2, T2, T3)                                    # eh = s[30:23] + k[9]
    g.and_(T, T, I(0x1FF))                               # k[8:0]
    g.sub(T3, T2, I(96), fe=1, cond="N", tgt=lz)         # eh < 96: 0
    g.sub(T4, T3, I(64), fe=1, cond="NN", tgt=lmx)       # eh > 159: 63
    g.jmp(le)
    g.L(lz)
    g.mov(T3, I(0), cond="JMP", tgt=le)
    g.L(lmx)
    g.mov(T3, I(63))
    g.L(le)
    g.shr(T2, VL, 31)
    g.shl(T2, T2, 15)
    g.shl(T3, T3, 9)
    g.or_(T, T, T3)
    g.or_(VL, T, T2)
    g.mov(VH, I(0), cond="RET")
    g.L("RR_UNPK")                                       # SGN, EX, SH:SL = sig << 3, T3 = emax, T4 = dmax
    luf, luh = g.lab("uf"), g.lab("uh")
    g.jb(J_RF, luf)
    g.jb(J_RH, luh)
    g.shr(SGN, VH, 31)
    g.shl(EX, VH, 1)
    g.shr(EX, EX, 21)
    g.shl(T, VH, 12)
    g.shr(T, T, 12)
    g.or_(T, T, IH(0x10))
    g.fsl(SH, T, VL, 3)
    g.shl(SL, VL, 3)
    g.mov(T3, I(2047))
    g.mov(T4, I(56), cond="RET")
    g.L(luf)
    g.shr(SGN, VL, 31)
    g.shl(EX, VL, 1)
    g.shr(EX, EX, 24)
    g.shl(T, VL, 9)
    g.shr(T, T, 9)
    g.or_(T, T, IH(0x80))
    g.shl(SL, T, 3)
    g.mov(SH, I(0))
    g.mov(T3, I(255))
    g.mov(T4, I(27), cond="RET")
    g.L(luh)
    g.shl(SGN, VL, 16)
    g.shr(SGN, SGN, 31)
    g.shl(EX, VL, 17)
    g.shr(EX, EX, 26)
    g.shl(T, VL, 23)
    g.shr(T, T, 23)
    g.or_(T, T, I(0x200))
    g.shl(SL, T, 3)
    g.mov(SH, I(0))
    g.mov(T3, I(63))
    g.mov(T4, I(13), cond="RET")
    g.L("RR_SHR")                                        # SH:SL = SH:SL >> T (0..63), nearest even
    lret, lhi, l32, ladd = g.lab("sr_ret"), g.lab("sr_hi"), g.lab("sr_32"), g.lab("sr_add")
    g.or_(T, T, ZR, fe=1, cond="Z", tgt=lret)
    g.sub(T2, T, I(32), fe=1, cond="NN", tgt=lhi)
    g.setk(T)                                            # 1..31: + 2^(n-1) - 1 + lsb, then >> n
    g.fsr(T3, SH, SL, "K")
    g.and_(T3, T3, I(1))
    g.sub(T4, T, I(1))
    g.setk(T4)
    g.sub(T5, ZR, I(1))
    g.fsl(T4, ZR, T5, "K")
    g.add(SL, SL, T4, fe=1)
    g.adc(SH, SH, ZR)
    g.add(SL, SL, T3, fe=1)
    g.adc(SH, SH, ZR)
    g.setk(T)
    g.fsr(SL, SH, SL, "K")
    g.fsr(SH, ZR, SH, "K", cond="RET")
    g.L(lhi)                                             # 32..63
    g.setk(T2)
    g.fsr(T3, ZR, SH, "K")
    g.and_(T3, T3, I(1))
    g.sub(T5, ZR, I(1))
    g.sub(T4, T2, I(1), fe=1, cond="N", tgt=l32)
    g.setk(T4)
    g.fsl(T4, ZR, T5, "K")
    g.add(SL, SL, T5, fe=1)
    g.adc(SH, SH, T4, cond="JMP", tgt=ladd)
    g.L(l32)
    g.shr(T4, T5, 1)
    g.add(SL, SL, T4, fe=1)
    g.adc(SH, SH, ZR)
    g.L(ladd)
    g.add(SL, SL, T3, fe=1)
    g.adc(SH, SH, ZR)
    g.setk(T2)
    g.fsr(SL, ZR, SH, "K")
    g.mov(SH, I(0), cond="RET")
    g.L(lret)
    g.ret()
    g.L("RR_MSB")                                        # the lane to the top of VH:VL
    lf, lh = g.lab("ms_f"), g.lab("ms_h")
    g.jb(J_RF, lf)
    g.jb(J_RH, lh)
    g.ret()
    g.L(lf)
    g.mov(VH, VL)
    g.mov(VL, I(0), cond="RET")
    g.L(lh)
    g.shl(VH, VL, 16)
    g.mov(VL, I(0), cond="RET")
    g.L("RR_LSB")                                        # back to the low bits
    lf, lh = g.lab("ls_f"), g.lab("ls_h")
    g.jb(J_RF, lf)
    g.jb(J_RH, lh)
    g.ret()
    g.L(lf)
    g.mov(VL, VH)
    g.mov(VH, I(0), cond="RET")
    g.L(lh)
    g.shr(VL, VH, 16)
    g.mov(VH, I(0), cond="RET")


# ------------------------------------------------------------------------------------------ BFN
def gen_bfn(g: Gen):
    """Block-float conversion of one cycle of a MAB (SPEC.md WP13), x of PE p in R[4p .. 4p+3].

    Per block: the largest exponent MX and the "top bits all ones" flag TP of its elements (pass 1),
    the common exponent COMM = MX + TP (+ dr for h), then every element is converted in place (pass 2).
    d: one block of the 4 MSB long words; f: element 0 / 1 of the MSB long words (2 blocks); g: one
    block of the 8 singles; h: the 16 halves of the MSB long words, and of the LSB long words. For d /
    f / g the LSB long words become 0. Then the 4 results go out through ZA, one YIELD each.
    """
    EV, MX, TP, COMM, CM, TOPM, BS, LC, WV, EL, RS, T, T2, T3, T4 = range(16, 31)
    g.L("BFN")
    g.jb(J_DM0, "BF_FG")                         # f, g
    g.jb(J_DM1, "BF_H")
    # ======== d: one block of 4 doubles (hi R[X], lo R[X + 1], X = 0, 4, 8, 12)
    g.mov(MX, I(0))
    g.mov(TP, I(0))
    g.setx(I(0))
    g.mov(LC, I(4))
    g.L("BFD_M")
    g.or_(EV, 0, ZR, am=1)
    g.or_(EL, 1, ZR, am=1)
    g.shr(T, EV, 20)
    g.and_(T, T, I(0x7FF))                       # e
    g.mov(T3, I(0))
    l = g.lab("bfd_t")
    g.andn(T2, EV, IH(0xFFF0))
    g.sub(T2, T2, IH(0x000F))
    g.sub(T2, T2, I(0xFFFF), fe=1, cond="NZ", tgt=l)   # high mantissa bits all ones?
    g.add(T2, EL, I(1), fe=1, cond="NZ", tgt=l)        # low all ones?
    g.mov(T3, I(1))
    g.L(l)
    g.call("BF_MXU")
    g.setx(I(4), xd=1)
    g.sub(LC, LC, I(1), fe=1, cond="NZ", tgt="BFD_M")
    g.add(COMM, MX, TP)
    g.mov(T, I(2047))
    g.call("BF_BS")
    g.shl(CM, COMM, 20)
    g.setx(I(0))
    g.mov(LC, I(4))
    g.L("BFD_C")
    g.or_(EV, 0, ZR, am=1)
    g.or_(EL, 1, ZR, am=1)
    g.call("BF_CV64")
    g.or_(0, EV, ZR, xd=1)
    g.or_(1, EL, ZR, xd=1)
    g.setx(I(4), xd=1)
    g.sub(LC, LC, I(1), fe=1, cond="NZ", tgt="BFD_C")
    g.jmp("BF_LSB0")
    # ======== f (2 blocks of 4: words b, b + 4, b + 8, b + 12) and g (1 block of 8: words X, X + 1)
    g.L("BF_FG")
    g.jb(J_DM1, "BF_G")
    g.mov(TOPM, IH(0x007F))
    g.or_(TOPM, TOPM, I(0xFFFF))                 # f: all 23 mantissa bits
    g.setx(I(0))
    g.mov(WV, I(2))                              # blocks to do
    g.L("BFF_BLK")
    g.mov(MX, I(0))
    g.mov(TP, I(0))
    g.mov(LC, I(4))
    g.L("BFF_M")
    g.or_(EV, 0, ZR, am=1)
    g.call("BF_MXS")
    g.setx(I(4), xd=1)
    g.sub(LC, LC, I(1), fe=1, cond="NZ", tgt="BFF_M")
    g.setx(I(16), xd=1)                          # back to the block's first word (X - 16)
    g.call("BF_PREPS")
    g.mov(LC, I(4))
    g.L("BFF_C")
    g.or_(EV, 0, ZR, am=1)
    g.call("BF_CV32")
    g.or_(0, EV, ZR, xd=1)
    g.setx(I(4), xd=1)
    g.sub(LC, LC, I(1), fe=1, cond="NZ", tgt="BFF_C")
    g.sub(WV, WV, I(1), fe=1, cond="Z", tgt="BF_LSB0")
    g.setx(I(17), xd=1, cond="JMP", tgt="BFF_BLK")   # X - 16 + 1: the next block
    g.L("BF_G")
    g.mov(TOPM, IH(0x007F))
    g.or_(TOPM, TOPM, I(0xFFE0))                 # g: the top 18 mantissa bits
    g.mov(MX, I(0))
    g.mov(TP, I(0))
    g.setx(I(0))
    g.mov(LC, I(4))
    g.L("BFG_M")
    g.or_(EV, 0, ZR, am=1)
    g.call("BF_MXS")
    g.or_(EV, 1, ZR, am=1)
    g.call("BF_MXS")
    g.setx(I(4), xd=1)
    g.sub(LC, LC, I(1), fe=1, cond="NZ", tgt="BFG_M")
    g.setx(I(0))
    g.call("BF_PREPS")
    g.mov(LC, I(4))
    g.L("BFG_C")
    g.or_(EV, 0, ZR, am=1)
    g.call("BF_CV32")
    g.or_(0, EV, ZR, xd=1)
    g.or_(EV, 1, ZR, am=1)
    g.call("BF_CV32")
    g.or_(1, EV, ZR, xd=1)
    g.setx(I(4), xd=1)
    g.sub(LC, LC, I(1), fe=1, cond="NZ", tgt="BFG_C")
    g.jmp("BF_LSB0")
    # ======== h: 2 blocks of 16 halves (words X, X + 1, X = 2b, 2b + 4, ...)
    g.L("BF_H")
    g.mov(T, "J")
    g.shr(T, T, 11)
    g.and_(T, T, I(3))                           # dr = iselb[1:0]
    g.mov(TOPM, I(0x1FF))
    g.setk(T)
    g.shr(TOPM, TOPM, "K")
    g.shl(TOPM, TOPM, "K")                       # the top 9 - dr mantissa bits
    g.setx(I(0))
    g.mov(EL, I(2))                              # blocks to do
    g.L("BFH_BLK")
    g.mov(MX, I(0))
    g.mov(TP, I(0))
    g.mov(LC, I(4))
    g.L("BFH_M")
    for w in (0, 1):
        g.or_(WV, w, ZR, am=1)
        g.shr(EV, WV, 16)
        g.call("BF_MXH")
        g.and_(EV, WV, I(0xFFFF))
        g.call("BF_MXH")
    g.setx(I(4), xd=1)
    g.sub(LC, LC, I(1), fe=1, cond="NZ", tgt="BFH_M")
    g.setx(I(16), xd=1)
    g.mov(T, "J")
    g.shr(T, T, 11)
    g.and_(T, T, I(3))
    g.add(COMM, MX, TP)
    g.add(COMM, COMM, T)                         # + dr
    g.mov(T, I(63))
    g.call("BF_BS")
    g.shl(CM, COMM, 9)
    g.mov(LC, I(4))
    g.L("BFH_C")
    for w in (0, 1):
        g.or_(WV, w, ZR, am=1)
        g.shr(EV, WV, 16)
        g.call("BF_CV16")
        g.shl(EV, EV, 16)
        g.and_(WV, WV, I(0xFFFF))
        g.or_(WV, WV, EV)                        # {converted upper half, lower half}
        g.and_(EV, WV, I(0xFFFF))
        g.call("BF_CV16")
        g.andn(WV, WV, I(0xFFFF))
        g.or_(w, WV, EV, xd=1)
    g.setx(I(4), xd=1)
    g.sub(LC, LC, I(1), fe=1, cond="NZ", tgt="BFH_C")
    g.sub(EL, EL, I(1), fe=1, cond="Z", tgt="BF_OUT")
    g.setx(I(18), xd=1, cond="JMP", tgt="BFH_BLK")   # X - 16 + 2: block 1
    # ======== the LSB long words of d / f / g results are 0; then the 4 results
    g.L("BF_LSB0")
    for p in range(4):
        g.mov(4 * p + 2, I(0))
        g.mov(4 * p + 3, I(0))
    g.L("BF_OUT")
    for p in range(4):
        for w in range(4):
            g.wz(w, 4 * p + w, zm=False)
        g.op("YIELD")
    g.mov(T, I(0))
    g.wf(T, fm=False)
    g.done()
    # ---- block state: BS = 2 (COMM >= emax T), 1 (MX = 0), 0
    g.L("BF_BS")
    g.mov(BS, I(2))
    g.sub(T, COMM, T, fe=1, cond="NN", tgt="BF_BSR")
    g.mov(BS, I(1))
    g.mov(T, MX, fe=1, cond="Z", tgt="BF_BSR")
    g.mov(BS, I(0))
    g.L("BF_BSR")
    g.ret()
    # ---- f / g block prep
    g.L("BF_PREPS")
    g.add(COMM, MX, TP)
    g.mov(T, I(255))
    g.call("BF_BS")
    g.shl(CM, COMM, 23, cond="RET")
    # ---- max update with e in T and top in T3
    g.L("BF_MXU")
    g.sub(T2, T, MX, fe=1, cond="N", tgt="BF_MXR")
    g.op("NOP", cond="Z", tgt="BF_MXE")
    g.mov(MX, T)
    g.mov(TP, T3, cond="RET")
    g.L("BF_MXE")
    g.or_(TP, TP, T3)
    g.L("BF_MXR")
    g.ret()
    # single element EV: e, top (mantissa & TOPM == TOPM)
    g.L("BF_MXS")
    g.shr(T, EV, 23)
    g.and_(T, T, I(0xFF))
    g.mov(T3, I(0))
    g.and_(T2, EV, TOPM)
    g.sub(T2, T2, TOPM, fe=1, cond="NZ", tgt="BF_MXU")
    g.mov(T3, I(1), cond="JMP", tgt="BF_MXU")
    # half element EV
    g.L("BF_MXH")
    g.shr(T, EV, 9)
    g.and_(T, T, I(0x3F))
    g.mov(T3, I(0))
    g.and_(T2, EV, TOPM)
    g.sub(T2, T2, TOPM, fe=1, cond="NZ", tgt="BF_MXU")
    g.mov(T3, I(1), cond="JMP", tgt="BF_MXU")
    # ---- RNE(T2 >> sh) for a one-word significand T2, sh in K: the result in T3
    g.L("BF_RNE")
    g.fsr(T3, ZR, T2, "K")                       # kept
    g.fsr(T2, T2, ZR, "K")                       # the bits shifted out, at the top
    g.and_(T, T3, I(1))
    g.add(T, T, IH(0x7FFF))
    g.add(T, T, I(0xFFFF))
    g.add(T, T, T2, fe=1)
    g.adc(T3, T3, I(0), fe=1, cond="RET")        # Z: r == 0
    # ---- convert a single (f / g) in EV
    g.L("BF_CV32")
    sp, e0, r0 = g.lab("c32_sp"), g.lab("c32_e0"), g.lab("c32_r0")
    g.and_(RS, EV, IH(0x8000))
    g.mov(T, BS, fe=1, cond="NZ", tgt=sp)
    g.shr(T, EV, 23)
    g.and_(T, T, I(0xFF), fe=1, cond="Z", tgt=e0)
    g.sub(T, COMM, T)
    g.add(T, T, I(1))                            # sh = d + 1 (+ 5 for g)
    l = g.lab("c32_g")
    g.njb(J_DM1, l)
    g.add(T, T, I(5))
    g.L(l)
    g.sub(T2, T, I(25), fe=1, cond="NN", tgt=e0)   # sh >= 25: r = 0
    g.setk(T)
    g.andn(T2, EV, IH(0xFF80))
    g.or_(T2, T2, IH(0x0080))
    g.call("BF_RNE")
    g.op("NOP", cond="Z", tgt=e0)
    l = g.lab("c32_g2")
    g.njb(J_DM1, l)
    g.shl(T3, T3, 5)
    g.L(l)
    g.or_(EV, RS, CM)
    g.or_(EV, EV, T3, cond="RET")
    g.L(e0)
    g.or_(EV, RS, CM, cond="RET")                # f / g have no bfe
    g.L(sp)
    g.sub(T, T, I(1), fe=1, cond="NZ", tgt=g.lab("c32_inf"))
    linf = f"c32_inf.{g.k}"
    g.mov(EV, RS, cond="RET")                    # block of zeros: the sign
    g.L(linf)
    g.or_(EV, RS, IH(0x7F80), cond="RET")
    # ---- convert a half in EV (h: bfe flag, dr)
    g.L("BF_CV16")
    sp, e0, nf, sh_ok = g.lab("c16_sp"), g.lab("c16_e0"), g.lab("c16_nf"), g.lab("c16_sh")
    g.and_(RS, EV, I(0x8000))
    g.mov(T, BS, fe=1, cond="NZ", tgt=sp)
    g.shr(T, EV, 9)
    g.and_(T, T, I(0x3F), fe=1, cond="Z", tgt=e0)
    g.sub(T, COMM, T)                            # d
    g.mov(T4, I(0))                              # flag
    g.njb(5, nf)                                 # bfe: flag = d > lim | (d == lim & !top)
    g.mov(T2, "J")
    g.shr(T2, T2, 11)
    g.and_(T2, T2, I(3))
    g.add(T2, T2, I(6))                          # lim = 6 + dr
    g.sub(T2, T, T2, fe=1, cond="N", tgt=nf)     # d < lim: no flag
    g.mov(T4, I(1), cond="NZ", tgt=nf)           # d > lim: flag
    g.and_(T2, EV, TOPM)
    g.sub(T2, T2, TOPM, fe=1, cond="Z", tgt=g.lab("c16_top"))
    ltop = f"c16_top.{g.k}"
    g.jmp(nf)                                    # d == lim, not top: flag (T4 = 1)
    g.L(ltop)
    g.mov(T4, I(0))
    g.L(nf)
    g.mov(T4, T4, fe=1, cond="NZ", tgt=g.lab("c16_f"))
    lf = f"c16_f.{g.k}"
    g.add(T, T, I(1), cond="JMP", tgt=sh_ok)     # sh = d + 1
    g.L(lf)
    g.sub(T, T, I(5))                            # sh = d - 5
    g.L(sh_ok)
    g.sub(T2, T, I(11), fe=1, cond="NN", tgt=e0)   # sh >= 11: r = 0
    g.setk(T)
    g.and_(T2, EV, I(0x1FF))
    g.or_(T2, T2, I(0x200))
    g.call("BF_RNE")
    g.op("NOP", cond="Z", tgt=e0)
    g.or_(EV, RS, T3)
    g.mov(T4, T4, fe=1, cond="NZ", tgt=g.lab("c16_ret"))
    lret = f"c16_ret.{g.k}"
    g.or_(EV, EV, CM)
    g.L(lret)
    g.ret()
    g.L(e0)                                      # zero element or r == 0: bfe ? s : s | common
    g.mov(EV, RS)
    g.njb(5, g.lab("c16_z"))
    lz = f"c16_z.{g.k}"
    g.ret()
    g.L(lz)
    g.or_(EV, EV, CM, cond="RET")
    g.L(sp)
    g.sub(T, T, I(1), fe=1, cond="NZ", tgt=g.lab("c16_inf"))
    linf = f"c16_inf.{g.k}"
    g.mov(EV, RS, cond="RET")
    g.L(linf)
    g.or_(EV, RS, I(0x7E00), cond="RET")
    # ---- convert a double in EV (hi) : EL (lo)
    g.L("BF_CV64")
    sp, e0, s32, rn = g.lab("c64_sp"), g.lab("c64_e0"), g.lab("c64_32"), g.lab("c64_rn")
    g.and_(RS, EV, IH(0x8000))
    g.mov(T, BS, fe=1, cond="NZ", tgt=sp)
    g.shr(T, EV, 20)
    g.and_(T, T, I(0x7FF), fe=1, cond="Z", tgt=e0)
    g.sub(T, COMM, T)
    g.add(T, T, I(1))                            # sh = d + 1
    g.sub(T2, T, I(54), fe=1, cond="NN", tgt=e0)   # r = 0
    g.andn(T4, EV, IH(0xFFF0))
    g.or_(T4, T4, IH(0x0010))                    # significand: T4 (21 bits) : EL
    g.sub(T2, T, I(32), fe=1, cond="NN", tgt=s32)
    g.setk(T)
    g.fsr(T3, T4, EL, "K")                       # kept lo
    g.fsr(T4, ZR, T4, "K")                       # kept hi
    g.fsr(T2, EL, ZR, "K", cond="JMP", tgt=rn)   # shifted-out bits at the top
    g.L(s32)
    g.setk(T2)                                   # sh - 32
    g.fsr(T3, ZR, T4, "K")                       # kept (one word)
    g.fsr(T2, T4, EL, "K")                       # the top of the bits shifted out
    g.fsr(T, EL, ZR, "K", fe=1)                  # the rest: sticky into bit 0
    g.mov(T4, I(0), cond="Z", tgt=rn)
    g.or_(T2, T2, I(1))
    g.L(rn)
    g.and_(T, T3, I(1))
    g.add(T, T, IH(0x7FFF))
    g.add(T, T, I(0xFFFF))
    g.add(T, T, T2, fe=1)
    g.adc(T3, T3, I(0), fe=1)
    g.adc(T4, T4, I(0))
    g.or_(T, T3, T4, fe=1, cond="Z", tgt=e0)     # r == 0
    g.or_(EV, RS, CM)
    g.or_(EV, EV, T4)
    g.mov(EL, T3, cond="RET")
    g.L(e0)
    g.or_(EV, RS, CM)                            # d has no bfe
    g.mov(EL, I(0), cond="RET")
    g.L(sp)
    g.mov(EL, I(0))
    g.sub(T, T, I(1), fe=1, cond="NZ", tgt=g.lab("c64_inf"))
    linf = f"c64_inf.{g.k}"
    g.mov(EV, RS, cond="RET")
    g.L(linf)
    g.or_(EV, RS, IH(0x7FF0), cond="RET")


# ------------------------------------------------------------------------------------------ matrix rounding
# MRND (kind 6, WP46): the final step of one output element of the matrix MAU (?mfma / ?mmul f / g / h) of the
# matrix unit on the virtual PEs (mn_mab_mat VMAT), in place of mn_mab_mrnd: round(D + c) once, bit for bit as
# mn_mab_mrnd (whose rules WP36 measured on the official emulator): c aligned to the adder grid 2^G0 (jam below it,
# dropped two or more places below), the dot product dropped for h when lead(c) - Ep >= 30, c placed exactly when
# the block is zero or c is far above the grid (lead(c) - G0 >= 70), one rounding to single or half (overflow:
# signed infinity, underflow / zero: +0). The client (the matrix unit) writes before the start:
#   R0 = D[31:0], R1 = D[63:32] (D the exact dot product on the grid, 48 bits sign-extended), R2 = G0 = Ep - K,
#   R3 = Ep (both signed), R4 = c (single, after e / sign / zeroc), R13 = flags: [0] the block is zero (ca or cb
#   0), [1] the result is +inf (ca or cb all ones, the block not zero), [2] h (the drop rule), [3] half output,
#   [4] the second half of a word (half output, odd element), [6:5] the ZM word of the result, [7] write 0 to ZM
#   words 2 and 3 (the first element of f / g and of a half output: the LSB long word of the result is 0).
# Result: the element's single in ZM word [6:5], or its half in the MSB half ([4] = 0) / LSB half ([4] = 1) of that
# word (the MSB half is kept in R14 for the next job); ZA, FA, FM and R8 .. R12, R15 .. R19 are kept. The caller
# derives the 4 MAU flags from the signs in ZM (mn_pe_core).
MR_DL, MR_DH, MR_G0, MR_EP, MR_C, MR_FL, MR_ZW = 0, 1, 2, 3, 4, 13, 14


def gen_mrnd(g: Gen):
    EC, UC, USE, UCG, OFF, MC, T2 = 6, 7, 8, 9, 10, 11, 12
    t = R_T
    SG, EG, FO, RES = R_SG, R_EG, R_FO, R_RES
    W0, W1, W2 = W[0], W[1], W[2]
    DL, DH, G0, EP, C, FL, ZW = MR_DL, MR_DH, MR_G0, MR_EP, MR_C, MR_FL, MR_ZW
    g.L("MRND")
    g.mov(W0, I(0))
    g.mov(W1, I(0))
    g.mov(W2, I(0))
    g.and_(t, FL, I(2), fe=1, cond="NZ", tgt="MR_BINF")      # the block gives +inf
    g.shr(EC, C, 23)
    g.and_(EC, EC, I(0xFF), fe=1, cond="Z", tgt="MR_CZ")      # c = 0
    g.sub(t, EC, I(255), fe=1, cond="Z", tgt="MR_CINF")
    g.sub(UC, EC, I(127))                                     # lead(c)
    g.mov(USE, I(1))                                          # add D
    g.and_(t, FL, I(4), fe=1, cond="Z", tgt="MR_ND")          # h: drop D when uc - ep >= 30
    g.sub(t, UC, EP)
    g.sub(t, t, I(30), fe=1, cond="N", tgt="MR_ND")
    g.mov(USE, I(0))
    g.L("MR_ND")
    g.and_(t, FL, I(1), fe=1, cond="NZ", tgt="MR_EX")         # the block is zero: c exactly
    g.sub(UCG, UC, G0)                                        # lead(c) on the grid
    g.sub(t, UCG, I(70), fe=1, cond="NN", tgt="MR_EX")        # c far above the grid: exactly
    g.mov(EG, G0)
    g.add(t, UCG, I(1), fe=1, cond="N", tgt="MR_ADD")         # ucg <= -2: c dropped (W = 0)
    g.sub(OFF, UCG, I(23), cond="JMP", tgt="MR_PL")           # c's LSB on the grid
    g.L("MR_EX")
    g.sub(EG, UC, I(48))
    g.mov(OFF, I(25))
    g.mov(USE, I(0))
    g.L("MR_PL")
    g.andn(MC, C, IH(0xFF80))
    g.or_(MC, MC, IH(0x0080))                                 # the significand (24 bits)
    g.mov(t, OFF, we=0, fe=1, cond="N", tgt="MR_PR")
    g.sub(T2, OFF, I(32), fe=1, cond="NN", tgt="MR_P2")
    g.setk(OFF)                                               # 0 .. 31: W1:W0 = MC << off
    g.fsl(W0, MC, ZR, "K")
    g.fsl(W1, ZR, MC, "K", cond="JMP", tgt="MR_SG")
    g.L("MR_P2")                                              # 32 .. 46: W2:W1 = MC << (off - 32)
    g.setk(T2)
    g.fsl(W1, MC, ZR, "K")
    g.fsl(W2, ZR, MC, "K", cond="JMP", tgt="MR_SG")
    g.L("MR_PR")                                              # -24 .. -1: W0 = MC >> -off, jam
    g.rsb(t, OFF, I(0))
    g.setk(t)
    g.fsr(W0, ZR, MC, "K")
    g.fsr(t, MC, ZR, "K", so=2, cond="NS", tgt="MR_SG")
    g.or_(W0, W0, I(1))
    g.L("MR_SG")                                              # c < 0: W = -W
    g.mov(t, C, we=0, fe=1, cond="NN", tgt="MR_ADD")
    g.rsb(W0, W0, I(0), fe=1)
    g.rsc(W1, W1, I(0), fe=1)
    g.rsc(W2, W2, I(0))
    g.L("MR_ADD")                                             # W += D (sign-extended)
    g.mov(t, USE, we=0, fe=1, cond="Z", tgt="MR_ABS")
    g.shr(T2, DH, 31)
    g.rsb(T2, T2, I(0))
    g.add(W0, W0, DL, fe=1)
    g.adc(W1, W1, DH, fe=1)
    g.adc(W2, W2, T2)
    g.L("MR_ABS")
    g.mov(SG, W2)
    g.mov(t, W2, we=0, fe=1, cond="NN", tgt="MR_RND")
    g.rsb(W0, W0, I(0), fe=1)
    g.rsc(W1, W1, I(0), fe=1)
    g.rsc(W2, W2, I(0))
    g.L("MR_RND")
    g.mov(FO, I(1))
    g.and_(t, FL, I(8), fe=1, cond="Z", tgt="MR_R1")
    g.mov(FO, I(2))
    g.L("MR_R1")
    g.call("ROUND3")
    g.L("MR_OUT")                                             # RES into ZM (FL is R13: ROUND kept it)
    g.and_(t, FL, I(8), fe=1, cond="Z", tgt="MR_WS")          # a single: the word as it is
    g.and_(t, FL, I(0x10), fe=1, cond="NZ", tgt="MR_WO")
    g.shl(ZW, RES, 16)                                        # the first half of a word: the MSB half
    g.mov(RES, ZW, cond="JMP", tgt="MR_WS")
    g.L("MR_WO")
    g.or_(RES, ZW, RES)                                       # the second: under the first
    g.L("MR_WS")
    g.shr(t, FL, 5)
    g.setx(t)                                                 # the word: (FL >> 5) mod 4
    g.wz(0, RES, xd=1)
    g.and_(t, FL, I(0x80), fe=1, cond="Z", tgt="MR_DN")
    g.wz(2, ZR)
    g.wz(3, ZR)
    g.L("MR_DN")
    g.done()
    g.L("MR_CZ")                                              # c = 0: D alone (none if the block is zero)
    g.mov(EG, G0)
    g.and_(t, FL, I(1), fe=1, cond="Z", tgt="MR_ADD1")
    g.mov(USE, I(0), cond="JMP", tgt="MR_ADD")
    g.L("MR_ADD1")
    g.mov(USE, I(1), cond="JMP", tgt="MR_ADD")
    # (RES is R5 = FL: the flags are read before RES is written)
    g.L("MR_BINF")                                            # +inf
    g.and_(t, FL, I(8), fe=1, cond="NZ", tgt="MR_BH")
    g.mov(RES, IH(0x7F80), cond="JMP", tgt="MR_OUT")
    g.L("MR_BH")
    g.mov(RES, I(0x7E00), cond="JMP", tgt="MR_OUT")
    g.L("MR_CINF")                                            # c = +-inf
    g.and_(T2, C, IH(0x8000))
    g.and_(t, FL, I(8), fe=1, cond="NZ", tgt="MR_CH")
    g.or_(RES, T2, IH(0x7F80), cond="JMP", tgt="MR_OUT")
    g.L("MR_CH")
    g.shr(T2, T2, 16)
    g.or_(RES, T2, I(0x7E00), cond="JMP", tgt="MR_OUT")


def build():
    g = Gen()
    # entry table: kind k at address k (WP46: 6 the matrix rounding, appended after the WP39 code, which keeps its
    # addresses)
    for k, lab in enumerate(["MAU", "FPALU", "BFN", "IMMS", "IMMU", "RRN", "MRND", "BAD"]):
        g.mov(ZR, I(0), cond="JMP", tgt=lab)
    g.L("BAD")
    g.done()
    gen_mau(g)
    g.gen_round()
    gen_fpalu(g)
    gen_imm(g)
    gen_rrn(g)
    gen_bfn(g)
    for lab in ("FPALU", "BFN"):
        if lab not in g.a.labels:
            g.L(lab)
            g.done()
    gen_mrnd(g)
    return g
