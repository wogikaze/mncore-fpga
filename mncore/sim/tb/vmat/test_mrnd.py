#!/usr/bin/env python3
"""WP46: the matrix rounding job of mn_ux (kind 6, MRND in mncore/rtl/fpu/ux/ucode.py) against mn_mab_mrnd.

  python mncore/sim/tb/vmat/test_mrnd.py [--n N] [--seed S] [--stim FILE]

mrnd() below is a line-by-line model of mncore/rtl/mab/mn_mab_mrnd.v (WP36: bit-exact to the official emulator in
the matrix tests); the microcode runs on the ISA simulator of ux.py (the RTL's reference, one micro-instruction per
clock) with the inputs the matrix unit writes (R0 .. R5, see ucode.gen_mrnd). The cases: random dot products, c
and common exponents around every boundary of the rules (grid, jam, drop, exact placement, specials), for f, g, h
and h with a half output. --stim writes the jobs for the RTL testbench of mn_ux (mncore/sim/tb/ux, tb_ux).
"""
from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "mncore" / "rtl" / "fpu" / "ux"))
import ucode  # noqa: E402
from ux import Sim, M32  # noqa: E402

KIND_MRND = 6
M76 = (1 << 76) - 1


def sx(v, n):
    v &= (1 << n) - 1
    return v - (1 << n) if v >> (n - 1) else v


def mrnd(prec, rnd_h, dsum, ca, cb, c):
    """mn_mab_mrnd: prec 1 f, 3 g, 2 h; dsum 48-bit two's complement (an int); returns z (32 bits)."""
    p_h, p_f = prec == 2, prec == 1
    emax = 0x3F if p_h else 0xFF
    bias2 = 62 if p_h else 254
    kgrid = 26 if p_h else (39 if p_f else 34)
    sc = c >> 31
    ec = (c >> 23) & 0xFF
    c_zero, c_inf = ec == 0, ec == 0xFF
    uc = ec - 127
    ep = ca + cb - bias2
    g0 = ep - kgrid
    bf_zero = ca == 0 or cb == 0
    bf_inf = (not bf_zero) and (ca == emax or cb == emax)
    ucg = uc - g0
    drop_d = p_h and not c_zero and (uc - ep) >= 30
    cdom = (not c_zero) and ucg >= 70
    exact = bf_zero or cdom
    gw = (uc - 48) if exact else g0
    off = 25 if exact else (ucg - 23)
    c_gone = (not exact) and ucg <= -2
    hout = p_h and rnd_h
    if bf_inf:
        return 0x7E00 if hout else 0x7F800000
    if c_inf:
        return ((sc << 15) | 0x7E00) if hout else ((sc << 31) | 0x7F800000)
    use_d = (not exact) and (not drop_d)
    if c_zero or c_gone:
        w = 0
    else:
        w = (1 << 23) | (c & 0x7FFFFF)
        if off >= 0:
            w = (w << (off & 0x7F)) & M76
        else:
            jam = 0
            for _ in range((-off) & 0x7F):
                jam |= w & 1
                w >>= 1
            w |= jam
        if sc:
            w = (-w) & M76
    if use_d:
        w = (w + (dsum & ((1 << 48) - 1)) + ((((1 << 28) - 1) << 48) if (dsum >> 47) & 1 else 0)) & M76
    neg = (w >> 75) & 1
    if neg:
        w = (-w) & M76
    if w == 0:
        return 0
    nsh = 0
    while not (w >> 75) & 1:
        w = (w << 1) & M76
        nsh += 1
    sig_s, rb_s, st_s = w >> 52, (w >> 51) & 1, int(w & ((1 << 51) - 1) != 0)
    sig_h, rb_h, st_h = w >> 66, (w >> 65) & 1, int(w & ((1 << 65) - 1) != 0)
    if hout:
        inc = rb_h & (st_h | (sig_h & 1))
        sig_r = sig_h + inc
        carry = (sig_r >> 10) & 1
    else:
        inc = rb_s & (st_s | (sig_s & 1))
        sig_r = sig_s + inc
        carry = (sig_r >> 24) & 1
    eo = gw + 75 - nsh + (31 if hout else 127) + carry
    if eo >= (63 if hout else 255):
        return ((neg << 15) | 0x7E00) if hout else ((neg << 31) | 0x7F800000)
    if eo <= 0:
        return 0
    if hout:
        return (neg << 15) | ((eo & 0x3F) << 9) | ((sig_r >> 1) & 0x1FF if carry else sig_r & 0x1FF)
    return (neg << 31) | ((eo & 0xFF) << 23) | ((sig_r >> 1) & 0x7FFFFF if carry else sig_r & 0x7FFFFF)


