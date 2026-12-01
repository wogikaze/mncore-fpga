#!/usr/bin/env python3
"""WP44: show on the board that HASH_MEM finds a changed value (M3 with HASH = 1, design 0x07).

usage: python mncore/fpga/top_m3/hash_check.py [--port COM6] [--program PATH] [--log FILE]

1. The device: HASH_MEM of ranges of several spaces equals the host's CRC-64 of the same range read with
   RD_MEM; one long word changed with WR_MEM (one byte of it) changes the hash of its range, the other
   ranges keep theirs.
2. A program: a pass-b program of the M2 set (default research/experiments/isa-analyst/progs/b_base.vsm) with
   one d set added in front of the 64-PE probe (one long word of LM0 of PE m5p2, inside the probe's range).
   With the hashes (the official dump and the zero-rule Rust run as the expected values) exactly that range
   matches neither and is read; the records are those of the full read (--full-read, run right after), and
   the classification (hwcheck.compare) differs from the unchanged program's pass b by that one long word.
The board must be locked first (contract 06 section 9).
"""
from __future__ import annotations

import argparse
import importlib.util
import random
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("hwrun_m3", HERE / "hwrun.py")
m3 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m3)
hv = m3.hv
mnhost, regress, hwcheck = hv.mnhost, hv.regress, hv.hwcheck

