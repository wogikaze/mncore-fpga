"""Simulator backends and scheduling of the corpus regression (WP43), used by run.py.

- Backends: `iverilog` (iverilog + vvp, the public fallback) and `verilator` (mncore/sim/verilator/vl.py: a cached
  Verilator build of tb_core and a persistent runner on Linux / in WSL). `auto` is verilator when vl.available().
- Scheduling: the programs run in worker processes (the comparison of the 64-PE probes is Python work that the
  GIL would serialise), the longest first: the seconds of the previous run of the same configuration and backend
  (BUILD/times<tag>.<backend>.tsv), else its clocks (BUILD/results<tag>.tsv, then the committed table), else first.
- --quick: per corpus group and per result class of the committed table, the program with the fewest clocks.
- Caches (WP42b): missing_cache / report_missing find the programs whose official or Rust results are not cached
  (run.py --skip-official / --skip-rust / --check-cache then stop with MISSING_CACHE instead of failing them all).
"""
from __future__ import annotations

import concurrent.futures as cf
import csv
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "mncore" / "sim" / "verilator"))
import vl  # noqa: E402


def default_jobs() -> int:
    return max(1, (os.cpu_count() or 4) - 2)


@dataclass(frozen=True)
class Sim:
    """A compiled tb_core: backend 'iverilog' (path = the .vvp) or 'verilator' (path = the Linux path of Vtb)."""
    backend: str
    path: str


class Timeout(Exception):
    pass


def choose(name: str, log=print) -> str:
    if name in ("iverilog", "verilator"):
        if name == "verilator" and not vl.available():
            raise SystemExit(f"--sim verilator: {vl.info().get('error')}")
        return name
    if vl.available():
        return "verilator"
    log(f"[sim] verilator not available ({vl.info().get('error')}): iverilog")
    return "iverilog"


def compile_sim(backend: str, files: list, cfg: dict, defines: list, out_dir: Path, log, jobs=None) -> Sim:
    """Compiles the testbench cfg['top'] of `files` with the defines."""
    if backend == "verilator":
        b = vl.build(files, cfg["top"], defines, cfg["incdir"], log=log, jobs=jobs)
        return Sim("verilator", b.path)
    vvp = out_dir / ("sim" + "".join(f"_{d.replace('=', '')}" for d in defines) + ".vvp")
    cmd = ["iverilog", "-g2012", "-Wall", "-Wno-timescale", "-o", str(vvp)]
    cmd += [f"-D{d}" for d in defines]
    cmd += [f"-I{d}" for d in cfg["incdir"]] + ["-s", cfg["top"]] + files
    t = time.time()
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if r.returncode != 0:
        sys.stderr.write(r.stdout + r.stderr)
        raise SystemExit("iverilog failed")
    log(f"[rtl] compiled tb_core (iverilog, {time.time() - t:.0f} s)")
    return Sim("iverilog", str(vvp))


