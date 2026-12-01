#!/usr/bin/env python3
"""The corpus regressions of every configuration in one command (WP43).

usage: python mncore/sim/regress/all.py [--quick] [--sim auto|verilator|iverilog] [-j N] [--config NAME,...]
           [--tables DIR] [--compare DIR] [-- <more run.py arguments>]

Runs mncore/sim/regress/run.py --skip-official --skip-rust (the official and Rust results must be cached: run
run.py once without these to make them) for each configuration below, one after the other (each uses all the
jobs), and prints a table: programs, pass, wall seconds (with the build), the sum of the simulation CPU seconds
and the longest program.

  pes1    run.py                                       (results.tsv)
  pes4    run.py --pes 4                               (results_mab.tsv)
  mat     run.py --pes 4 --matrix --define TB_MAT=1    (results_mat.tsv)
  m2      run.py --m2                                  (results_m2.tsv)
  m2rep   run.py --m2 --define TB_REPLICA=1            (results_m2_replica.tsv)
  vpe1    run.py --vpe 1 --m2                          (results_vpe1.tsv)
  vpe16   run.py --vpe 16                              (results_vpe16.tsv)

--quick: run.py --quick (per corpus group and result class, the shortest program).
--tables DIR: also writes each configuration's table as DIR/results_<name>.tsv.
--compare DIR: compares each table with DIR/results_<name>.tsv (cmp_tables.py: result, steps, clocks, compared,
detail, cls), e.g. the tables of an iverilog run.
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
]


def prebuild(configs, sim: str, extra) -> None:
    """Builds the Verilator models of the configurations at the same time (each with a share of the cores),
    so that the runs below find them in the cache."""
    t = time.time()
    env = dict(os.environ, NANO20K_VL_JOBS=str(max(2, (os.cpu_count() or 4) // len(configs))))

    def one(c):
        name, args = c
        cmd = [sys.executable, str(HERE / "run.py"), "--skip-official", "--skip-rust", "--sim", sim, "--build-only"]
        r = subprocess.run(cmd + args + extra, cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", env=env)
        return name, r.returncode, [ln for ln in (r.stdout + r.stderr).splitlines() if ln.startswith("[")]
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
    a = ap.parse_args(argv)
    names = a.config.split(",") if a.config else [n for n, _ in CONFIGS]
    tables = Path(a.tables) if a.tables else HERE / "build" / ("all_quick" if a.quick else "all")
    tables.mkdir(parents=True, exist_ok=True)
    rows, bad = [], 0
    t_all = time.time()
    if a.sim != "iverilog" and len(names) > 1:
        prebuild([(n, args) for n, args in CONFIGS if n in names], a.sim, extra)
    for name, args in CONFIGS:
        if name not in names:
            continue
        table = tables / f"results_{name}.tsv"
        table.unlink(missing_ok=True)
        cmd = [sys.executable, str(HERE / "run.py"), "--skip-official", "--skip-rust", "--sim", a.sim,
               "--table", str(table)] + args + (["--quick"] if a.quick else []) + \
              (["-j", str(a.jobs)] if a.jobs else []) + extra
        print(f"=== {name}: {' '.join(cmd[2:])}", flush=True)
        t = time.time()
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
        wall = time.time() - t
        out = r.stdout + r.stderr
        last = [ln for ln in out.splitlines() if re.match(r"^(PASS )?\d+/\d+( pass)?$", ln.strip())]
        backend = re.search(r"on (verilator|iverilog) \(", out)
        print("\n".join(ln for ln in out.splitlines() if ln.startswith(("[verilator]", "[rtl] compiled", "[sim]"))
                        or re.match(r"^\[rtl\] \d+ programs in", ln)), flush=True)
        if r.returncode != 0 or not table.exists():
            print(out[-3000:])
            rows.append((name, "-", "-", "ERROR", f"{wall:.0f}", "-", "-"))
            bad += 1
            continue
        with open(table, encoding="utf-8") as f:
            res = list(csv.DictReader(f, delimiter="\t"))
        npass = sum(1 for x in res if (x.get("cls") or x["result"]).startswith("pass"))
        m = re.search(r"^\[rtl\] \d+ programs in .*with the build\); simulation cpu (\d+) s, programs (\d+) s, "
                      r"longest (\d+) s", out, flags=re.MULTILINE)
        cpu, longest = (m.group(1), m.group(3)) if m else ("-", "-")
        cmpres = ""
        if a.compare:
            ref = Path(a.compare) / f"results_{name}.tsv"
            if ref.exists():
                ra, rb = cmp_tables.read(str(ref)), cmp_tables.read(str(table))
                ra = {k: v for k, v in ra.items() if k in rb} if a.quick else ra
                d = cmp_tables.compare(ra, rb, cmp_tables.COLS)
                cmpres = "same" if not d else f"DIFFER ({len(d)})"
                bad += bool(d)
            else:
                cmpres = "no reference"
        rows.append((name, str(len(res)), str(npass), backend.group(1) if backend else "?", f"{wall:.0f}", cpu,
                     longest, cmpres))
    print(f"\nconfig\tprograms\tpass\tsim\twall s\tcpu s\tlongest s" + ("\tvs reference" if a.compare else ""))
    for r in rows:
        print("\t".join(r))
    print(f"all\t\t\t\t{time.time() - t_all:.0f}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
