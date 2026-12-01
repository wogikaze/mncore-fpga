#!/usr/bin/env python3
"""WP45: a corpus program up to a word on the RTL and on the reduced-topology Rust simulator, compared.

usage: python mncore/sim/regress/prefix.py <corpus path> [--stop N] [--sim auto|verilator|iverilog] [--keep]
           [-- <run.py configuration arguments, e.g. --vpe 16 --define TB_UX=3 --define TB_L2SD=1 --define TB_L1AW=11>]

For a program the RTL cannot finish (e.g. mnist_train_step on a core without the matrix: E_UNSUPPORTED at its
first matrix word), this checks the part before the stop: the RTL runs the entries 0 .. N-1 of the official
assembly (official.asm of the configuration's cache, the same script steps as run.py: windows of the instruction
memory, d set / r lines before word N), then the configuration's probe reads the state; topo_dump runs the same
program with --stop-word N (the words 0 .. N-1, then the probe). The records of the implemented units are compared
like run.py's (keep_records). N defaults to the word where the RTL stops when it runs the whole program (one run of
the whole program first, unless --stop is given). The official emulator only gives the state at the end of a
program, so it is not a reference here.
--fill SEED: before the program, both runs write random singles (|x| in [1/16, 4)) into DRAM n0 at --fill-regions
(default: the inputs of mnist_train_step: 0 + 16,384 (input, the part of L2B 0), 40,000 + 64 (target), 48,000 + 2,048
(fc1_weight), 56,000, 64,000, 72,000 + 64 (fc1_bias, fc2_weight, fc2_bias)), as `r` lines (DRAM data): programs
without data (the benchmark has none) then move non-zero values.
Exit 0 when the RTL and the reduced Rust agree on every record (and N > 0), else 1.
"""
from __future__ import annotations

import argparse
import os
import random
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run as rg  # noqa: E402
import simexec  # noqa: E402


def rtl_run(sim, entries, events, job: Path, tag: str, timeout: int):
    """The RTL on the entries with the events (positions <= len(entries)): (stops, records, output)."""
    script, runs, gets = rg.make_script(entries, events)
    scr = job / f"prefix{tag}.scr"
    scr.write_text(script, encoding="utf-8", newline="\n")
    rc, out, _ = simexec.simulate(sim, scr, ["+quiet"] + ([f"+maxclk={rg.MAXCLK}"] if rg.MAXCLK else []), timeout)
    reads, stops = {}, []
    for line in out.splitlines():
        p = line.split()
        if not p:
            continue
        if p[0] == "D":
            reads[(int(p[1], 16), int(p[2], 16), int(p[3], 16))] = int(p[4], 16)
        elif p[0] == "S":
            stops.append((p[1:], runs[len(stops)] if len(stops) < len(runs) else None))
    return stops, rg.rtl_records(gets, reads), out


MNIST_INPUTS = "0+16384,40000+64,48000+2048,56000+64,64000+64,72000+64"


