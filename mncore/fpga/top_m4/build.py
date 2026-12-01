#!/usr/bin/env python3
"""Build the M4 board design mn_top_m4 (WP47) for the Tang Nano 20K, optionally load it.

  python mncore/fpga/top_m4/build.py                       # M4 (mn_top_m4 defaults: one 27 MHz clock)
  python mncore/fpga/top_m4/build.py --seeds 1,2,3 -j 3    # three nextpnr seeds at the same time
  python mncore/fpga/top_m4/build.py --param SDR_SYNC=0    # M3's clocks (core 27 MHz, SDRAM 54 MHz, ASYNC)
  python mncore/fpga/top_m4/build.py --no-pnr              # synthesis only (resources)
  python mncore/fpga/top_m4/build.py --program             # ... and load it into the FPGA SRAM
  python mncore/fpga/top_m4/build.py --fs <file.fs>        # only load it

mncore/fpga/top_m3/build.py (WP39 / WP44) for mn_top_m4: yosys `synth_gowin -family gw2a -nowidelut` (contract
06 section 6) -> nextpnr-himbaechel (GW2AR-LV18QN88C8/I7, family GW2A-18C, top_m4.cst) -> gowin_pack.

Clocks: with SDR_SYNC = 1 (the default) the whole design runs on the rPLL's 27 MHz, so nextpnr's target is 27 MHz
(--freq, default 27) and every clock must reach --core-mhz. With SDR_SYNC = 0 (M3's clocks) the target is 54 MHz
for both clocks (the SDRAM's) and the check is as M3's: the core clock >= 27 MHz, sclk >= 54 MHz.

Seeds (WP47): --seeds a,b,c runs up to -j nextpnr processes at the same time (each about 6 to 10 minutes and one
core); the first seed that meets timing wins and the others are stopped (--all-seeds: let them all finish and
take the best core Fmax). Products and logs: mncore/fpga/top_m4/build/<tag>/ (synth.json, pnr<seed>.json,
top_m4.fs, yosys.log, nextpnr<seed>.log, summary.txt).

--program loads the bitstream with `openFPGALoader -b tangnano20k <fs>` into the SRAM only (volatile; the Flash is
never written, contract 06 section 9). Take the board lock first: mncore/.board.lock of the main checkout, or
$NANO20K_BOARD_LOCK (docs/tools.md).
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "mncore" / "tools"))
sys.path.insert(0, str(ROOT / "mncore" / "fpga" / "top_m2"))
import simrun  # noqa: E402,F401  (also puts OSS CAD Suite on PATH)
import build as m2build  # noqa: E402  (run, parse_pnr, synth_cells of WP37's build.py)

DEVICE = "GW2AR-LV18QN88C8/I7"
FAMILY = "GW2A-18C"
TOP = "mn_top_m4"
DEFAULTS = {"FPALU": "1", "MAU": "1", "BFN": "1", "M2": "1", "L2MV": "1", "N_MAB": "16", "LM_AW": "11",
            "REPLICA": "0", "UX": "3", "HASH": "1"}
m2build.TOP = TOP          # synth_cells reads the top's statistics
run = m2build.run
parse_pnr = m2build.parse_pnr
synth_cells = m2build.synth_cells


def rtl_files(path=None):
    files, cfg = [], {"incdir": []}
    for raw in Path(path or HERE / "files.txt").read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if ":" in line and line.split(":", 1)[0] in ("rtl_top", "incdir"):
            k, v = (s.strip() for s in line.split(":", 1))
            if k == "incdir":
                cfg[k].append(v)
            else:
                cfg[k] = v
            continue
        files.append(line)
    return files, cfg


def check(p: dict, sync: bool, core_mhz: float, sdr_mhz: float) -> bool:
    clk = p["clocks"]
    if not clk:
        return False
    if sync:
        return min(clk.values()) >= core_mhz
    core = [f for n, f in clk.items() if n != "sclk"]
    sdr = [f for n, f in clk.items() if n == "sclk"]
    return bool(core) and min(core) >= core_mhz and bool(sdr) and min(sdr) >= sdr_mhz


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--param", action="append", default=[], help=f"{TOP} parameter K=V")
    ap.add_argument("--seeds", default="1", help="nextpnr placement seeds to try, comma separated")
    ap.add_argument("-j", "--jobs", type=int, default=1, help="nextpnr processes at the same time")
    ap.add_argument("--all-seeds", action="store_true", help="run every seed and take the best core Fmax")
    ap.add_argument("--freq", type=float, help="nextpnr --freq (MHz; default 27, or 54 with SDR_SYNC=0)")
    ap.add_argument("--core-mhz", type=float, default=27.0, help="the core clock must reach this")
    ap.add_argument("--sdr-mhz", type=float, default=54.0, help="SDR_SYNC=0: the SDRAM clock must reach this")
    ap.add_argument("--tag", help="build sub-directory (default from the parameters)")
    ap.add_argument("--no-pnr", action="store_true")
    ap.add_argument("--reuse-synth", action="store_true")
    ap.add_argument("--program", action="store_true")
    ap.add_argument("--fs")
    ap.add_argument("--files", help="another file list (default files.txt; e.g. a trial with other RTL)")
    ap.add_argument("--router", choices=("router1", "router2"), help="nextpnr --router (default nextpnr's)")
    ap.add_argument("--pnr-tag", default="", help="suffix of the nextpnr products (pnr<seed><tag>.json, logs)")
    ap.add_argument("--threads", type=int, help="nextpnr --threads (the HeAP placer and router2 use them)")
    ap.add_argument("--no-tmdriv", action="store_true", help="nextpnr --no-tmdriv (no timing-driven placement)")
    a = ap.parse_args(argv)

    if a.fs:
        rc, out = run(["openFPGALoader", "-b", "tangnano20k", Path(a.fs).resolve()])
        print(out[-1500:])
        return rc

    prm = dict(DEFAULTS)
    prm.update(dict(kv.split("=", 1) for kv in a.param))
    sync = prm.get("SDR_SYNC", "1") != "0"
    freq = a.freq or (27.0 if sync else 54.0)
    tag = a.tag or "_".join(f"{k}{v}" for k, v in sorted(prm.items()))
    d = HERE / "build" / tag
    d.mkdir(parents=True, exist_ok=True)
    files, cfg = rtl_files(a.files)
    inc = " ".join(f"-I{x}" for x in cfg["incdir"])
    reads = " ".join(f"read_verilog {inc} {f};" for f in files)
    chp = "".join(f" chparam -set {k} {v} {TOP};" for k, v in prm.items())
    synth = d / "synth.json"
    if a.reuse_synth and synth.exists():
        out = (d / "yosys.log").read_text(encoding="utf-8")
    else:
        print(f"== yosys {TOP} {prm} -nowidelut", flush=True)
        t0 = time.time()
        rc, out = run(["yosys", "-p", f"{reads}{chp} synth_gowin -family gw2a -top {TOP} -nowidelut "
                       f"-json {synth.as_posix()}; stat"], d / "yosys.log")
        if rc:
            print(out[-3000:])
            return 1
        print(f"  yosys {time.time() - t0:.0f} s", flush=True)
    cells = synth_cells(out)
    lines = [f"design {TOP} {prm} synth_gowin -family gw2a -nowidelut",
             "yosys: " + ", ".join(f"{k} {v}" for k, v in cells.items()) +
             f"  (LUT_eq = LUT + ALU + 8 * SSRAM = {cells['LUT_eq']}, {100 * cells['LUT_eq'] / 20736:.1f} % of 20736)"]
    print(lines[-1], flush=True)
    if a.no_pnr:
        (d / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        return 0

    seeds = [s for s in a.seeds.split(",") if s]
    todo = list(seeds)
    procs: dict = {}
    done: dict = {}
    best = None
    t_pnr = time.time()

    def start(seed):
        pnr = d / f"pnr{seed}{a.pnr_tag}.json"
        log = open(d / f"nextpnr{seed}{a.pnr_tag}.log", "w", encoding="utf-8")
        cmd = ["nextpnr-himbaechel", "--json", str(synth), "--write", str(pnr), "--device", DEVICE,
               "--vopt", f"family={FAMILY}", "--vopt", f"cst={(HERE / 'top_m4.cst').as_posix()}",
               "--freq", str(freq), "--seed", seed, "--timing-allow-fail"] + \
              (["--router", a.router] if a.router else []) + \
              (["--threads", str(a.threads)] if a.threads else []) + (["--no-tmdriv"] if a.no_tmdriv else [])
        print(f"== nextpnr seed {seed} ({freq} MHz)", flush=True)
        procs[seed] = (subprocess.Popen(cmd, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, text=True), log,
                       time.time())

    while todo or procs:
        while todo and len(procs) < max(1, a.jobs):
            start(todo.pop(0))
        time.sleep(5)
        for seed in list(procs):
            if seed not in procs:          # stopped above (another seed met timing)
                continue
            pr, log, t0 = procs[seed]
            if pr.poll() is None:
                continue
            log.close()
            del procs[seed]
            out = (d / f"nextpnr{seed}{a.pnr_tag}.log").read_text(encoding="utf-8", errors="replace")
            if pr.returncode:
                err = re.findall(r"ERROR: .*", out)
                lines.append(f"seed {seed}: nextpnr failed ({time.time() - t0:.0f} s): "
                             f"{err[-1] if err else pr.returncode}")
                print(lines[-1], flush=True)
                continue
            p = parse_pnr(out)
            util = ", ".join(f"{k} {u}/{t} ({100 * u / t:.1f} %)" for k, (u, t) in p["util"].items() if u)
            ok = check(p, sync, a.core_mhz, a.sdr_mhz)
            lines.append(f"seed {seed} ({time.time() - t0:.0f} s): Fmax " +
                         ", ".join(f"{n} {f} MHz" for n, f in p["clocks"].items()) +
                         f" -> {'PASS' if ok else 'FAIL'} (" +
                         (f"every clock >= {a.core_mhz}" if sync else
                          f"core >= {a.core_mhz}, SDRAM sclk >= {a.sdr_mhz}") + ")")
            lines.append(f"  utilisation: {util}")
            print("\n".join(lines[-2:]), flush=True)
            if ok:
                done[seed] = (min(p["clocks"].values()), d / f"pnr{seed}{a.pnr_tag}.json")
                if not a.all_seeds:
                    todo.clear()
                    for s2 in list(procs):
                        procs[s2][0].kill()
                        procs[s2][1].close()
                        lines.append(f"seed {s2}: stopped (seed {seed} met timing)")
                        del procs[s2]
    if done:
        s_best = max(done, key=lambda s: done[s][0])
        best = (s_best, done[s_best][1])
    lines.append(f"nextpnr: {time.time() - t_pnr:.0f} s for seeds {','.join(seeds)}")
    if best is None:
        lines.append("no seed met timing")
        (d / f"summary{a.pnr_tag}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(lines[-1])
        return 1
    fs = d / f"top_m4{a.pnr_tag}.fs"
    print("== gowin_pack", flush=True)
    rc, out = run(["gowin_pack", "-c", "-d", FAMILY, "-o", fs, best[1]], d / "pack.log")
    if rc:
        print(out[-2000:])
        return 1
    lines.append(f"bitstream: {fs.relative_to(ROOT).as_posix()} (seed {best[0]})")
    (d / f"summary{a.pnr_tag}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(lines[-1], flush=True)
    if a.program:
        if shutil.which("openFPGALoader") is None:
            print("openFPGALoader not found")
            return 1
        rc, out = run(["openFPGALoader", "-b", "tangnano20k", fs])
        print(out[-1500:])
        return rc
    return 0


if __name__ == "__main__":
    sys.exit(main())
