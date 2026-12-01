#!/usr/bin/env python3
"""Check the microcode of mn_ux on the ISA simulator against the unit vectors (WP39).

  python mncore/rtl/fpu/ux/test_ucode.py [mau] [fp] [fpalu] [bfn] [--max N] [--fixed] [--only name]

mau: every mau vector row as one MAU slot; fp: every fp row (but cvt_f2h, the ALU's r rounding) as lane
0 of an fma slot (the vectors give the constants of mul / add / passa as operands) plus the boundary rows
of mncore/sim/tb/fpu_fp/probe; fpalu / bfn: the FP ALU and block-float rows. Vectors from
mncore/sim/vectors/<unit> when generated, else vectors_fixed. Prints the clocks per job.
"""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "mncore" / "sim" / "tb" / "fpu_tools"))
import ucode  # noqa: E402
from ux import Sim, M32  # noqa: E402
from vecio import VecFile  # noqa: E402

KIND_MAU, KIND_FPALU, KIND_BFN, KIND_IMMS, KIND_IMMU, KIND_RRN = 0, 1, 2, 3, 4, 5


def words(v128):
    return [(v128 >> (96 - 32 * i)) & M32 for i in range(4)]


def mau_job(dmode, rnd, pa, zc, nomul, sa, sb, sc, ea, eb, ec):
    return (KIND_MAU | dmode << 3 | rnd << 5 | pa << 6 | zc << 7 | nomul << 8 | sa << 9 | sb << 10 |
            sc << 11 | ea << 12 | eb << 13 | ec << 14)


class Engine:
    def __init__(self, stim=None):
        g = ucode.build()
        self.rom = g.a.resolve()
        self.g = g
        self.sim = Sim(self.rom)
        self.stim = stim            # file: one line per job for the RTL testbench (tb_ux)

    def record(self, kind, job, regs, outs, flags):
        if self.stim is not None:
            self.stim.write(f"{kind} {job:08x} " + " ".join(f"{r:08x}" for r in regs) +
                            f" {len(outs)} " + " ".join(f"{o:032x}" for o in outs) + f" {flags:x}" + "\n")

    def mau(self, job, a, b, c):
        s = self.sim
        for i, w in enumerate(words(a)):
            s.R[8 + i] = w
        for i, w in enumerate(words(b)):
            s.R[12 + i] = w
        for i, w in enumerate(words(c)):
            s.R[16 + i] = w
        regs = list(s.R[0:20])
        n = s.run(job, KIND_MAU)
        z = 0
        for w in s.ZM:
            z = (z << 32) | w
        self.record(KIND_MAU, job, regs, [z], s.FM)
        return z, s.FM, n

    def bfn(self, job, xs):
        s = self.sim
        for p, x in enumerate(xs):
            for i, w in enumerate(words(x)):
                s.R[4 * p + i] = w
        out = []

        def take(sim):
            z = 0
            for w in sim.ZA:
                z = (z << 32) | w
            out.append(z)
        regs = list(s.R[0:20])
        n = s.run(job, KIND_BFN, on_yield=take)
        self.record(KIND_BFN, job, regs, out, s.FA)
        return out, n

    def rrn(self, job, xs):
        """an L1BM reduction item: xs = the 16 inputs (128 bits each: the MSB long word, then the LSB one);
        the result long word is za[63:0]"""
        s = self.sim
        xs = list(xs) + [0] * (16 - len(xs))
        m64 = (1 << 64) - 1
        s.ext = lambda i: (xs[i & 15] & m64) if (i >> 4) & 1 else (xs[i & 15] >> 64) & m64
        n = s.run(job, KIND_RRN)
        s.ext = None
        res = (s.ZA[2] << 32) | s.ZA[3]
        if self.stim is not None:
            self.stim.write(f"{KIND_RRN} {job:08x} " + " ".join(f"{x:032x}" for x in xs) + f" 1 {res:032x} 0\n")
        return res, n

    def imm(self, kind, payload):
        s = self.sim
        regs = list(s.R[0:20])
        n = s.run(payload, kind)
        z = 0
        for w in s.ZA:
            z = (z << 32) | w
        self.record(kind, payload, regs, [z], s.FA)
        return z, s.FA, n

    def fpalu(self, job, x, y):
        s = self.sim
        for i, w in enumerate(words(x)):
            s.R[0 + i] = w
        for i, w in enumerate(words(y)):
            s.R[4 + i] = w
        keep = list(s.R[8:20])
        regs = list(s.R[0:20])
        n = s.run(job, KIND_FPALU)
        assert s.R[8:20] == keep, "FP ALU job changed R8..R19"
        z = 0
        for w in s.ZA:
            z = (z << 32) | w
        self.record(KIND_FPALU, job, regs, [z], s.FA)
        return z, s.FA, n