def regs(prec, rnd_h, dsum, ca, cb, c, k):
    """The R0 .. R4 and R13 the matrix unit writes (ucode.gen_mrnd) for output element k."""
    p_h, p_f = prec == 2, prec == 1
    hout = p_h and rnd_h
    emax = 0x3F if p_h else 0xFF
    bias2 = 62 if p_h else 254
    kgrid = 26 if p_h else (39 if p_f else 34)
    ep = ca + cb - bias2
    g0 = ep - kgrid
    bfz = ca == 0 or cb == 0
    bfi = (not bfz) and (ca == emax or cb == emax)
    d64 = sx(dsum, 48) & ((1 << 64) - 1)
    word = (k >> 1) if hout else k
    zero = int(k == 0 and (hout or not p_h))
    fl = (int(bfz) | int(bfi) << 1 | int(p_h) << 2 | int(hout) << 3 | int(hout and (k & 1)) << 4 | word << 5 |
          zero << 7)
    return {0: d64 & M32, 1: d64 >> 32, 2: g0 & M32, 3: ep & M32, 4: c & M32, 13: fl}


def cases(n, rng):
    for _ in range(n):
        prec = rng.choice([1, 3, 2, 2])
        p_h = prec == 2
        rnd_h = rng.randrange(2) if p_h else 0
        emax = 0x3F if p_h else 0xFF
        bias = 31 if p_h else 127
        kgrid = 26 if p_h else (39 if prec == 1 else 34)
        kind = rng.randrange(10)
        ca = rng.choice([0, 1, emax, emax - 1] + [rng.randrange(1, emax)] * 6)
        cb = rng.choice([0, 1, emax, emax - 1] + [rng.randrange(1, emax)] * 6)
        ep = ca + cb - 2 * bias
        g0 = ep - kgrid
        # D: random magnitudes, zero, or small
        dbits = rng.choice([0, 1, 4, 12, 20, 30, 40, 46, 47])
        dsum = rng.randrange(-(1 << dbits), 1 << dbits) if dbits else 0
        # c: exponent around the grid / the rules (ucg = uc - g0 near -2, 23, 46, 70; uc - ep near 30)
        if kind < 6:
            target = rng.choice([g0 - 3, g0 - 2, g0 - 1, g0, g0 + 1, g0 + 22, g0 + 23, g0 + 24, g0 + 45, g0 + 46,
                                 g0 + 47, g0 + 68, g0 + 69, g0 + 70, g0 + 71, ep + 29, ep + 30, ep + 31,
                                 g0 + rng.randrange(-30, 90)])
            ec = target + 127
            ec = min(254, max(1, ec))
        elif kind == 6:
            ec = 0
        elif kind == 7:
            ec = 255
        else:
            ec = rng.randrange(0, 256)
        man = rng.choice([0, 0x7FFFFF, 1, 0x400000, rng.randrange(1 << 23)])
        c = (rng.randrange(2) << 31) | (ec << 23) | man
        yield prec, rnd_h, dsum & ((1 << 48) - 1), ca, cb, c


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=200000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--stim", help="write the jobs for tb_ux (kind job regs... nout outs flags)")
    a = ap.parse_args()
    g = ucode.build()
    rom = g.a.resolve()
    sim = Sim(rom)
    rng = random.Random(a.seed)
    bad = 0
    clocks = 0
    stim = open(a.stim, "w", encoding="utf-8") if a.stim else None
    for i, (prec, rnd_h, dsum, ca, cb, c) in enumerate(cases(a.n, rng)):
        want = mrnd(prec, rnd_h, dsum, ca, cb, c)
        hout = prec == 2 and rnd_h
        k = rng.randrange(4 if prec == 2 else 2)
        for r, v in regs(prec, rnd_h, dsum, ca, cb, c, k).items():
            sim.R[r] = v
        zw = rng.randrange(1 << 16) << 16             # the MSB half of the word (an odd half output)
        sim.R[ucode.MR_ZW] = zw
        zm0 = [rng.randrange(1 << 32) for _ in range(4)]
        sim.ZM = list(zm0)
        fm0 = sim.FM
        before = list(sim.R[0:20])
        clocks += sim.run(KIND_MRND, KIND_MRND)
        # the expected ZM: the element's word (or half), words 2 / 3 zeroed on the first element of f / g / half out
        word = (k >> 1) if hout else k
        exp = list(zm0)
        exp[word] = ((zw | want) if (k & 1) else (want << 16)) if hout else want
        if k == 0 and (hout or prec != 2):
            exp[2] = exp[3] = 0
        if stim:
            out = (exp[0] << 96) | (exp[1] << 64) | (exp[2] << 32) | exp[3]
            stim.write(f"{KIND_MRND} {KIND_MRND:08x} " + " ".join(f"{v:08x}" for v in before) +
                       f" 1 {out:032x} {fm0:x}\n")
        if sim.ZM != exp or sim.FM != fm0:
            bad += 1
            if bad <= 10:
                print(f"MISMATCH prec {prec} rnd {rnd_h} k {k} dsum {sx(dsum, 48)} ca {ca} cb {cb} c {c:08x}: "
                      f"ucode {' '.join(f'{w:08x}' for w in sim.ZM)} want {' '.join(f'{w:08x}' for w in exp)} "
                      f"(z {want:08x})")
    print(f"{a.n} cases, {bad} mismatches, {clocks / max(1, a.n):.1f} clocks per job, ROM {len(rom)} words")
    if stim:
        stim.close()
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
