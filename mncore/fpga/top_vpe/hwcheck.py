"""The host-side work of the board regression of the virtual PEs (WP44), in worker processes: the plan of the
hashed d get ranges before a program runs, and the comparison after it. Used by hwrun.py (also for M3).

- prepare(path, cfg): the program (official.asm) and its ReadPlan (mnhost.plan_reads) with the official dump
  and the zero-rule Rust run (not with REPLICA) as the candidates. Cached in the job directory
  (hwplan<tag>.pkl, keyed by the inputs), so that a second run does not read the dumps again.
- classify(path, res, cfg, outcome=None, records=None): the d get records (rebuilt from the plan and the
  board's outcome, or the records of a full read) compared as run.py --vpe compares the RTL: the official
  cut to the implemented units, then the Rust run (pass b / pass c / mismatch), and hw.ndmp when it is not a
  pass. The same function decides for both kinds of run, so --full-read and the hashes are classified alike.
"""
from __future__ import annotations

import hashlib
import json
import pickle
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "mncore" / "sim" / "regress"))
sys.path.insert(0, str(ROOT / "mncore" / "tools" / "host"))
import run as regress  # noqa: E402  (also: goldenlib, ndmp, mnhost)
import mnhost  # noqa: E402
import ndmp  # noqa: E402

_CONFIGURED = [None]


def configure(cfg: dict) -> None:
    """cfg: n_mab, lm_aw, units (run.py configure_vpe), topo, depth (mnhost.space_depths of the device),
    max_n (HASH_MEM long words per command), replica, tag (the RTL table's tag, also the cache's)."""
    dep = cfg.get("depth", {})
    mem = tuple(unit_defines(dep.get("L1BM", 0), dep.get("L2BM", 0)))
    key = (cfg["n_mab"], cfg["lm_aw"], cfg["units"], mem)
    if _CONFIGURED[0] != key:
        regress.configure_vpe(*key[:3])
        # WP47: the WP45 memories (L1BM 2,048 / L2BM 32,768 in INFO) choose the probe and the cache directory
        if mem:
            regress.configure_unit_depths(list(mem))
        _CONFIGURED[0] = key


def unit_defines(l1bm: int, l2bm: int) -> list:
    """run.py's defines of the device's L1BM / L2BM depths (WP45's unit_depth_defines; [] for M3's)."""
    f = getattr(regress, "unit_depth_defines", None)
    return f(l1bm, l2bm) if f else []


def job_dir(path: str) -> Path:
    return regress.BUILD / regress.prog_name(path)


def _cache_key(job: Path, cfg: dict) -> str:
    h = hashlib.sha1()
    h.update((job / "official.asm").read_bytes())
    for f in ("official.ndmp", "rust.ndmp", "rust.status"):
        p = job / f
        st = p.stat() if p.exists() else None
        h.update(f"{f}:{st.st_size if st else -1}:{st.st_mtime_ns if st else -1}".encode())
    h.update(json.dumps({"topo": list(cfg["topo"]), "depth": cfg["depth"], "max_n": cfg["max_n"],
                         "replica": cfg["replica"], "plan": mnhost.PLAN_VERSION}, sort_keys=True).encode())
    return h.hexdigest()


def _sources(job: Path, replica: bool) -> list:
    off, _ = ndmp.read(str(job / "official.ndmp"))
    out = [("official", off)]
    rst = (job / "rust.status").read_text().strip() if (job / "rust.status").exists() else "missing"
    if not replica and rst == "ok":
        rd, _ = ndmp.read(str(job / "rust.ndmp"))
        out.append(("rust", rd))
    return out


def load_plan(path: str, cfg: dict, use_cache: bool = True):
    """(prog, plan with the candidates' values, cached?) of a program whose official run is ok."""
    configure(cfg)
    job = job_dir(path)
    cache = job / f"hwplan{cfg['tag']}.pkl"
    key = _cache_key(job, cfg)
    if use_cache and cache.exists():
        try:
            with open(cache, "rb") as f:
                k, prog, plan = pickle.load(f)
            if k == key:
                return prog, plan, True
        except Exception:                                   # noqa: BLE001  (a stale or broken cache)
            pass
    prog = mnhost.parse_asm((job / "official.asm").read_text(encoding="utf-8"))
    plan = mnhost.plan_reads(prog, mnhost.Topology(tuple(cfg["topo"])), cfg["depth"],
                             _sources(job, cfg["replica"]), cfg["max_n"])
    if use_cache:
        tmp = cache.with_suffix(".tmp")
        with open(tmp, "wb") as f:
            pickle.dump((key, prog, plan), f, protocol=pickle.HIGHEST_PROTOCOL)
        tmp.replace(cache)
    return prog, plan, False


def prepare(path: str, cfg: dict, use_cache: bool = True, with_plan: bool = True) -> dict:
    """In a worker before the board run: the parsed program and the plan without the values (or no plan:
    the full read)."""
    configure(cfg)
    job = job_dir(path)
    st = regress.gl.read_status(job)
    if st != "ok":
        return {"path": path, "official": st}
    if not with_plan:
        return {"path": path, "official": st,
                "prog": mnhost.parse_asm((job / "official.asm").read_text(encoding="utf-8"))}
    prog, plan, cached = load_plan(path, cfg, use_cache)
    return {"path": path, "official": st, "prog": prog, "plan": plan.stripped(), "cached": cached}


def compare(job: Path, path: str, res: dict, records: dict, replica: bool) -> dict:
    """The d get records of the board against the official dump and the Rust run (the comparison of
    hwrun.run_one before WP44, unchanged): sets result, cls, compared and adds to detail."""
    hw = dict(records)
    off, _ = ndmp.read(str(job / "official.ndmp"))
    a = regress.keep_records(off)
    b = regress.keep_records(hw)
    mism, only_a, only_b = regress.diff(a, b)
    res["compared"] = len(a.keys() & b.keys())
    if mism or only_a or only_b:
        sp = sorted({k[0] for k in mism + only_a + only_b})
        res["result"] = "mismatch(" + ",".join(sp) + ")"
        res["detail"] += f"{len(mism)} differ, {len(only_a)} only official, {len(only_b)} only board"
    else:
        res["result"] = "pass"
    if replica:
        res["cls"] = res["result"]
        return res
    tmp: dict = {}
    regress.m2_compare(tmp, job, a, b, "_hw")
    res["cls"] = tmp.get("cls", res["result"])
    if not res["cls"].startswith("pass"):
        (job / "hw.ndmp").write_text(ndmp.dumps(hw, {"producer": "board mn_top_vpe", "src": path}),
                                     encoding="utf-8")
    res["detail"] += f" rust {tmp.get('rust')} off_rust {tmp.get('off_rust')} vs_rust {tmp.get('vs_rust')}"
    return res


def classify(path: str, res: dict, cfg: dict, outcome: dict | None = None, records: dict | None = None,
             use_cache: bool = True) -> dict:
    """In a worker after the board run (or in the main process for --full-read): the classification."""
    configure(cfg)
    job = job_dir(path)
    if records is None:
        prog, plan, _ = load_plan(path, cfg, use_cache)
        records = mnhost.rebuild_records(prog, mnhost.Topology(tuple(cfg["topo"])), cfg["depth"], plan, outcome)
    return compare(job, path, res, records, cfg["replica"])
