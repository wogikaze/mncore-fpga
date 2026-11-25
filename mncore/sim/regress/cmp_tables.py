#!/usr/bin/env python3
"""Compare two regression tables of run.py (WP39): the same programs with the same outcome.

  python mncore/sim/regress/cmp_tables.py BASE.tsv NEW.tsv

A program differs when result, steps or compared differ (and, for the M2 / VPE tables, cls / vs_rust).
Prints the differing programs, the programs of one table only and the clocks of both (sum, ratio).
"""
from __future__ import annotations

import csv
import sys

KEYS = ("result", "steps", "compared", "cls", "vs_rust")


def load(path):
    with open(path, encoding="utf-8") as f:
        return {r["path"]: r for r in csv.DictReader(f, delimiter="\t")}


def main(argv):
    if len(argv) != 2:
        print(__doc__)
        return 2
    a, b = load(argv[0]), load(argv[1])
    diff = []
    for p in sorted(set(a) & set(b)):
        ka = tuple(a[p].get(k, "-") for k in KEYS)
        kb = tuple(b[p].get(k, "-") for k in KEYS)
        if ka != kb:
            diff.append((p, ka, kb, b[p].get("detail", "")))
    only_a, only_b = sorted(set(a) - set(b)), sorted(set(b) - set(a))
    ca = sum(int(a[p]["clocks"]) for p in set(a) & set(b) if a[p]["clocks"].isdigit() and b[p]["clocks"].isdigit())
    cb = sum(int(b[p]["clocks"]) for p in set(a) & set(b) if a[p]["clocks"].isdigit() and b[p]["clocks"].isdigit())
    print(f"programs: base {len(a)}, new {len(b)}, both {len(set(a) & set(b))}, differ {len(diff)}")
    if ca:
        print(f"clocks (both numeric): base {ca}, new {cb}, ratio {cb / ca:.3f}")
    for p, ka, kb, d in diff:
        print(f"  DIFF {p}: {ka} -> {kb} {d}")
    for p in only_a:
        print(f"  only base: {p}")
    for p in only_b:
        print(f"  only new: {p}")
    return 1 if diff or only_a or only_b else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