def simulate(sim, script: Path, plusargs: list, timeout: int):
    """Runs tb_core on the script. Returns (returncode, stdout, cpu seconds or None); raises Timeout."""
    if not isinstance(sim, Sim):
        sim = Sim("iverilog", str(sim))          # a .vvp path (run.py --vvp, older callers)
    if sim.backend == "verilator":
        try:
            rel = script.resolve().relative_to(ROOT).as_posix()
        except ValueError:
            rel = vl.lpath(script)
        r = vl.run(sim.path, [f"+script={rel}"] + plusargs, timeout=timeout)
        if r.timeout:
            raise Timeout()
        return r.rc, r.stdout, r.cpu
    try:
        r = subprocess.run(["vvp", "-n", sim.path, f"+script={script.as_posix()}"] + plusargs, cwd=ROOT,
                           capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise Timeout()
    return r.returncode, r.stdout, None


# ------------------------------------------------------------------------------------------------ order
def read_table(path: Path) -> dict:
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        return {r["path"]: r for r in csv.DictReader(f, delimiter="\t")}


# the committed result tables of the configurations (BUILD directory name, results tag)
COMMITTED = {("build", ""): "results.tsv", ("mab", ""): "results_mab.tsv", ("mab", "_TB_MAT1_mat"): "results_mat.tsv",
             ("m2", ""): "results_m2.tsv", ("m2", "_TB_REPLICA1"): "results_m2_replica.tsv",
             ("m2", "_TB_FPALU0_TB_MAU0_TB_BFN0"): "results_m2_board.tsv",
             ("m2", "_TB_FPALU0_TB_MAU0_TB_BFN0_TB_REPLICA1"): "results_m2_board_replica.tsv",
             ("vpe1_lm11", ""): "results_vpe1.tsv", ("vpe16_lm11", ""): "results_vpe16.tsv",
             ("vpe16_lm11", "_TB_UX3"): "results_vpe16_ux3.tsv",
             ("vpe16_lm11", "_TB_UX3_TB_VMAT1_mat"): "results_m4mat.tsv",     # WP46
             ("vpe16_lm11_l1aw11_l2aw15", "_TB_UX3_TB_L2SD1_TB_L1AW11"): "results_m4l2.tsv",    # WP45
             ("vpe16_lm11_l1aw11_l2aw15", "_TB_UX3_TB_L2SD1_TB_L1AW11_TB_VMAT1"): "results_m4.tsv",   # WP47 (M4)
             # (the board tools name the RTL table of a device with all the units by tag "": M3 uses vpe16's, the same
             # results; a device with the WP45 memories (INFO: L1BM 2,048, L2BM 32,768) uses m4l2's)
             ("vpe16_lm11_l1aw11_l2aw15", ""): "results_m4l2.tsv"}


def committed_table(build: Path, tag: str):
    """The committed table of the configuration (mncore/sim/regress/results*.tsv), or None."""
    name = COMMITTED.get((build.name, tag))
    return HERE / name if name else None


def times_file(build: Path, tag: str, backend: str) -> Path:
    return build / f"times{tag}.{backend}.tsv"


def estimates(rows, build: Path, tag: str, backend: str, committed: Path = None) -> dict:
    """Expected seconds per path (larger = longer); None when unknown."""
    secs = {p: float(r["seconds"]) for p, r in read_table(times_file(build, tag, backend)).items()
            if r.get("seconds") not in (None, "")}
    clocks = {}
    for t in ([committed] if committed else []) + [build / f"results{tag}.tsv"]:
        for p, r in read_table(t).items():
            try:
                clocks[p] = int(r.get("clocks") or 0)
            except ValueError:
                pass
    out = {}
    for r in rows:
        p = r["path"]
        out[p] = secs.get(p, (clocks[p] * 1e-4 if p in clocks else None))
    return out


def longest_first(rows, est: dict):
    """Unknown first (they may be long), then by the estimate, longest first."""
    return sorted(rows, key=lambda r: (est.get(r["path"]) is not None, -(est.get(r["path"]) or 0.0), r["path"]))


def quick_rows(rows, prev: dict, est: dict, per: int = 1):
    """Per corpus group and per result class (of the previous table prev: path -> row), the `per` shortest
    programs: by the clocks of the previous table (the same set on every machine), else by the estimate, else
    by the path. Without a previous table: per group only."""
    def length(p):
        try:
            return (0, int(prev[p]["clocks"] or 0))
        except (KeyError, ValueError):
            return (1, est.get(p) if est.get(p) is not None else 1e9)
    pick = {}
    for r in rows:
        p = r["path"]
        keys = [("g", r.get("groups", ""))]
        if p in prev:
            cls = prev[p].get("cls") or prev[p].get("result", "")
            keys.append(("c", cls.split("(")[0].strip()))
        for k in keys:
            pick.setdefault(k, []).append((length(p), p))
    chosen = set()
    for k, lst in pick.items():
        for _, p in sorted(lst)[:per]:
            chosen.add(p)
    return [r for r in rows if r["path"] in chosen]


def write_times(build: Path, tag: str, backend: str, results: list) -> None:
    """Merges the seconds of this run into BUILD/times<tag>.<backend>.tsv."""
    f = times_file(build, tag, backend)
    old = read_table(f)
    for r in results:
        if r.get("seconds"):
            old[r["path"]] = {"path": r["path"], "seconds": str(r["seconds"]), "cpu": str(r.get("cpu", ""))}
    f.write_text("path\tseconds\tcpu\n" + "".join(f"{p}\t{v['seconds']}\t{v.get('cpu', '')}\n"
                                                for p, v in sorted(old.items())), encoding="utf-8", newline="\n")


# ------------------------------------------------------------------------------------------------ caches
MISSING_CACHE = 3        # exit status of run.py / all.py when cached official / Rust results are missing (WP42b)


def _status(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace").strip() if path.exists() else ""


def missing_cache(rows, build: Path, name_of, official: bool = True, rust: bool = False) -> list:
    """The programs of `rows` whose cached results are not in build/<name_of(path)>/ (WP42b): [(path, what)].
    official: `status`, and for a program the official ran (status ok) also official.asm and official.ndmp.
    rust (M2 / VPE configurations): rust.status (and rust.ndmp when it is ok) of the programs the official ran
    (the others are not simulated)."""
    out = []
    for r in rows:
        job = build / name_of(r["path"])
        st = _status(job / "status")
        if official:
            if not st:
                out.append((r["path"], "official"))
                continue
            if st == "ok" and not ((job / "official.asm").exists() and (job / "official.ndmp").exists()):
                out.append((r["path"], "official (incomplete: no official.asm / official.ndmp)"))
                continue
        if rust and st == "ok":
            rs = _status(job / "rust.status")
            if not rs or (rs == "ok" and not (job / "rust.ndmp").exists()):
                out.append((r["path"], "rust"))
    return out


def cache_command(config_args: list) -> str:
    """The command that makes the cached results of a configuration (run.py without --skip-official / --skip-rust;
    --official-only stops before the RTL)."""
    return " ".join(["python", "mncore/sim/regress/run.py"] + list(config_args) + ["--official-only"])


def report_missing(missing: list, build: Path, command: str, log=print, show: int = 20) -> None:
    """Lists the programs without cached results and how to make the cache (WP42b)."""
    try:
        where = build.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        where = str(build)
    kinds = {}
    for _, w in missing:
        k = w.split()[0]
        kinds[k] = kinds.get(k, 0) + 1
    log(f"[cache] MISSING: {len(missing)} programs have no cached results in {where}/ "
        f"({', '.join(f'{k} {n}' for k, n in sorted(kinds.items()))}); without them every program would count as "
        f"failed, so nothing was simulated")
    for p, w in missing[:show]:
        log(f"[cache]   {w:<8} {p}")
    if len(missing) > show:
        log(f"[cache]   ... and {len(missing) - show} more")
    log("[cache] make the cache once: run.py without --skip-official / --skip-rust (the official tools in WSL and "
        "cargo for the reduced-topology Rust simulator, docs/tools.md), e.g.")
    log(f"[cache]   {command}")
    log("[cache] or copy mncore/sim/regress/build/ from a checkout that has it")


# ------------------------------------------------------------------------------------------------ pool
def run_pool(fn, rows, args: tuple, jobs: int, init, initargs: tuple, on_result, threads: bool = False):
    """Runs fn(row, *args) for each row on `jobs` worker processes (initializer init(*initargs)), calling
    on_result(i, res) in completion order. threads: worker threads instead (no initializer)."""
    if threads:
        ex = cf.ThreadPoolExecutor(max_workers=jobs)
    else:
        ex = cf.ProcessPoolExecutor(max_workers=jobs, initializer=init, initargs=initargs)
    with ex:
        futs = [ex.submit(fn, r, *args) for r in rows]
        for i, fu in enumerate(cf.as_completed(futs), 1):
            on_result(i, fu.result())
