#!/usr/bin/env python3
"""WP46: the resources of the parts of the matrix on the virtual PEs (yosys synth_gowin -nowidelut, each module
synthesized alone as the top, with the parameters it gets in the M3 core with VMAT = 1).

  python mncore/sim/tb/vmat/synth_parts.py [part ...]

Parts: mat (mn_mab_mat VMAT 1 RUX 1), mat0 (mn_mab_mat as WP36, MAT of the 1-MAB core), pe1 / pe0 (mn_pe_core of
M3 with MAT 1 / 0), mab1 / mab0 (mn_mab of M3 with MAT 1 VMAT 1 / MAT 0), vpe1 / vpe0 (mn_vpe with VMAT 1 / 0).
"""
from __future__ import annotations

import concurrent.futures as cf
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "mncore" / "tools"))
import simrun  # noqa: E402,F401
from synth_vmat import files, cells  # noqa: E402

PE = {"LM_AW": "11", "GRF_AW": "8", "FPALU": "1", "MAU": "1", "N_PE": "4", "BFN": "1", "BM": "1", "VPE": "1",
      "LBS": "1", "UX": "3"}
PARTS = {
    "mat": ("mn_mab_mat", {"MAUF": "0", "VMAT": "1", "RUX": "1"}),
    "mat0": ("mn_mab_mat", {"MAUF": "0"}),
    "pe1": ("mn_pe_core", dict(PE, MAT="1")),
    "pe0": ("mn_pe_core", dict(PE, MAT="0")),
    "mab1": ("mn_mab", dict(PE, MAT="1", VMAT="1")),
    "mab0": ("mn_mab", dict(PE, MAT="0")),
    "vpe1": ("mn_vpe", {"LM_AW": "11", "FPALU": "1", "MAU": "1", "BFN": "1", "BM": "1", "N_MAB": "16", "UX": "3",
                        "VMAT": "1"}),
    "vpe0": ("mn_vpe", {"LM_AW": "11", "FPALU": "1", "MAU": "1", "BFN": "1", "BM": "1", "N_MAB": "16", "UX": "3"}),
}


def synth(name):
    top, prm = PARTS[name]
    d = HERE / "build" / f"part_{name}"
    d.mkdir(parents=True, exist_ok=True)
    fl, inc = files()
    incs = " ".join(f"-I{(ROOT / i).as_posix()}" for i in inc)
    reads = " ".join(f"read_verilog {incs} {(ROOT / f).as_posix()};" for f in fl)
    chp = "".join(f" chparam -set {k} {v} {top};" for k, v in prm.items())
    cmd = ["yosys", "-p", f"{reads}{chp} synth_gowin -family gw2a -top {top} -nowidelut; stat"]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    (d / "yosys.log").write_text(r.stdout + r.stderr, encoding="utf-8")
    if r.returncode:
        return name, None
    return name, cells(r.stdout, top)


def main() -> int:
    names = sys.argv[1:] or list(PARTS)
    with cf.ThreadPoolExecutor(max_workers=3) as ex:
        for name, c in ex.map(synth, names):
            print(f"{name:5s} {PARTS[name][0]:11s}: " + ("yosys failed" if c is None else
                                                          ", ".join(f"{k} {v}" for k, v in c.items())), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
