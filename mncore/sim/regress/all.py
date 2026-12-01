#!/usr/bin/env python3
"""The corpus regressions of every configuration in one command (WP43).

usage: python mncore/sim/regress/all.py [--quick] [--sim auto|verilator|iverilog] [-j N] [--config NAME,...]
           [--tables DIR] [--compare DIR] [--parallel] [-- <more run.py arguments>]

Runs mncore/sim/regress/run.py --skip-official --skip-rust (the official and Rust results must be cached: run
run.py once without these to make them) for each configuration below and prints a table: programs, pass, wall
seconds (with the build), the sum of the simulation CPU seconds and the longest program. WP42b: first every
configuration checks its cache (run.py --check-cache, at the same time); when results are missing, all.py lists
them with the command that makes them and exits with 3 before any build or simulation. With Verilator the
models of all the configurations are built first, at the same time (each build with a share of the cores);
with --quick / --parallel each run.py builds its own model with a share of the cores.

  pes1    run.py                                       (results.tsv)
  pes4    run.py --pes 4                               (results_mab.tsv)
  mat     run.py --pes 4 --matrix --define TB_MAT=1    (results_mat.tsv)
  m2      run.py --m2                                  (results_m2.tsv)
  m2rep   run.py --m2 --define TB_REPLICA=1            (results_m2_replica.tsv)
  vpe1    run.py --vpe 1 --m2                          (results_vpe1.tsv)
  vpe16   run.py --vpe 16                              (results_vpe16.tsv)
  m3      run.py --vpe 16 --define TB_UX=3             (results_vpe16_ux3.tsv; WP39: M3, the shared unit mn_ux)
  m4l2    run.py --vpe 16 --define TB_UX=3 --define TB_L2SD=1 --define TB_L1AW=11
                                                       (results_m4l2.tsv; WP45: M3 with the L2BM in the SDRAM,
                                                       32,768 long words, and the L1BM of 2,048)
  m4      run.py --vpe 16 --define TB_UX=3 --define TB_L2SD=1 --define TB_L1AW=11 --define TB_VMAT=1
                                                       (results_m4.tsv; WP47: M4, everything in one: m4l2 with the
                                                       matrix of WP46)

The full runs go one after the other, each with all the jobs (-j, default run.py's: the CPU count - 2).
--quick: run.py --quick (per corpus group and result class, the shortest program); the configurations run at
the same time and share the cores (--parallel does that for the full runs too).
--tables DIR: writes each configuration's table as DIR/results_<name>.tsv (default build/all or build/all_quick).
--compare DIR: compares each table with DIR/results_<name>.tsv (cmp_tables.py: result, steps, clocks, compared,
detail, cls), e.g. the tables of an iverilog run; with --quick only the programs of the quick set.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import csv
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
import cmp_tables  # noqa: E402

CONFIGS = [
    ("pes1", []),
    ("pes4", ["--pes", "4"]),
    ("mat", ["--pes", "4", "--matrix", "--define", "TB_MAT=1"]),
    ("m2", ["--m2"]),
    ("m2rep", ["--m2", "--define", "TB_REPLICA=1"]),
    ("vpe1", ["--vpe", "1", "--m2"]),
    ("vpe16", ["--vpe", "16"]),
    ("m3", ["--vpe", "16", "--define", "TB_UX=3"]),     # WP39: M3, the units on the shared unit mn_ux
    # WP46: M3 with the matrix on the virtual PEs (VMAT), the programs with the matrix group
    ("m4mat", ["--vpe", "16", "--matrix", "--define", "TB_UX=3", "--define", "TB_VMAT=1"]),
    # WP45: M3 with the L2BM in the SDRAM (32,768 long words) and the L1BM of 2,048 long words
    ("m4l2", ["--vpe", "16", "--define", "TB_UX=3", "--define", "TB_L2SD=1", "--define", "TB_L1AW=11"]),
    # WP47: M4, the board design: m4l2 with the matrix on the virtual PEs (VMAT), every program
    ("m4", ["--vpe", "16", "--define", "TB_UX=3", "--define", "TB_L2SD=1", "--define", "TB_L1AW=11",
            "--define", "TB_VMAT=1"]),
]
# the share of the jobs when the configurations run at the same time
WEIGHT = {"vpe16": 4, "m3": 4, "m4mat": 2, "m4l2": 4, "m4": 4}
SUMMARY = re.compile(r"^\[rtl\] \d+ programs in .*with the build\); simulation cpu (\d+) s, programs (\d+) s, "
                     r"longest (\d+) s", flags=re.MULTILINE)


MISSING_CACHE = 3          # simexec.MISSING_CACHE (not imported: simexec loads the Verilator module)


def check_caches(configs, sim: str, quick: bool, extra) -> int:
    """WP42b: run.py --check-cache of every configuration at the same time. Returns 0 when every configuration has
    its cached official / Rust results, else prints what is missing and how to make it and returns 3."""
    t = time.time()

    def one(c):
        name, args = c
        cmd = [sys.executable, str(HERE / "run.py"), "--check-cache", "--sim", sim] + args + \
              (["--quick"] if quick else []) + extra
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
        return name, r
    with cf.ThreadPoolExecutor(max_workers=len(configs)) as ex:
        done = list(ex.map(one, configs))
    bad = [(n, r) for n, r in done if r.returncode != 0]
    if not bad:
        print(f"[cache] {len(configs)} configurations: the official and Rust results are cached "
              f"({time.time() - t:.0f} s)", flush=True)
        return 0
    for name, r in bad:
        out = (r.stdout + r.stderr).splitlines()
        lines = [ln for ln in out if ln.startswith("[cache]")] or out[-15:]
        print(f"=== {name}: run.py --check-cache exited with {r.returncode}")
        print("\n".join(lines), flush=True)
    names = ", ".join(n for n, _ in bad)
    print(f"\nall.py: stopped before the simulations: {len(bad)} of {len(configs)} configurations ({names}) do not "
          f"have the cached official / Rust results (listed above with the command that makes them). Without them "
          f"every program would count as failed.", flush=True)
    return MISSING_CACHE if all(r.returncode == MISSING_CACHE for _, r in bad) else 1


def prebuild(configs, sim: str, extra) -> None:
    """Builds the Verilator models of the configurations at the same time (each with a share of the cores),
    so that the runs find them in the cache."""
    t = time.time()
    env = dict(os.environ, NANO20K_VL_JOBS=str(max(2, (os.cpu_count() or 4) // len(configs))))

    def one(c):
        name, args = c
        cmd = [sys.executable, str(HERE / "run.py"), "--skip-official", "--skip-rust", "--sim", sim, "--build-only"]
        r = subprocess.run(cmd + args + extra, cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", env=env)
        out = (r.stdout + r.stderr).splitlines()
        return name, r.returncode, [ln for ln in out if ln.startswith("[verilator]")] if r.returncode == 0 else out[-5:]
    with cf.ThreadPoolExecutor(max_workers=len(configs)) as ex:
        for name, rc, lines in ex.map(one, configs):
            print(f"[build] {name}: " + ("; ".join(lines) if rc == 0 else f"FAILED {lines}"), flush=True)
    print(f"[build] {len(configs)} configurations in {time.time() - t:.0f} s", flush=True)


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    extra = []
    if "--" in argv:
        extra = argv[argv.index("--") + 1:]
        argv = argv[:argv.index("--")]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--sim", default="auto")
    ap.add_argument("-j", "--jobs", type=int)
    ap.add_argument("--config", help="only these configurations (comma separated)")
    ap.add_argument("--tables", help="write the tables here (results_<name>.tsv)")
    ap.add_argument("--compare", help="compare with the tables of this directory (results_<name>.tsv)")
    ap.add_argument("--parallel", action="store_true",
                    help="run the configurations at the same time (the default with --quick), sharing the cores")
    a = ap.parse_args(argv)
    names = a.config.split(",") if a.config else [n for n, _ in CONFIGS]
    tables = Path(a.tables) if a.tables else HERE / "build" / ("all_quick" if a.quick else "all")
    tables.mkdir(parents=True, exist_ok=True)
    t_all = time.time()
    todo = [(n, args) for n, args in CONFIGS if n in names]
    unknown = sorted(set(names) - {n for n, _ in CONFIGS})
    if unknown:
        raise SystemExit(f"unknown configuration(s): {', '.join(unknown)} (known: {', '.join(n for n, _ in CONFIGS)})")
    rc = check_caches(todo, a.sim, a.quick, extra)
    if rc:
        return rc
    parallel = (a.quick or a.parallel) and len(todo) > 1
    env = dict(os.environ)
    if parallel:
        # each run.py builds its own model (a share of the cores) and runs with a share of the jobs: the 64-PE
        # configuration has the most work
        env["NANO20K_VL_JOBS"] = str(max(2, (os.cpu_count() or 4) // len(todo)))
        total = a.jobs or max(2, (os.cpu_count() or 4) - 2)
        wsum = sum(WEIGHT.get(n, 1) for n, _ in todo)
        jobs_of = {n: max(2, total * WEIGHT.get(n, 1) // wsum) for n, _ in todo}
    else:
        if a.sim != "iverilog" and len(todo) > 1:
            prebuild(todo, a.sim, extra)
        jobs_of = {n: a.jobs for n, _ in todo}

    def one(c):
        name, args = c
        table = tables / f"results_{name}.tsv"
        table.unlink(missing_ok=True)
        cmd = [sys.executable, str(HERE / "run.py"), "--skip-official", "--skip-rust", "--sim", a.sim,
               "--table", str(table)] + args + (["--quick"] if a.quick else []) + \
              (["-j", str(jobs_of[name])] if jobs_of[name] else []) + extra
        if not parallel:
            print(f"=== {name}: {' '.join(cmd[2:])}", flush=True)
        t = time.time()
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=env)
        return name, cmd, table, r, time.time() - t

    def report(name, cmd, table, r, wall):
        if parallel:
            print(f"=== {name}: {' '.join(cmd[2:])}", flush=True)
        out = r.stdout + r.stderr
        backend = re.search(r"on (verilator|iverilog) \(", out)
        print("\n".join(ln for ln in out.splitlines() if ln.startswith(("[verilator]", "[rtl] compiled", "[sim]"))
                        or re.match(r"^\[rtl\] \d+ programs in", ln)), flush=True)
        if r.returncode != 0 or not table.exists():
            print(out[-3000:])
            return (name, "-", "-", "ERROR", f"{wall:.0f}", "-", "-", ""), True
        with open(table, encoding="utf-8") as f:
            res = list(csv.DictReader(f, delimiter="\t"))
        npass = sum(1 for x in res if (x.get("cls") or x["result"]).startswith("pass"))
        m = SUMMARY.search(out)
        cpu, longest = (m.group(1), m.group(3)) if m else ("-", "-")
        cmpres, differ = "", False
        if a.compare:
            ref = Path(a.compare) / f"results_{name}.tsv"
            if ref.exists():
                ra, rb = cmp_tables.read(str(ref)), cmp_tables.read(str(table))
                if a.quick:
                    ra = {k: v for k, v in ra.items() if k in rb}
                d = cmp_tables.compare(ra, rb, cmp_tables.COLS)
                cmpres = "same" if not d else f"DIFFER ({len(d)})"
                differ = bool(d)
            else:
                cmpres = "no reference"
        return (name, str(len(res)), str(npass), backend.group(1) if backend else "?", f"{wall:.0f}", cpu,
                longest, cmpres), differ

    rows, bad = [], 0
    if parallel:
        with cf.ThreadPoolExecutor(max_workers=len(todo)) as ex:
            done = list(ex.map(one, todo))
    else:
        done = (one(c) for c in todo)
    for d in done:
        row, differ = report(*d)
        rows.append(row)
        bad += differ or row[3] == "ERROR"
    print(f"\nconfig\tprograms\tpass\tsim\twall s\tcpu s\tlongest s" + ("\tvs reference" if a.compare else ""))
    for r in rows:
        print("\t".join(r).rstrip("\t"))
    print(f"all\t\t\t\t{time.time() - t_all:.0f}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
