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


def build():
    g = Gen()
    # entry table: kind k at address k
    for k, lab in enumerate(["MAU", "FPALU", "BFN", "BAD", "BAD", "BAD", "BAD", "BAD"]):
        g.mov(ZR, I(0), cond="JMP", tgt=lab)
    g.L("BAD")
    g.done()
    gen_mau(g)
    g.gen_round()
    for lab in ("FPALU", "BFN"):
        if lab not in g.a.labels:
            g.L(lab)
            g.done()
    return g
