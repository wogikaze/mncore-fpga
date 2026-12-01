#!/usr/bin/env python3
"""Replaces the machine's path prefixes in logs before they are committed (WP42b).

  python mncore/tools/scrub_paths.py FILE ...           rewrite the files in place
  python mncore/tools/scrub_paths.py --check FILE ...   only report; exit status 1 if a file has one

The prefixes come from this machine, not from a list in the code:
  the OSS CAD Suite installation (where yosys / nextpnr-himbaechel is, and %LOCALAPPDATA%\\Programs\\oss-cad-suite)
                                         -> <oss-cad-suite>
  this repository and its main checkout  -> <repo>
  the user profile (%USERPROFILE%, $HOME) -> <home>
Only the prefix of each path changes; the rest of every line (numbers, file names) stays as it is. Both slash
directions and any letter case of the drive are matched. The committed place-and-route logs
(mncore/fpga/*/logs/nextpnr_*.log) are written this way.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sitepaths  # noqa: E402


def prefixes() -> list:
    """(prefix, replacement), the longest first."""
    out = []
    oss = []
    for tool in ("yosys", "nextpnr-himbaechel"):
        w = shutil.which(tool)
        if w:
            oss.append(Path(w).resolve().parents[1])
    if os.environ.get("LOCALAPPDATA"):
        oss.append(Path(os.environ["LOCALAPPDATA"]) / "Programs" / "oss-cad-suite")
    out += [(p, "<oss-cad-suite>") for p in oss]
    out += [(sitepaths.ROOT, "<repo>"), (sitepaths.main_checkout(), "<repo>")]
    for v in ("USERPROFILE", "HOME"):
        if os.environ.get(v):
            out.append((Path(os.environ[v]), "<home>"))
    seen, res = set(), []
    for p, r in out:
        s = str(p).rstrip("\\/")
        if len(s) > 3 and s.lower() not in seen:
            seen.add(s.lower())
            res.append((s, r))
    return sorted(res, key=lambda x: -len(x[0]))


def pattern(prefix: str) -> re.Pattern:
    """The prefix with either slash between its parts, case-insensitive, ending at a separator or the end."""
    parts = [re.escape(x) for x in re.split(r"[\\/]+", prefix) if x]
    return re.compile(r"[\\/]+".join(parts) + r"(?=[\\/\s\"'`:;,)]|$)", flags=re.IGNORECASE)


def scrub(text: str, pats) -> tuple:
    n = 0
    for rx, rep in pats:
        text, k = rx.subn(rep, text)
        n += k
    return text, n


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--check", action="store_true", help="only report the files that hold a prefix")
    a = ap.parse_args(argv)
    pats = [(pattern(p), r) for p, r in prefixes()]
    found = 0
    for f in a.files:
        p = Path(f)
        raw = p.read_bytes()
        text = raw.decode("utf-8", errors="surrogateescape")
        new, n = scrub(text, pats)
        if not n:
            continue
        found += 1
        print(f"{f}: {n} path prefix(es)" + ("" if a.check else " replaced"))
        if not a.check:
            p.write_bytes(new.encode("utf-8", errors="surrogateescape"))
    return 1 if (a.check and found) else 0


if __name__ == "__main__":
    sys.exit(main())
