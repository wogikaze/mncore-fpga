#!/usr/bin/env python3
"""Compares two regression tables (run.py results*.tsv) program by program (WP43: verilator against iverilog).

usage: python mncore/sim/regress/cmp_tables.py A.tsv B.tsv [--cols result,steps,clocks,compared,detail,cls]

Prints the programs only in one table and, per column, the programs whose values differ (the first 20), then
`SAME <n> programs` or `DIFFER`. The default columns are those that the simulator must not change; `seconds`,
`vpe` (the clocks of the virtual-PE phases) and the Rust columns are not compared unless named.
"""
from __future__ import annotations

import argparse
import csv
import sys

COLS = ["result", "steps", "clocks", "compared", "detail", "cls"]


def read(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return {r["path"]: r for r in csv.DictReader(f, delimiter="\t")}


def compare(a: dict, b: dict, cols) -> list:
    """[(column or 'missing', path, value in a, value in b)]"""
    out = []
    for p in sorted(set(a) ^ set(b)):
        out.append(("missing", p, "yes" if p in a else "-", "yes" if p in b else "-"))
    for p in sorted(set(a) & set(b)):
        for c in cols:
            va, vb = a[p].get(c, "-"), b[p].get(c, "-")
            if va != vb:
                out.append((c, p, va, vb))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--cols", default=",".join(COLS))
    a = ap.parse_args(argv)
    ta, tb = read(a.a), read(a.b)
    cols = [c for c in a.cols.split(",") if c]
    diffs = compare(ta, tb, cols)
    by = {}
    for c, p, va, vb in diffs:
        by.setdefault(c, []).append((p, va, vb))
    for c, lst in by.items():
        print(f"{c}: {len(lst)} programs")
        for p, va, vb in lst[:20]:
            print(f"  {p}\t{va}\t{vb}")
    n = len(set(ta) & set(tb))
    print(f"SAME {n} programs ({', '.join(cols)})" if not diffs else "DIFFER")
    return 0 if not diffs else 1


if __name__ == "__main__":
    sys.exit(main())
