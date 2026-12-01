#!/usr/bin/env python3
"""WP47: the first N words of a corpus program on the board, compared with prefix.py's RTL and reduced-Rust runs.

usage: python mncore/fpga/top_m4/hwprefix.py <corpus path> --stop N [--fill SEED] [--port COMx] [--baud 2000000]
           [--rtl-tag TAG]

The board counterpart of mncore/sim/regress/prefix.py (WP45): the entries 0 .. N-1 of the configuration's
official.asm (the d / r lines before word N), then the configuration's probe (the d gets at the end of the program)
at word N; --fill SEED writes the same random DRAM data first (prefix.fill_lines, as `r` lines). The configuration
comes from INFO as for hwrun.py (configure_vpe, and WP45's configure_unit_depths for the L1BM 2,048 / L2BM 32,768
memories). The probe is read in full (no hash) and its records are compared with prefix.py's files in the job
directory: rust_w<N>[_fill<SEED>].ndmp (the reduced Rust, topo_dump --stop-word N) and
rtl<tag>_w<N>[_fill<SEED>].ndmp (the RTL; --rtl-tag, default the tag of the M4 configuration of WP45). Run
prefix.py first with the same --stop / --fill. The board must be locked first (contract 06 section 9).
Exit 0 when the board equals both.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "mncore" / "sim" / "regress"))
sys.path.insert(0, str(ROOT / "mncore" / "tools" / "host"))
sys.path.insert(0, str(ROOT / "mncore" / "tools"))
sys.path.insert(0, str(ROOT / "mncore" / "fpga" / "top_vpe"))
import run as regress  # noqa: E402
import prefix  # noqa: E402
import mnhost  # noqa: E402
import hwcheck  # noqa: E402
import sitepaths  # noqa: E402


def prefix_text(asm: str, n: int, fill: list) -> tuple[str, int]:
    """official.asm cut after entry n - 1, the end's d gets (the probe) after it, fill r lines first."""
    head, probe = [], []
    k = 0
    lines = asm.splitlines()
    total = sum(1 for ln in lines if ln[:2] in ("j ", "m "))
    for ln in lines:
        s = ln.strip()
        if s[:2] in ("j ", "m "):
            if k < n:
                head.append(s)
            k += 1
        elif s.startswith(("d ", "r ")):
            if k >= total:
                probe.append(s)              # the probe: after the last word
            elif k < n:
                head.append(s)
    return "\n".join(fill + head + probe) + "\n", total


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path")
    ap.add_argument("--stop", type=int, required=True)
    ap.add_argument("--fill", type=int)
    ap.add_argument("--fill-regions", default=prefix.MNIST_INPUTS)
    ap.add_argument("--port", default="auto")
    ap.add_argument("--baud", type=int, default=2000000)
    ap.add_argument("--rtl-tag", help="the tag of prefix.py's RTL file (default from INFO: the m4l2 / m4 configuration)")
    ap.add_argument("--window", type=int, default=4096)
    a = ap.parse_args(argv)
    lock = sitepaths.board_lock()
    if not lock.exists():
        raise SystemExit(f"take the board lock first: {lock}")
    link = mnhost.Link.open(a.port, 1000000, timeout=0.2)
    dev = mnhost.Device(link)
    inf = dev.info()
    n_mab = inf.topo[3]
    lm_aw = inf.space_depth.get(mnhost.SPACES["LM0"], 0).bit_length() - 1
    units = (1 if inf.space_depth.get(mnhost.SPACES["L2BM"], 0) > 0 else
             2 if inf.space_depth.get(mnhost.SPACES["L1BM"], 0) > 0 else 0)
    regress.configure_vpe(n_mab, lm_aw, units)
    mem = hwcheck.unit_defines(inf.space_depth.get(mnhost.SPACES["L1BM"], 0),
                               inf.space_depth.get(mnhost.SPACES["L2BM"], 0))
    if mem:
        regress.configure_unit_depths(mem)
    job = regress.BUILD / regress.prog_name(a.path)
    if a.rtl_tag is None:
        # all.py's m4l2 / m4 configurations (the order of their defines): TB_UX, TB_L2SD, TB_L1AW, (TB_VMAT)
        order = {"TB_L2SD": 0, "TB_L1AW": 1, "TB_L2AW": 2}
        a.rtl_tag = "_TB_UX3" + "".join(f"_{d.replace('=', '')}" for d in sorted(mem, key=lambda d: order.get(
            d.split("=", 1)[0], 9))) + ("_TB_VMAT1" if (inf.flags >> 6) & 1 else "")
    sfx = f"_w{a.stop}" + (f"_fill{a.fill}" if a.fill is not None else "")
    refs = {"rust": job / f"rust{sfx}.ndmp", "rtl": job / f"rtl{a.rtl_tag}{sfx}.ndmp"}
    for k, f in refs.items():
        if not f.exists():
            raise SystemExit(f"no {k} reference {f}: run prefix.py --stop {a.stop}"
                             + (f" --fill {a.fill}" if a.fill is not None else "") + " first")
    fill = prefix.fill_lines(a.fill, a.fill_regions) if a.fill is not None else []
    text, total = prefix_text((job / "official.asm").read_text(encoding="utf-8"), a.stop, fill)
    prog = mnhost.parse_asm(text)
    print(f"# hwprefix {time.strftime('%Y-%m-%d %H:%M:%S')}: design 0x{inf.design_id:02x}, topo {inf.topo}, "
          f"{regress.BUILD.name}/{job.name}: words 0 .. {a.stop - 1} of {total}, {len(fill)} fill r lines, "
          f"{len(prog.events)} events", flush=True)
    if a.baud and a.baud != 1000000:
        dev.set_baud(a.baud)
    t0 = time.monotonic()
    r = mnhost.execute_program(dev, prog, mnhost.Topology(inf.topo), run_timeout=600.0, window=a.window,
                               records=True)
    dt = time.monotonic() - t0
    st = r.stop
    print(f"# board: {r.stats['steps']} steps, {r.stats['runs']} RUNs, {r.stats['windows']} windows, "
          f"{r.stats.get('read_words', 0)} long words read, stop "
          f"{'none' if st is None else (st.reason, st.info, r.stop_entry)}, {dt:.1f} s", flush=True)
    ok = st is None and r.stats["steps"] == a.stop
    hw = regress.keep_records(dict(r.records))
    for k, f in refs.items():
        ref, _ = regress.ndmp.read(str(f))
        ka = regress.keep_records(ref)
        mism, only_r, only_b = regress.diff(ka, hw)
        same = not (mism or only_r or only_b)
        ok = ok and same
        print(f"# vs {k} ({f.name}): {len(ka.keys() & hw.keys())} long words compared, {len(mism)} differ, "
              f"{len(only_r)} only {k}, {len(only_b)} only board -> {'SAME' if same else 'DIFFERENT'}", flush=True)
        for key in (mism + only_r + only_b)[:10]:
            print(f"#   {key[0]} {key[1]} {key[2]:#06x} {k}={ka.get(key, 0):016x} board={hw.get(key, 0):016x}")
    nz = {}
    for key, v in hw.items():
        if v:
            nz[key[0]] = nz.get(key[0], 0) + 1
    print("# not 0 on the board: " + (", ".join(f"{s} {c}" for s, c in sorted(nz.items())) or "none"))
    if a.baud and a.baud != 1000000:
        try:
            dev.set_baud(1000000)
        except mnhost.ProtocolError:
            pass
    print("PASS" if ok else "FAIL", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
