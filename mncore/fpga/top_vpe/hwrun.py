#!/usr/bin/env python3
"""Run corpus programs on the board (mn_top_vpe, the virtual PEs) and compare them like run.py --vpe (WP34).

usage: python mncore/fpga/top_vpe/hwrun.py [--list FILE | PROGRAM ...] [--only TEXT] [--quick] [--baud 2000000]
           [--port COMx] [-o results.tsv] [--log FILE] [--no-lock-check] [--window N] [--full-read] [-j N]

The configuration comes from INFO (design 0x06): the topology 1/1/1/N_MAB/4, the LM depth 2**LM_AW, the
units (the depths of the L1BM / L2BM spaces: all, the L1BM only, none) and the flags (bits 3..2 FPALU,
bit 4 MAU, bit 5 BFN, bit 7 REPLICA). For each program the runs of the regression `python mncore/sim/regress/run.py --vpe N_MAB
--lm-aw LM_AW` are used (mncore/sim/regress/build/vpe<N_MAB>_lm<LM_AW>/<name>/: official.asm = the
emulator's whole input with the 64-PE probe, official.ndmp, rust.ndmp = the Rust simulator on the reduced
topology). official.asm is executed on the board with mnhost.execute_program (RESET: the core clears the
VPE region, the DRAM / PDM and the units; IMEM windows, RUN split at the d lines, d set / r lines ->
WR_MEM, d get -> RD_MEM) and the d get records are compared with the official (cut to the implemented
units) and with the Rust run: pass b, pass c, mismatch or the stop, as run.py. "as rtl" compares with the
RTL simulation of the same configuration (build/vpe<N>_lm<A>/results<tag>.tsv of run.py --vpe N --lm-aw A
[--vpe-units 0|2] [--define TB_FPALU=<n>] [--define TB_MAU=0] [--define TB_BFN=0] [--define TB_REPLICA=1]).
The board must be locked first (contract 06 section 9): mncore/.board.lock of the main checkout (or
$NANO20K_BOARD_LOCK).

WP44 (the regression in minutes):
  - The commands between two RUNs go out as one batch (--window, response bytes in flight, default 4096;
    0 = one request at a time as before): the d sets merged into long writes, the d gets after them.
  - On a design with HASH_MEM (INFO capability bit 0, M3 with HASH = 1) the d gets are not read: the device
    hashes each range (CRC-64) and the host compares it with the hash of the official dump's and the Rust
    run's values; only a range that matches neither is read (mnhost.plan_reads / execute_program plan=). The
    records are then those of the full read, and the classification is the same function (hwcheck.py).
    --full-read reads everything as before (also what a design without HASH_MEM gets).
  - The plans and the comparisons run in -j worker processes while the board runs (the plans are cached in
    the job directories: hwplan<tag>.pkl); the console shows the programs in order.
  - --quick: of the listed programs, the shortest of each corpus group and each class of the committed RTL
    table (simexec.quick_rows, the selection of `all.py --quick`).
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import csv
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "mncore" / "sim" / "regress"))
sys.path.insert(0, str(ROOT / "mncore" / "tools" / "host"))
sys.path.insert(0, str(HERE))
import run as regress  # noqa: E402  (also: goldenlib, ndmp, mnhost)
import mnhost  # noqa: E402
import simexec  # noqa: E402
import hwcheck  # noqa: E402

sys.path.insert(0, str(ROOT / "mncore" / "tools"))
import sitepaths  # noqa: E402  (WP42b: the paths of the machine)

# contract 06 section 9: $NANO20K_BOARD_LOCK, else mncore/.board.lock of the main checkout (docs/tools.md)
LOCK = sitepaths.board_lock()
WINDOW = [4096]                 # --window (WP43; WP44: the batches, default 4096)
DESIGN_ID = 0x06
COLS = ["path", "groups", "words", "steps", "compared", "result", "cls", "vs_rtl", "seconds", "detail"]


def rtl_tag(units: int, fpalu: int, mau: int, bfn: int, replica: int) -> str:
    """units: 1 all, 0 none, 2 the L1BM only (run.py --vpe-units)."""
    defs = []
    if fpalu != 1:
        defs.append(f"TB_FPALU={fpalu}")
    if mau != 1:
        defs.append(f"TB_MAU={mau}")
    if bfn != 1:
        defs.append(f"TB_BFN={bfn}")
    if replica:
        defs.append("TB_REPLICA=1")
    return {1: "", 0: "_TB_M20", 2: "_TB_L2MV0"}[units] + "".join(f"_{d.replace('=', '')}" for d in defs)


def rtl_expectation(tag: str) -> dict:
    """The RTL table of the configuration: the local run's (build/.../results<tag>.tsv), and for the programs
    that it does not have (e.g. after `all.py --quick`, which writes only its own programs there) the committed
    table of the same configuration (simexec.COMMITTED, WP44)."""
    out = {}
    committed = simexec.committed_table(regress.BUILD, tag)
    for path in ([committed] if committed is not None else []) + [regress.BUILD / f"results{tag}.tsv"]:
        if path.exists():
            with open(path, encoding="utf-8") as f:
                for r in csv.DictReader(f, delimiter="\t"):
                    out[r["path"]] = r
    return out


def corpus_rows() -> dict:
    with open(ROOT / "mncore" / "tools" / "golden" / "corpus.tsv", encoding="utf-8") as f:
        return {r["path"]: r for r in csv.DictReader(f, delimiter="\t") if r.get("official") == "ok"}


def new_res(path: str, row: dict) -> dict:
    return {"path": path, "groups": row.get("groups", ""), "words": "", "steps": 0, "compared": 0,
            "result": "", "cls": "", "detail": "", "seconds": 0.0}


def board_run(dev, prep: dict, row: dict, replica: bool, plan) -> tuple[dict, object]:
    """Executes the program on the board. Returns (res, r); res is complete when the program stopped (no
    records to compare), else r (the RunResult) is to be classified."""
    path = prep["path"]
    res = new_res(path, row)
    if prep["official"] != "ok":
        res["result"] = res["cls"] = "official_fail"
        res["detail"] = prep["official"]
        return res, None
    prog = prep["prog"]
    job = hwcheck.job_dir(path)
    res["words"] = len(prog.entries)
    t0 = time.monotonic()
    r = mnhost.execute_program(dev, prog, mnhost.Topology(dev.info().topo), run_timeout=600.0,
                               window=WINDOW[0], plan=plan, records=plan is None)
    res["seconds"] = round(time.monotonic() - t0, 2)
    res["steps"] = r.stats["steps"]
    h = r.stats.get("hash")
    if isinstance(h, dict):
        res["hash"] = h
    rst = (job / "rust.status").read_text().strip() if (job / "rust.status").exists() else "missing"
    if r.stop is not None and r.stop.reason != 4:
        st = r.stop
        entries = [("j" if (e >> 446) == mnhost.IMEM_TYPE_J else "m", e & ((1 << 426) - 1)) for e in prog.entries]
        idx = r.stop_entry if r.stop_entry is not None and r.stop_entry < len(entries) else None
        res["result"], what = regress.classify_stop(st.reason, st.info, entries[idx] if idx is not None else None)
        word = r.stats.get("e_range_word", idx)
        res["detail"] = (what + " " if what else "") + f"at word {word}"
        res["cls"] = "E_RANGE as rust" if (st.reason == 1 and rst == f"range {word}" and not replica) else res["result"]
        return res, None
    if r.stop is not None:
        res["detail"] = f"WAIT at word {r.stats.get('wait_word')}; "
    return res, r


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("programs", nargs="*")
    ap.add_argument("--list", help="file with one corpus path per line ('#' comments)")
    ap.add_argument("--only", help="only paths that contain this text")
    ap.add_argument("--quick", action="store_true",
                    help="WP44: per corpus group and RTL class the shortest program (as all.py --quick)")
    ap.add_argument("--port", default="auto")
    ap.add_argument("--baud", type=int, default=2000000, help="switch to this baud rate first (0: stay at 1M)")
    ap.add_argument("-o", "--output", help="results table (TSV)")
    ap.add_argument("--log", help="also append the console lines to this file")
    ap.add_argument("--no-lock-check", action="store_true")
    ap.add_argument("--window", type=int, default=4096,
                    help="the batches of the requests between RUNs: response bytes in flight (WP43 / WP44; "
                         "0: one request at a time, as before)")
    ap.add_argument("--full-read", action="store_true",
                    help="WP44: read every d get (no HASH_MEM), as before")
    ap.add_argument("-j", "--jobs", type=int, default=max(2, min(10, (os.cpu_count() or 4) - 4)),
                    help="worker processes for the plans and the comparisons")
    ap.add_argument("--no-cache", action="store_true", help="do not use / write the plan caches (hwplan*.pkl)")
    a = ap.parse_args(argv)
    WINDOW[0] = a.window

    logf = open(a.log, "a", encoding="utf-8") if a.log else None

    def log(s=""):
        print(s, flush=True)
        if logf:
            logf.write(s + "\n")
            logf.flush()

    t_start = time.monotonic()
    if not a.no_lock_check and not LOCK.exists():
        raise SystemExit(f"take the board lock first: {LOCK} (WP number, start time)")
    rows = corpus_rows()
    paths = list(a.programs)
    if a.list:
        for line in Path(a.list).read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                paths.append(line)
    if a.only:
        paths = [p for p in paths if a.only in p]
    if not paths:
        raise SystemExit("no programs (give paths or --list)")

    link = mnhost.Link.open(a.port, 1000000, timeout=0.2)
    dev = mnhost.Device(link)
    inf = dev.info()
    if inf.design_id != DESIGN_ID:
        raise SystemExit(f"design id 0x{inf.design_id:02x}, expected 0x{DESIGN_ID:02x}")
    n_mab = inf.topo[3]
    lm_lw = inf.space_depth.get(mnhost.SPACES["LM0"], 0)
    lm_aw = lm_lw.bit_length() - 1
    units = (1 if inf.space_depth.get(mnhost.SPACES["L2BM"], 0) > 0 else
             2 if inf.space_depth.get(mnhost.SPACES["L1BM"], 0) > 0 else 0)
    fpalu, mau, bfn, replica = (inf.flags >> 2) & 3, (inf.flags >> 4) & 1, (inf.flags >> 5) & 1, (inf.flags >> 7) & 1
    regress.configure_vpe(n_mab, lm_aw, units)
    # WP47: the WP45 memories (INFO: L1BM 2,048 / L2BM 32,768) choose the probe and the cache (run.py
    # configure_unit_depths; the workers do the same from cfg["depth"], hwcheck.configure)
    mem = hwcheck.unit_defines(inf.space_depth.get(mnhost.SPACES["L1BM"], 0),
                               inf.space_depth.get(mnhost.SPACES["L2BM"], 0))
    if mem:
        regress.configure_unit_depths(mem)
    tag = rtl_tag(units, fpalu, mau, bfn, replica)
    exp = rtl_expectation(tag)
    if a.quick:
        committed = simexec.committed_table(regress.BUILD, tag)
        prev = simexec.read_table(committed) if committed and committed.exists() else exp
        sel = simexec.quick_rows([{"path": p, "groups": rows.get(p, {}).get("groups", "")} for p in paths], prev, {})
        paths = [r["path"] for r in sel]
    use_hash = inf.has_hash and not a.full_read
    cfg = {"n_mab": n_mab, "lm_aw": lm_aw, "units": units, "topo": list(inf.topo),
           "depth": mnhost.space_depths(mnhost.SpaceMap(inf)), "max_n": inf.pbuf // 8, "replica": bool(replica),
           "tag": tag}
    if a.baud and a.baud != 1000000:
        dev.set_baud(a.baud)
    inf = dev.info(refresh=True)
    mode = ("hash (HASH_MEM: the d gets compared on the board, ranges that differ read)" if use_hash else
            "full read" + ("" if a.full_read else " (the design has no HASH_MEM)"))
    log(f"# hwrun vpe {time.strftime('%Y-%m-%d %H:%M:%S')}: design 0x{inf.design_id:02x}, {inf.clk_hz} Hz, "
        f"{inf.baud:.0f} baud, imem {inf.imem_depth}, topo {inf.topo}, LM {lm_lw}, "
        f"units {['none', 'L1BM / L2BM / MV', 'L1BM'][units]}, "
        f"FPALU={fpalu} MAU={mau} BFN={bfn} REPLICA={replica}, rtl table {regress.BUILD.name}/results{tag}.tsv "
        f"and {getattr(simexec.committed_table(regress.BUILD, tag), 'name', '-')} ({len(exp)} rows), {len(paths)} "
        f"programs{' (--quick)' if a.quick else ''}; {mode}; window {a.window}, "
        f"{a.jobs} workers")

    pool = cf.ProcessPoolExecutor(max_workers=a.jobs)
    ahead = max(4, 2 * a.jobs)
    preps: dict = {}
    pending: dict = {}           # index -> future of the classification, or the finished res
    results: list = [None] * len(paths)
    nxt_log = [0]
    totals = {"cmds": 0, "words": 0, "miss": 0, "read_words": 0, "cached": 0, "board": 0.0}

    def submit_prep(i):
        if i < len(paths) and i not in preps:
            preps[i] = pool.submit(hwcheck.prepare, paths[i], cfg, not a.no_cache, use_hash)

    def finish(i, res):
        e = exp.get(res["path"])
        if e is None:
            res["vs_rtl"] = "no rtl result"
        else:
            ecls = e.get("cls", e["result"]) if not replica else e["result"]
            same = res["cls"] == ecls and (res["cls"].startswith("pass") or
                                           res["detail"].split(" at word")[-1][:12] == e["detail"].split(" at word")[-1][:12])
            res["vs_rtl"] = "as rtl" if same else f"rtl: {ecls} {e['detail']}".strip()
        results[i] = res

    def flush_log(block=False):
        while nxt_log[0] < len(paths):
            i = nxt_log[0]
            p = pending.get(i)
            if p is None:
                return
            if isinstance(p, cf.Future):
                if not block and not p.done():
                    return
                try:
                    res = p.result()
                except Exception as ex:                       # noqa: BLE001
                    res = dict(pending_res[i], result="error", cls="error", detail=f"compare: {ex!r}")
                finish(i, res)
            res = results[i]
            h = res.get("hash")
            hx = (f" hash {h['cmds']} cmds {h['miss']} miss {h['read_words']} lw read" if isinstance(h, dict)
                  else "")
            log(f"[{i + 1}/{len(paths)}] {res['cls']:<24} {res['vs_rtl']:<8} {res['words']!s:>4} words "
                f"{res['steps']:>5} steps {res['compared']:>6} lw {res['seconds']:>7.2f} s  {res['path']} "
                f"{res['detail']}{hx}")
            nxt_log[0] += 1

    pending_res: dict = {}
    t0 = time.monotonic()
    for i in range(min(len(paths), ahead)):
        submit_prep(i)
    for i, p in enumerate(paths):
        submit_prep(i + ahead)
        row = rows.get(p, {})
        try:
            prep = preps.pop(i).result()
        except Exception as ex:                                 # noqa: BLE001
            res = dict(new_res(p, row), result="error", cls="error", detail=f"prepare: {ex!r}")
            finish(i, res)
            pending[i] = res
            flush_log()
            continue
        totals["cached"] += bool(prep.get("cached"))
        try:
            res, r = board_run(dev, prep, row, bool(replica), prep.get("plan"))
        except (mnhost.ProtocolError, mnhost.DeviceError) as ex:
            res, r = dict(new_res(p, row), result="error", cls="error", detail=str(ex)), None
            dev.link.flush_input(0.1)
        totals["board"] += res["seconds"]
        h = res.get("hash")
        if isinstance(h, dict):
            for k in ("cmds", "words", "miss", "read_words"):
                totals[k] += h[k]
        if r is None:
            finish(i, res)
            pending[i] = res
        elif use_hash and r.stats.get("hash") != "unsupported":
            pending_res[i] = res
            # hwcheck (an importable module: the workers are spawned processes)
            pending[i] = pool.submit(hwcheck.classify, p, res, cfg, r.outcome, None, not a.no_cache)
        else:
            finish(i, hwcheck.classify(p, res, cfg, records=r.records))
            pending[i] = results[i]
        flush_log()
    st = dev.status()
    if a.baud and a.baud != 1000000:
        try:
            dev.set_baud(1000000)
        except mnhost.ProtocolError:
            pass
    t_board = time.monotonic() - t0
    flush_log(block=True)
    pool.shutdown()
    last = dev.link.stats.get("last_error")
    log(f"# {len(paths)} programs in {time.monotonic() - t0:.0f} s (the board loop {t_board:.0f} s, the board "
        f"{totals['board']:.0f} s); link: crc_err {st.crc_err} frame_err {st.frame_err} overrun {st.overrun} "
        f"timeout {st.timeout}, host retries {dev.link.stats['retries']}" + (f" (last: {last})" if last else "")
        + (f"; hashes: {totals['cmds']} HASH_MEM of {totals['words']} long words, {totals['miss']} not matched, "
           f"{totals['read_words']} long words read, {totals['cached']} plans cached" if use_hash else ""))
    npass = sum(1 for r in results if r["cls"].startswith("pass"))
    nas = sum(1 for r in results if r["vs_rtl"] == "as rtl")
    log(f"# pass {npass}/{len(results)} (official or the zero-rule Rust run); as the RTL simulation "
        f"{nas}/{len(results)}; total {time.monotonic() - t_start:.0f} s")
    if a.output:
        with open(a.output, "w", encoding="utf-8", newline="\n") as f:
            f.write("\t".join(COLS) + "\n")
            for r in results:
                f.write("\t".join(str(r.get(c, "")) for c in COLS) + "\n")
    return 0 if nas == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