def fill_lines(seed: int, regions: str) -> list:
    """`r` lines (DRAM data of group 0, contract 06 section 2: r <group> <addr hex> <count hex> <long words>) of
    random singles (two per long word, |x| in [1/16, 4)), 64 long words a line."""
    rnd = random.Random(seed)
    out = []
    for item in regions.split(","):
        base, n = (int(x) for x in item.split("+"))
        for a in range(base, base + n, 64):
            vals = []
            for _ in range(min(64, base + n - a)):
                w = 0
                for _ in range(2):
                    w = (w << 32) | (rnd.getrandbits(1) << 31) | (rnd.randint(123, 128) << 23) | rnd.getrandbits(23)
                vals.append(f"{w:016x}")
            out.append(f"r 0 {a:x} {len(vals):x} " + "".join(vals))
    return out


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    cfg_args = []
    if "--" in argv:
        cfg_args = argv[argv.index("--") + 1:]
        argv = argv[:argv.index("--")]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", help="corpus path, e.g. viz/core/benchmarks/mnist_train_step.vsm")
    ap.add_argument("--stop", type=int, help="the word to stop at (default: where the RTL stops)")
    ap.add_argument("--sim", default="auto")
    ap.add_argument("--timeout", type=int, default=3600)
    ap.add_argument("--fill", type=int, help="seed of the random DRAM data written before the program")
    ap.add_argument("--fill-regions", default=MNIST_INPUTS, help="DRAM n0 regions of --fill: base+count,...")
    a = ap.parse_args(argv)
    cfg = rg.parser().parse_args(cfg_args)
    rg.setup(cfg)

    def log(s):
        print(s, flush=True)

    job = rg.BUILD / rg.prog_name(a.path)
    if rg.gl.read_status(job) != "ok":
        raise SystemExit(f"no cached official run in {job} (run.py {' '.join(rg.cache_args(cfg))} --official-only "
                         f"--only {a.path})")
    entries, events, _ = rg.parse_official_asm((job / "official.asm").read_text(encoding="utf-8"))
    fill = fill_lines(a.fill, a.fill_regions) if a.fill is not None else []
    if fill:
        events = [(0, rg.RLine(t)) for t in fill] + events
        log(f"[prefix] --fill {a.fill}: {len(fill)} r lines of random singles into DRAM n0 ({a.fill_regions})")
    backend = simexec.choose(a.sim, log)
    sim = rg.compile_sim(log, cfg.define, backend)
    ftag = "".join(f"_{d.replace('=', '')}" for d in cfg.define)
    n = a.stop
    if n is None:
        t = time.time()
        stops, _, _ = rtl_run(sim, entries, events, job, ftag + "_full", a.timeout)
        n = None
        for st, (first, cnt, base) in stops:
            reason, info, pc = (int(x, 16) for x in st[:3])
            if reason != 0:
                n = base + pc
                what = rg.classify_stop(reason, info, entries[n] if n < len(entries) else None)
                log(f"[prefix] the whole program on the RTL stops at word {n}: {what[0]} {what[1]} "
                    f"({time.time() - t:.0f} s)")
                break
        if n is None:
            log(f"[prefix] the whole program on the RTL runs to its end ({len(entries)} words): nothing to cut")
            n = len(entries)
    # the events before word n, and the probe (the d gets at the end of the program) moved to word n
    ev = [(pos, d) for pos, d in events if pos <= n and pos < len(entries)] + \
         [(n, d) for pos, d in events if pos == len(entries)]
    t = time.time()
    stops, rtl, out = rtl_run(sim, entries[:n], ev, job, ftag + f"_w{n}", a.timeout)
    bad_stop = [st for st, _ in stops if st[0] != "0"]
    log(f"[prefix] RTL: words 0 .. {n - 1}, {sum(int(st[3], 16) for st, _ in stops)} steps, "
        f"{sum(int(st[5]) for st, _ in stops if len(st) > 5)} clocks, stops {'OK' if not bad_stop else bad_stop} "
        f"({time.time() - t:.0f} s)")
    errs = [ln for ln in out.splitlines() if ln.startswith(("ERR", "DERR")) or ": ERROR" in ln]
    for e in errs[:10]:
        log(f"[prefix] RTL: {e}")
    prog = rg.load_prog(a.path)
    t = time.time()
    src = "".join(x + "\n" for x in fill) + prog.rust_source()
    r = subprocess.run([str(rg.TOPO_DUMP), "--topology", rg.TOPO_M2, "--stop-word", str(n), "-"],
                       input=src.encode("utf-8"), capture_output=True, timeout=a.timeout,
                       env=dict(os.environ, RAYON_NUM_THREADS="1"))
    err = r.stderr.decode("utf-8", "replace").strip()
    log(f"[prefix] reduced Rust ({rg.TOPO_M2}) --stop-word {n}: exit {r.returncode} {err.splitlines()[-1:]} "
        f"({time.time() - t:.0f} s)")
    body = r.stdout.decode("utf-8").replace("\r\n", "\n")
    sfx = f"_w{n}" + (f"_fill{a.fill}" if fill else "")
    rf = job / f"rust{sfx}.ndmp"
    rf.write_text("# ndmp v1\n# producer: topo_dump --stop-word " + str(n) + " " + rg.TOPO_M2 + "\n" + body,
                  encoding="utf-8", newline="\n")
    rust, _ = rg.ndmp.read(str(rf))
    ka, kb = rg.keep_records(rust), rg.keep_records(rtl)
    mism, only_r, only_t = rg.diff(ka, kb)
    rg.ndmp.write(str(job / f"rtl{ftag}{sfx}.ndmp"), rtl, {"producer": "rtl tb_core (prefix.py)", "src": a.path})
    nz = {}
    for k, v in kb.items():
        if v:
            nz[k[0]] = nz.get(k[0], 0) + 1
    log(f"[prefix] compared {len(ka.keys() & kb.keys())} long words of the implemented units: {len(mism)} differ, "
        f"{len(only_r)} only in the Rust run, {len(only_t)} only in the RTL run; not 0 in the RTL run: "
        + (", ".join(f"{s} {c}" for s, c in sorted(nz.items())) or "none"))
    for k in (mism + only_r + only_t)[:20]:
        log(f"[prefix]   {k[0]} {k[1]} {k[2]:#06x} rust={ka.get(k, 0):016x} rtl={kb.get(k, 0):016x}")
    ok = r.returncode == 0 and not (mism or only_r or only_t) and not bad_stop and not errs and n > 0
    log("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