def f2h(x):
    """the ALU `r` option on one single (official r_round; mn_alu_rnd)"""
    s = (x >> 31) & 1
    e = (x >> 23) & 0xFF
    m = x & 0x7FFFFF
    k = m >> 14
    rem = m & 0x3FFF
    if rem > 0x2000 or (rem == 0x2000 and k & 1):
        k += 1
    carry = k >> 9
    eh = min(max(e - 96 + carry, 0), 63)
    return (s << 15) | (eh << 9) | (k & 0x1FF)


def rnd_bus(v128):
    """mn_alu_rnd: four singles -> four halves in the MSB long word, LSB long word 0"""
    h = 0
    for w in words(v128):
        h = (h << 16) | f2h(w)
    return h << 64


def fpalu_job(dmode, aluop, uns, iselb):
    return KIND_FPALU | dmode << 3 | aluop << 5 | uns << 10 | iselb << 11


def test_fpalu(eng, d, maxrows, only):
    """the fpalu (FP ALU) or alu (integer ALU) vectors as ALU jobs; imm / immu as imm jobs"""
    bad = tot = 0
    for p in sorted(d.glob("*.vec")):
        if (only and only not in p.name) or "bf" in p.name:
            continue
        f = VecFile(p)
        if f.get("op") in ("imm", "immu"):
            kind = KIND_IMMU if f.get("op") == "immu" else KIND_IMMS
            nb = 0
            rows = f.rows[:maxrows] if maxrows else f.rows
            for i, (inp, outp) in enumerate(rows):
                z, fa, n = eng.imm(kind, inp[0])
                tot += 1
                if z != ((outp[0] << 64) | outp[1]) or fa != outp[2]:
                    bad += 1
                    nb += 1
                    if nb <= 3:
                        print(f"  MISMATCH {p.name} row {i + 2}: {inp[0]:08x} got {z:032x} {fa:x}")
            print(f"{p.name:16s} rows {len(rows):6d} bad {nb:5d}")
            continue
        dm = int(f.get("dmode", "00"), 2)
        aluop = int(f.get("aluop"), 2)
        uns = int(f.get("is_unsigned", "0"))
        iselb = int(f.get("iselb", "000"), 2)
        job = fpalu_job(dm, aluop, uns, iselb)
        nb = 0
        clk = []
        rows = f.rows[:maxrows] if maxrows else f.rows
        for i, (inp, outp) in enumerate(rows):
            ra, rb, xhi, xlo, yhi, ylo = inp
            zhi, zlo, fl = outp
            x = (xhi << 64) | xlo
            y = (yhi << 64) | ylo
            if ra:
                x = rnd_bus(x)
            if rb:
                y = rnd_bus(y)
            z, fa, n = eng.fpalu(job, x, y)
            clk.append(n)
            tot += 1
            if z != ((zhi << 64) | zlo) or fa != fl:
                bad += 1
                nb += 1
                if nb <= 3:
                    print(f"  MISMATCH {p.name} row {i + 2}: {' '.join(f'{v:x}' for v in inp)} | got {z:032x} "
                          f"{fa:x} want {zhi:016x}{zlo:016x} {fl:x}")
        print(f"{p.name:16s} rows {len(rows):6d} bad {nb:5d}  clocks avg {sum(clk) / max(1, len(clk)):.1f} "
              f"max {max(clk, default=0)}")
    return tot, bad


