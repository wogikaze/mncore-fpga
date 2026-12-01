#!/usr/bin/env python3
"""Times every unit testbench (mncore/sim/tb/<unit>/files.txt) on iverilog and / or Verilator (WP43).

usage: python mncore/sim/verilator/units.py [--sim iverilog,verilator] [-j N] [--only UNIT,...] [-o FILE]

Each unit runs like `python mncore/tools/simrun.py <unit> [--sim verilator]` (the simulation only: no lint,
no synthesis). Prints one line per unit and simulator: the verdict (PASS / FAIL, the last PASS / FAIL line of
the testbench) and the wall seconds with the compilation; with -o also a TSV table.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TB = ROOT / "mncore" / "sim" / "tb"
ENV = dict(os.environ)


def units() -> list:
    return sorted(p.parent.relative_to(TB).as_posix() for p in TB.glob("**/files.txt") if "build" not in p.parts)


def run(unit: str, sim: str, timeout: int):
    cmd = [sys.executable, str(ROOT / "mncore" / "tools" / "simrun.py"), unit] + \
          (["--sim", "verilator"] if sim == "verilator" else [])
    t = time.time()
    try:
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout, env=ENV)
        out = r.stdout + r.stderr
        sims = [ln for ln in out.splitlines() if ln.startswith("[sim]")]
        verdicts = [ln.strip() for ln in out.splitlines() if ln.strip().startswith(("PASS", "FAIL"))
                    and not ln.startswith("[")]
        verdict = "PASS" if sims and "PASS" in sims[-1] else "FAIL"
        detail = next((v for v in reversed(verdicts[:-1]) if v.startswith(("PASS ", "FAIL "))), "")
        if verdict == "FAIL" and not detail:
            detail = out.strip().splitlines()[-1][:160] if out.strip() else ""
    except subprocess.TimeoutExpired:
        verdict, detail = "TIMEOUT", f"{timeout} s"
    return unit, sim, verdict, round(time.time() - t, 1), detail[:160]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sim", default="iverilog,verilator")
    ap.add_argument("-j", "--jobs", type=int, default=4)
    ap.add_argument("--only")
    ap.add_argument("--timeout", type=int, default=7200)
    ap.add_argument("-o", "--output")
    a = ap.parse_args(argv)
    ENV["NANO20K_VL_JOBS"] = str(max(2, (os.cpu_count() or 4) // a.jobs))     # the Verilator builds share the cores
    us = [u for u in units() if not a.only or u in a.only.split(",")]
    jobs = [(u, s) for u in us for s in a.sim.split(",")]
    rows = []
    with cf.ThreadPoolExecutor(max_workers=a.jobs) as ex:
        for res in ex.map(lambda j: run(j[0], j[1], a.timeout), jobs):
            rows.append(res)
            print("\t".join(str(x) for x in res), flush=True)
    if a.output:
        Path(a.output).write_text("unit\tsim\tverdict\tseconds\tdetail\n" +
                                  "".join("\t".join(str(x) for x in r) + "\n" for r in rows), encoding="utf-8")
    return 0 if all(r[2] == "PASS" for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