EXTRA = "d set $lm0n0c0b0m5p2 1 DEADBEEFCAFEF00D"      # LM0 long word 0 of PE n0c0b0m5p2


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", default="auto")
    ap.add_argument("--baud", type=int, default=2000000)
    ap.add_argument("--program", default="research/experiments/isa-analyst/progs/b_base.vsm")
    ap.add_argument("--log", help="also append the console lines to this file")
    ap.add_argument("--no-lock-check", action="store_true")
    a = ap.parse_args(argv)
    logf = open(a.log, "a", encoding="utf-8") if a.log else None

    def log(s=""):
        print(s, flush=True)
        if logf:
            logf.write(s + "\n")
            logf.flush()

    if not a.no_lock_check and not hv.LOCK.exists():
        raise SystemExit(f"take the board lock first: {hv.LOCK}")
    dev = mnhost.Device(mnhost.Link.open(a.port, 1000000, timeout=0.2))
    inf = dev.info()
    if inf.design_id != 0x07 or not inf.has_hash:
        raise SystemExit(f"needs M3 with HASH_MEM (design 0x{inf.design_id:02x}, capabilities 0x{inf.caps:x})")
    if a.baud != 1000000:
        dev.set_baud(a.baud)
    log(f"# hash_check {time.strftime('%Y-%m-%d %H:%M:%S')}: design 0x{inf.design_id:02x}, capabilities "
        f"0x{inf.caps:x}, INFO {inf.pbuf} B pbuf")
    fails = 0

    # ---------------------------------------------------------------- 1. the device
    dev.reset()
    rng = random.Random(44)
    S = mnhost.SPACES
    ranges = [(S["LM0"], mnhost.loc_code(m=0, p=0), 0, 2048), (S["LM1"], mnhost.loc_code(m=15, p=3), 100, 700),
              (S["GRF0"], mnhost.loc_code(m=7, p=1), 0, 256), (S["T"], mnhost.loc_code(m=3, p=2), 0, 8),
              (S["L1BM"], 0, 0, 1024), (S["L2BM"], 0, 5, 300), (S["DRAM"], 0, 4096, 2048)]
    for sp, lc, a0, n in ranges:
        dev.write(sp, lc, a0, [rng.getrandbits(64) for _ in range(n)], window=4096)
    for sp, lc, a0, n in ranges:
        hs = dev.hash(sp, lc, a0, n, window=4096)
        vals = dev.read(sp, lc, a0, n, window=4096)
        step = inf.pbuf // 8
        ok = hs == [mnhost.words_hash(vals[i:i + step]) for i in range(0, n, step)]
        fails += not ok
        log(f"HASH_MEM {mnhost.SPACE_BY_ID[sp]:4s} loc 0x{lc:03x} {a0:5d}+{n:<5d}: {len(hs)} hashes, "
            f"{'= the CRC-64 of RD_MEM' if ok else 'DIFFERENT from RD_MEM'}")
    sp, lc, a0, n = ranges[0]
    before = dev.hash(sp, lc, a0, n, window=4096)
    w = dev.read(sp, lc, 1000, 1)[0]
    dev.write(sp, lc, 1000, [w ^ 0x0100], mask=0x02)                 # one bit of byte 1 of long word 1000
    after = dev.hash(sp, lc, a0, n, window=4096)
    changed = [i for i, (x, y) in enumerate(zip(before, after)) if x != y]
    ok = changed == [1000 // (inf.pbuf // 8)]
    fails += not ok
    log(f"one bit of LM0 n0c0b0m0p0 long word 1000 changed: the hashes of pieces {changed} changed "
        f"({'only the piece of that word' if ok else 'UNEXPECTED'})")

    # ---------------------------------------------------------------- 2. a program
    n_mab, lm_lw = inf.topo[3], inf.space_depth[S["LM0"]]
    regress.configure_vpe(n_mab, lm_lw.bit_length() - 1, 1)
    tag = m3.rtl_tag(1, 1, 1, 1, 0)
    cfg = {"n_mab": n_mab, "lm_aw": lm_lw.bit_length() - 1, "units": 1, "topo": list(inf.topo),
           "depth": mnhost.space_depths(mnhost.SpaceMap(inf)), "max_n": inf.pbuf // 8, "replica": False,
           "tag": tag}
    job = hwcheck.job_dir(a.program)
    text = (job / "official.asm").read_text(encoding="utf-8")
    probe0 = regress.probe_text().splitlines()[0]
    lines = text.splitlines()
    k = max(i for i, ln in enumerate(lines) if ln.strip() == probe0)
    changed_text = "\n".join(lines[:k] + [EXTRA] + lines[k:]) + "\n"
    srcs = hwcheck._sources(job, False)
    topo = mnhost.Topology(inf.topo)
    results = {}
    for name, t in (("unchanged", text), ("changed", changed_text)):
        prog = mnhost.parse_asm(t)
        for mode in ("hash", "full read"):
            plan = mnhost.plan_reads(prog, topo, cfg["depth"], srcs, cfg["max_n"]) if mode == "hash" else None
            t0 = time.monotonic()
            r = mnhost.execute_program(dev, prog, topo, run_timeout=600.0, window=4096, plan=plan)
            dt = time.monotonic() - t0
            res = hwcheck.compare(job, a.program, hv.new_res(a.program, {}), r.records, False)
            results[(name, mode)] = (r.records, res)
            h = r.stats.get("hash")
            hx = (f"; {h['cmds']} HASH_MEM of {h['words']} long words, {h['miss']} matched neither (official / "
                  f"rust), {r.stats['read_words']} long words read" if isinstance(h, dict) else
                  f"; {r.stats['read_words']} long words read")
            log(f"{name:9s} {mode:9s}: {res['cls']:12s} {res['detail']}  ({dt:.1f} s{hx})")
    same = all(results[(n, "hash")][0] == results[(n, "full read")][0] for n in ("unchanged", "changed"))
    diff = [k for k in results[("changed", "full read")][0]
            if results[("changed", "full read")][0][k] != results[("unchanged", "full read")][0].get(k)]
    ok = (same and results[("unchanged", "hash")][1]["cls"] == "pass b" and
          results[("changed", "hash")][1]["cls"] == "mismatch" and diff == [("LM0", "n0c0b0m5p2", 0)])
    fails += not ok
    log(f"the records of the hashes = the full read: {same}; the changed program differs in {diff}; "
        f"{'OK' if ok else 'UNEXPECTED'}")
    if a.baud != 1000000:
        dev.set_baud(1000000)
    log(f"# {'PASS' if fails == 0 else f'FAIL ({fails})'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