def bfn_job(dmode, aluop, iselb):
    return KIND_BFN | dmode << 3 | aluop << 5 | iselb << 11


def test_bfn(eng, d, maxrows, only):
    bad = tot = 0
    for p in sorted(d.glob("*.vec")):
        if "bf" not in p.name or (only and only not in p.name):
            continue
        f = VecFile(p)
        dm = int(f.get("dmode"), 2)
        aluop = int(f.get("aluop"), 2)
        iselb = int(f.get("iselb", "000"), 2)
        job = bfn_job(dm, aluop, iselb)
        nb = 0
        clk = []
        rows = f.rows[:maxrows] if maxrows else f.rows
        for i, (inp, outp) in enumerate(rows):
            ra = inp[0]
            xs = [(inp[1 + 2 * k] << 64) | inp[2 + 2 * k] for k in range(4)]
            if ra:
                xs = [rnd_bus(x) for x in xs]
            want = [(outp[2 * k] << 64) | outp[2 * k + 1] for k in range(4)]
            got, n = eng.bfn(job, xs)
            clk.append(n)
            tot += 1
            if got != want or any(outp[8:]):
                bad += 1
                nb += 1
                if nb <= 3:
                    print(f"  MISMATCH {p.name} row {i + 2}: in {' '.join(f'{v:032x}' for v in xs)}")
                    print(f"     got  {' '.join(f'{v:032x}' for v in got)}")
                    print(f"     want {' '.join(f'{v:032x}' for v in want)}")
        print(f"{p.name:16s} rows {len(rows):6d} bad {nb:5d}  clocks avg {sum(clk) / max(1, len(clk)):.1f} "
              f"max {max(clk, default=0)}")
    return tot, bad


RRN_OPS = {"fadd": 0, "max": 1, "min": 2, "iadd": 3, "band": 4, "and": 5, "bor": 6, "or": 7}
RRN_FMT = {"d": 0, "l": 0, "f": 1, "i": 1, "h": 2, "s": 2}


def rrn_job(op, fmt, oh, two, nin_m1, zgrp=0, xt=0, rn=0, kk=0):
    return (op | fmt << 3 | oh << 5 | two << 6 | nin_m1 << 7 | zgrp << 11 | xt << 15 | rn << 16 |
            kk << 17)


def test_rrn(eng, d, maxrows, only):
    """the rrn vectors (configuration as mncore/sim/tb/l1bm/gen_rrn_manifest.py) as L1BM reduction items: the
    rows of a file fill the lanes of the items (1 lane of 64 bits, 2 of 32, 4 of 16; the L1BM hfadd: the 4
    halves of the inputs' MSB long word, extended and rounded to half), in the long word k of the inputs
    (plain layout; the other long word random); every lane must give its row's result. The two-stage files
    also with zgrp: a random set of groups skipped (their inputs garbage) must equal those inputs zero."""
    import random
    rng = random.Random(39)
    bad = tot = 0
    for p in sorted(d.glob("*.vec")):
        if only and only not in p.name:
            continue
        f = VecFile(p)
        name = p.stem
        rrn = f.get("rrn")
        prec, opn = rrn[0], rrn[1:]
        nin = int(f.get("inputs"))
        fmt, oh, xt, rn = RRN_FMT[prec], 0, 0, 0
        l1 = name.startswith("l1bmr")
        both = prec == "h" and opn == "fadd" and l1
        if both:
            fmt, oh, xt, rn = 1, 1, 1, 1          # L1BM hfadd: halves extended, single fadd, rounded to half
        two = 1 if (l1 and not name.startswith("l1bmr4")) else 0
        lw = 16 if both else (64, 32, 16)[RRN_FMT[prec]]     # bits of a lane
        nl = 64 // lw
        nb = 0
        clk = []
        rows = f.rows[:maxrows] if maxrows else f.rows
        for c0 in range(0, len(rows), nl):
            chunk = rows[c0:c0 + nl]
            chunk = chunk + [chunk[0]] * (nl - len(chunk))
            kk = 0 if both else rng.randrange(2)
            job = rrn_job(RRN_OPS[opn], fmt, oh, two, 3 if two else nin - 1, xt=xt, rn=rn, kk=kk)
            xs = []
            for i in range(nin):
                w = 0
                for (inp, _) in chunk:
                    w = (w << lw) | (inp[i] & ((1 << lw) - 1))
                g = rng.getrandbits(64)
                xs.append((g << 64) | w if kk else (w << 64) | g)
            want = 0
            for (_, outp) in chunk:
                want = (want << lw) | (outp[0] & ((1 << lw) - 1))
            got, n = eng.rrn(job, xs)
            clk.append(n)
            tot += len(rows[c0:c0 + nl])
            ok = got == want
            if ok and two:
                m = rng.randrange(1, 16)
                xz = [0 if (m >> (k // 4)) & 1 else x for k, x in enumerate(xs)]
                xg = [rng.getrandbits(128) if (m >> (k // 4)) & 1 else x for k, x in enumerate(xs)]
                r0, _ = eng.rrn(job, xz)
                r1, _ = eng.rrn(job | m << 11, xg)
                tot += 1
                if r0 != r1:
                    ok = False
                    print(f"  ZGRP {p.name} rows {c0 + 2}.. m {m:x}: {r1:016x} vs {r0:016x}")
            if not ok:
                bad += 1
                nb += 1
                if nb <= 3:
                    print(f"  MISMATCH {p.name} rows {c0 + 2}..{c0 + 1 + nl}: got {got:016x} want {want:016x}")
        print(f"{p.name:22s} rows {len(rows):6d} bad {nb:5d}  clocks per item avg {sum(clk) / max(1, len(clk)):.1f} "
              f"max {max(clk, default=0)} ({nl} lanes)")
    return tot, bad


def vec_dir(unit, fixed):
    full = ROOT / "mncore" / "sim" / "vectors" / unit
    if not fixed and full.is_dir() and any(full.glob("*.vec")):
        return full
    return ROOT / "mncore" / "sim" / "vectors_fixed" / unit


def test_mau(eng, d, maxrows, only):
    bad = tot = 0
    clocks = defaultdict(list)
    for p in sorted(d.glob("*.vec")):
        if only and only not in p.name:
            continue
        f = VecFile(p)
        dm = int(f.get("dmode"), 2)
        rnd, pa, zc, side = (int(f.get(k)) for k in ("round_out", "passa", "zeroc", "mdw_side"))
        nb = 0
        for i, (inp, outp) in enumerate(f.rows[:maxrows] if maxrows else f.rows):
            pe, sa, sb, sc, ea, eb, ec, ahi, alo, bhi, blo, chi, clo = inp
            zhi, zlo, fl = outp
            nomul = int(dm == 0 and not pa and side != ((pe >> 1) & 1))
            job = mau_job(dm, rnd, pa, zc, nomul, sa, sb, sc, ea, eb, ec)
            z, fm, n = eng.mau(job, (ahi << 64) | alo, (bhi << 64) | blo, (chi << 64) | clo)
            clocks[f.get("op")].append(n)
            tot += 1
            if z != ((zhi << 64) | zlo) or fm != fl:
                bad += 1
                nb += 1
                if nb <= 3:
                    print(f"  MISMATCH {p.name} row {i + 2}: {' '.join(f'{x:x}' for x in inp)} | got {z:032x} "
                          f"{fm:x} want {zhi:016x}{zlo:016x} {fl:x}")
        print(f"{p.name:16s} rows {len(f.rows) if not maxrows else min(maxrows, len(f.rows)):6d} bad {nb:5d}  "
              f"clocks avg {sum(clocks[f.get('op')]) / max(1, len(clocks[f.get('op')])):.1f} "
              f"max {max(clocks[f.get('op')], default=0)}")
    return tot, bad


FP_PREC = {"d": (0, 0), "dr": (0, 1), "f": (1, 0), "fr": (1, 1), "h": (2, 0), "hr": (2, 1)}


def test_fp(eng, dirs, maxrows, only):
    bad = tot = 0
    for d in dirs:
        for p in sorted(d.glob("*.vec")):
            if p.name.startswith("cvt_f2h") or (only and only not in p.name):
                continue
            f = VecFile(p)
            op = f.get("op")                  # e.g. fma_dr
            prec = op.split("_", 1)[1]
            dm, rnd = FP_PREC[prec]
            fab = int(f.get("fmt_ab"))
            fc = int(f.get("fmt_c"))
            fz = int(f.get("fmt_z"))
            job = mau_job(dm, rnd, 0, 0, 0, 0, 0, 0, 0, 0, 0)
            nb = 0
            rows = f.rows[:maxrows] if maxrows else f.rows
            for i, (inp, outp) in enumerate(rows):
                a, b, c = inp
                want = outp[0]
                z, fm, n = eng.mau(job, a << (128 - fab), b << (128 - fab), c << (128 - fc))
                got = z >> (128 - fz)
                tot += 1
                if got != want:
                    bad += 1
                    nb += 1
                    if nb <= 3:
                        print(f"  MISMATCH {d.name}/{p.name} row {i + 2}: a={a:x} b={b:x} c={c:x} got {got:x} "
                              f"want {want:x}")
            print(f"{d.name}/{p.name:14s} rows {len(rows):6d} bad {nb:5d}")
    return tot, bad


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("what", nargs="*", default=["mau", "fp"])
    ap.add_argument("--max", type=int, default=0, help="rows per file (0: all)")
    ap.add_argument("--fixed", action="store_true", help="vectors_fixed only")
    ap.add_argument("--only")
    ap.add_argument("--stim", help="also write the jobs and their results for the RTL testbench (tb_ux)")
    a = ap.parse_args(argv)
    stim = open(a.stim, "w", encoding="ascii", newline="\n") if a.stim else None
    eng = Engine(stim)
    print(f"microcode: {len(eng.rom)} words")
    tot = bad = 0
    if "mau" in a.what:
        t, b = test_mau(eng, vec_dir("mau", a.fixed), a.max, a.only)
        tot += t
        bad += b
    if "fpalu" in a.what:
        t, b = test_fpalu(eng, vec_dir("fpalu", a.fixed), a.max, a.only)
        tot += t
        bad += b
    if "alu" in a.what:
        t, b = test_fpalu(eng, vec_dir("alu", a.fixed), a.max, a.only)
        tot += t
        bad += b
    if "rrn" in a.what:
        t, b = test_rrn(eng, vec_dir("rrn", a.fixed), a.max, a.only)
        tot += t
        bad += b
    if "bfn" in a.what:
        t, b = test_bfn(eng, vec_dir("fpalu", a.fixed), a.max, a.only)
        tot += t
        bad += b
    if "fp" in a.what:
        t, b = test_fp(eng, [vec_dir("fp", a.fixed), ROOT / "mncore" / "sim" / "tb" / "fpu_fp" / "probe"],
                       a.max, a.only)
        tot += t
        bad += b
    if stim is not None:
        stim.close()
    print(f"{'PASS' if bad == 0 else 'FAIL'}: {tot} rows, {bad} mismatches")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
