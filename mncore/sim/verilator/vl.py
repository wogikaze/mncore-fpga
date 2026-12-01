#!/usr/bin/env python3
"""Verilator backend of the testbench simulations (WP43): cached builds and a persistent runner, on Linux or,
from Windows, in WSL (Windows has no C++ compiler).

    python mncore/sim/verilator/vl.py check                      Verilator, the C++ compiler, the cache
    python mncore/sim/verilator/vl.py build <unit> [-D N=V ...]  build the unit's testbench (files.txt)
    python mncore/sim/verilator/vl.py run <unit> [-D N=V ...] [+plusarg ...]
                                                                 build and run it (the verdict like simrun.py)

Build: `verilator --binary --timing` of the files of mncore/sim/tb/<unit>/files.txt (top, incdir, define) with
every directory of mncore/rtl and mncore/fpga/recipes as a library (-y): Verilator resolves the modules of
generate branches that the configuration does not elaborate, iverilog does not need them. The binary is kept in
$HOME/.cache/nano20k/verilator/<key>/Vtb (Linux / WSL side), the key being the hash of the Verilator version, the
flags, the defines and the contents of every source and library file; a build of the same key waits for the
other one (flock) and then uses it.

Settings (environment of the Windows / Linux side):
  NANO20K_VERILATOR   the verilator script on the Linux side (default: the newest
                      ~/opt/oss-cad-suite*/oss-cad-suite/bin/verilator, then `verilator` on PATH outside the Windows drives)
  NANO20K_WSL_DISTRO  the WSL distribution (default Ubuntu)
  NANO20K_VL_CACHE    the cache directory on the Linux side (default $HOME/.cache/nano20k/verilator)
  NANO20K_VL_OPT      the C++ optimisation of the model (default -O2; part of the key)
  NANO20K_VL_JOBS     the parallel jobs of a build (default: the cores of the Linux side)
  NANO20K_VL_CCACHE   0: the builds do not use ccache (to time a build after an RTL change)
  NANO20K_VL_PLUSARGS more plusargs of every run (e.g. +verilator+rand+reset+2 +verilator+seed+7)

docs/tools.md has the installation (OSS CAD Suite for Linux under ~/opt in WSL, no sudo).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "mncore" / "tools"))
import sitepaths  # noqa: E402  (WP42b: the paths of the machine; NANO20K_WSL_MOUNT)

DISTRO = os.environ.get("NANO20K_WSL_DISTRO", "Ubuntu")
CACHE = os.environ.get("NANO20K_VL_CACHE", "$HOME/.cache/nano20k/verilator")
OPT = os.environ.get("NANO20K_VL_OPT", "-O2")
# the library directories (-y): the modules of the generate branches a configuration does not elaborate
LIB_GLOBS = ["mncore/rtl/*", "mncore/fpga/recipes"]
SRC_EXT = (".v", ".vh", ".sv", ".svh")
# Verilator flags (part of the key). 2-state: the regs that no reset sets start at 0 (--x-initial unique with
# the default +verilator+rand+reset+0); +verilator+rand+reset+2 +verilator+seed+N randomises them instead.
# -UVERILATOR: the sources take the branches that iverilog simulates (the `VERILATOR branches of the RTL are lint
# views: sdr_gw_pll has plain wires there, and the SDRAM chip model then sees hold violations); TB_VERILATOR marks
# the Verilator-only code of the testbenches (tb_sdmem's iverilog-equal $random).
FLAGS = ["--binary", "--timing", "-O3", "--x-assign", "unique", "--x-initial", "unique", "-Wno-fatal",
         "-Wno-lint", "-Wno-style", "-Wno-TIMESCALEMOD", "--output-split", "4000", "--output-split-cfuncs", "4000",
         "-UVERILATOR", "-DTB_VERILATOR=1"]


def native() -> bool:
    """True on Linux (Verilator runs here), False on Windows (it runs in WSL)."""
    return os.name != "nt"


def lpath(p) -> str:
    """The path as the Linux side sees it (from Windows: under the WSL mount point that wslpath reports, or
    NANO20K_WSL_MOUNT; mncore/tools/sitepaths.py)."""
    p = Path(p).resolve()
    if native():
        return str(p)
    if not re.match(r"^([A-Za-z]):/", p.as_posix()):
        raise ValueError(f"not a drive path: {p}")
    return sitepaths.to_wsl(p, resolve=False)


def linux_cmd(argv: list) -> list:
    return list(argv) if native() else ["wsl", "-d", DISTRO, "--"] + list(argv)


def wsl_text(b: bytes) -> str:
    """Output of wsl.exe or the Linux side as printable ASCII (wsl.exe writes its own errors in UTF-16)."""
    s = b.decode("utf-16-le", "replace") if b.count(0) > len(b) // 4 else b.decode("utf-8", "replace")
    return " ".join(s.encode("ascii", "replace").decode("ascii").split())


def bash(script: str, timeout=None) -> subprocess.CompletedProcess:
    """Runs a bash script on the Linux side (fed on stdin: `wsl ... bash -lc '...'` mangles $ variables)."""
    return subprocess.run(linux_cmd(["bash", "-s"]), input=script.encode("utf-8"), capture_output=True,
                          timeout=timeout)


# ------------------------------------------------------------------------------------------------ discovery
_info = None
_info_lock = threading.Lock()

FIND = r"""
# the Windows directories of PATH (the drives under the WSL mount point) are slow to search and hold
# the Windows tools: leave them out
W=$(wslpath -u 'C:/' 2>/dev/null) && W=${W%/} && W=${W%/*}/ || W=
[ -z "$W" ] || PATH=$(printf '%s' "$PATH" | tr ':' '\n' | grep -v "^$W[A-Za-z]/" | paste -sd: -)
for v in "$NANO20K_VERILATOR" $(ls -d $HOME/opt/oss-cad-suite*/oss-cad-suite/bin/verilator 2>/dev/null | sort -r) \
         $(command -v verilator); do
  case "$v" in "") continue;; esac
  if [ -n "$W" ]; then case "$v" in "$W"[A-Za-z]/*) continue;; esac; fi
  if [ -x "$v" ]; then
    echo "VERILATOR $v"
    echo "VERSION $("$v" --version 2>/dev/null)"
    echo "CXX $(command -v g++ || command -v clang++)"
    echo "CCACHE $(command -v ccache)"
    echo "NPROC $(nproc)"
    exit 0
  fi
done
echo "NONE"
"""


def info() -> dict:
    """{'verilator', 'version', 'cxx', 'ccache', 'nproc'} of the Linux side, or {'error': ...}."""
    global _info
    with _info_lock:
        if _info is not None:
            return _info
        if not native() and shutil.which("wsl") is None:
            _info = {"error": "no WSL (wsl.exe)"}
            return _info
        env = f'NANO20K_VERILATOR={shlex.quote(os.environ.get("NANO20K_VERILATOR", ""))}\n'
        d = {}
        for attempt in range(3):          # a start of WSL can fail when many start at once: try again
            try:
                r = bash(env + FIND, timeout=60)
            except (OSError, subprocess.TimeoutExpired) as e:
                _info = {"error": f"cannot start the Linux side: {e}"}
                continue
            out = r.stdout.decode("utf-8", "replace")
            d = {}
            for line in out.splitlines():
                k, _, v = line.partition(" ")
                d[k.lower()] = v.strip()
            if "verilator" in d or "none" in d:
                break
            _info = {"error": f"no answer from the Linux side: {wsl_text(r.stdout + r.stderr)[-300:]}"}
        else:
            return _info
        if "verilator" not in d:
            _info = {"error": "no Verilator on the Linux side (docs/tools.md)"}
        elif not d.get("cxx"):
            _info = {"error": "no C++ compiler on the Linux side"}
        else:
            m = re.search(r"Verilator (\d+)\.(\d+)", d.get("version", ""))
            if not m or (int(m.group(1)), int(m.group(2))) < (5, 30):
                d["error"] = f"Verilator 5.030 or newer is needed (--timing, the lint codes of the RTL): {d.get('version')}"
            _info = d
        return _info


def available() -> bool:
    return "error" not in info()


# ------------------------------------------------------------------------------------------------ build
@dataclass
class Binary:
    path: str           # Linux path of the executable
    key: str
    cached: bool
    seconds: float


def lib_dirs() -> list:
    out = []
    for g in LIB_GLOBS:
        out += sorted(p for p in ROOT.glob(g) if p.is_dir())
    return out


def rel(p) -> str:
    p = Path(p)
    if not p.is_absolute():
        return p.as_posix()
    try:
        return p.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return lpath(p)


def source_key(files: list, incdirs: list, defines: list, top: str, extra_flags=()) -> str:
    """The cache key: Verilator version, flags, defines, top and the contents of all sources."""
    h = hashlib.sha256()
    for s in [info().get("version", ""), OPT, top] + FLAGS + list(extra_flags) + ["D" + d for d in defines]:
        h.update(s.encode() + b"\0")
    seen = []
    for f in files:
        seen.append(ROOT / f if not Path(f).is_absolute() else Path(f))
    for d in list(incdirs) + lib_dirs():
        d = ROOT / d if not Path(d).is_absolute() else Path(d)
        seen += sorted(p for p in d.iterdir() if p.suffix in SRC_EXT)
    for i, p in enumerate(seen):
        h.update(f"{i < len(files)}:{rel(p)}\0".encode())
        h.update(p.read_bytes())
    return h.hexdigest()[:20]


def build(files: list, top: str, defines=(), incdirs=(), log=print, jobs=None, extra_flags=()) -> Binary:
    """Builds (or finds in the cache) the Verilator model of the testbench `top` made of `files` (relative to
    the repository root or absolute)."""
    inf = info()
    if "error" in inf:
        raise RuntimeError(inf["error"])
    defines = list(defines)
    key = source_key(files, incdirs, defines, top, extra_flags)
    jobs = jobs or int(os.environ.get("NANO20K_VL_JOBS") or 0) or max(1, int(inf.get("nproc") or os.cpu_count() or 4))
    args = [inf["verilator"]] + FLAGS + list(extra_flags) + ["--top-module", top, "-o", "Vtb", "-j", str(jobs)]
    args += ["-MAKEFLAGS", f"OPT_FAST={OPT}", "-MAKEFLAGS", f"OPT_SLOW=-O1", "-MAKEFLAGS", f"OPT_GLOBAL={OPT}"]
    args += [f"-I{rel(d)}" for d in incdirs]
    for d in lib_dirs():
        args += ["-y", rel(d)]
    args += [f"-D{d}" for d in defines] + [rel(f) for f in files]
    cmd = " ".join(shlex.quote(a) for a in args) + ' -Mdir "$T"'
    script = f"""set -e
W=$(wslpath -u 'C:/' 2>/dev/null) && W=${{W%/}} && W=${{W%/*}}/ || W=
[ -z "$W" ] || PATH=$(printf '%s' "$PATH" | tr ':' '\\n' | grep -v "^$W[A-Za-z]/" | paste -sd: -)
C={CACHE}
mkdir -p "$C"
exec 9>"$C/{key}.lock"
flock 9
if [ -x "$C/{key}/Vtb" ]; then echo "CACHED $C/{key}/Vtb"; exit 0; fi
T=$(mktemp -d "$C/tmp.{key}.XXXXXX")
cd {shlex.quote(lpath(ROOT))}
export OBJCACHE={'' if os.environ.get('NANO20K_VL_CCACHE') == '0' else '$(command -v ccache || true)'}
printf '%s\\n' {shlex.quote(cmd)} > "$T/cmd.txt"
if ! {cmd} > "$T/build.log" 2>&1; then
  tail -60 "$T/build.log"; echo "BUILD FAILED (log $T/build.log)"; exit 1
fi
find "$T" -mindepth 1 -maxdepth 1 ! -name Vtb ! -name build.log ! -name cmd.txt -exec rm -rf {{}} +
rm -rf "$C/{key}"
mv "$T" "$C/{key}"
echo "BUILT $C/{key}/Vtb"
"""
    t = time.time()
    for attempt in range(3):
        r = bash(script, timeout=3600)
        out = r.stdout.decode("utf-8", "replace")
        m = re.search(r"^(CACHED|BUILT) (\S+)$", out, flags=re.MULTILINE)
        if m or "BUILD FAILED" in out:
            break
        time.sleep(2.0 + 3.0 * attempt)       # WSL did not start the script (e.g. Wsl/Service/0x8007274c): again
    if r.returncode != 0 or not m:
        sys.stderr.write(out + r.stderr.decode("utf-8", "replace"))
        raise RuntimeError(f"verilator build of {top} failed")
    b = Binary(m.group(2), key, m.group(1) == "CACHED", time.time() - t)
    log(f"[verilator] {'cached' if b.cached else 'built'} {top} {' '.join('-D' + d for d in defines)} "
        f"({b.seconds:.0f} s, {key})")
    return b


def build_unit(unit: str, defines=(), log=print, jobs=None, files=None, keep_unit_defines=True) -> Binary:
    """Builds the testbench of a simrun unit (files.txt), with the unit's defines (then `defines`, which replace
    those of the same name)."""
    sys.path.insert(0, str(ROOT / "mncore" / "tools"))
    import simrun
    ufiles, cfg = simrun.parse_files(unit)
    given = {d.split("=", 1)[0] for d in defines}
    udefs = [d for d in cfg.get("define", []) if d.split("=", 1)[0] not in given] if keep_unit_defines else []
    return build(files or ufiles, cfg["top"], udefs + list(defines), cfg["incdir"], log=log, jobs=jobs)


# ------------------------------------------------------------------------------------------------ run
@dataclass
class Result:
    rc: int
    stdout: str
    stderr: str
    wall: float
    cpu: float
    timeout: bool


class Runner:
    """A vlpool.py process on the Linux side that runs one simulation at a time for this client."""

    def __init__(self):
        self.p = subprocess.Popen(linux_cmd(["python3", lpath(HERE / "vlpool.py")]), stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, bufsize=0)

    def run(self, argv: list, cwd=None, timeout=None) -> Result:
        job = {"argv": list(argv), "cwd": cwd or lpath(ROOT), "timeout": timeout}
        try:
            self.p.stdin.write(json.dumps(job).encode() + b"\n")
            self.p.stdin.flush()
        except OSError as e:
            raise StartError(f"cannot send to the vlpool process: {e}")
        line = self.p.stdout.readline()
        if not line:
            raise StartError("the vlpool process ended")
        try:
            hdr = json.loads(line)
        except ValueError:
            # e.g. wsl.exe could not start the process (Wsl/Service/0x8007274c when many start at once)
            rest = line + self.p.stdout.read()
            raise StartError("no answer from the vlpool process: " + wsl_text(rest[:600]))
        n, chunks = hdr["n"], []
        while n > 0:
            c = self.p.stdout.read(min(n, 1 << 20))
            if not c:
                raise StartError("the vlpool process ended in the middle of an output")
            chunks.append(c)
            n -= len(c)
        out = b"".join(chunks).decode("utf-8", "replace")
        return Result(hdr["rc"], out, hdr.get("err", ""), hdr["wall"], hdr["cpu"], hdr["timeout"])

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(timeout=10)
        except Exception:
            self.p.kill()


_tls = threading.local()


def runner() -> Runner:
    """The Runner of this thread (one per worker thread / process, kept for its lifetime)."""
    r = getattr(_tls, "runner", None)
    if r is None or r.p.poll() is not None:
        r = _tls.runner = Runner()
    return r


def run(binary: str, plusargs=(), timeout=None, cwd=None) -> Result:
    """Runs the model with the plusargs (paths in them must be Linux paths or relative to the repository root),
    with +verilator+quiet (no simulation report) and the plusargs of NANO20K_VL_PLUSARGS (e.g.
    "+verilator+rand+reset+2 +verilator+seed+7": the regs that no reset sets start random instead of 0)."""
    extra = os.environ.get("NANO20K_VL_PLUSARGS", "").split()
    argv = [binary] + list(plusargs) + extra + ["+verilator+quiet"]
    for attempt in range(4):
        try:
            return runner().run(argv, cwd=cwd, timeout=timeout)
        except StartError:
            # the Linux side did not answer (WSL could not start the process, or it ended): a new runner
            r = getattr(_tls, "runner", None)
            if r is not None:
                try:
                    r.p.kill()
                except OSError:
                    pass
            _tls.runner = None
            if attempt == 3:
                raise
            time.sleep(1.0 + 2.0 * attempt)


class StartError(RuntimeError):
    """The Linux side did not run the job (the simulation itself did not fail)."""


def compile_run(sim: str, files: list, cfg: dict, plusargs=(), out_dir=None, timeout=None, jobs=None):
    """Compiles a testbench (files, the simrun cfg: top, incdir, define) on `sim` ('iverilog': out_dir/sim.vvp,
    or 'verilator') and runs it from the repository root (the mutation scripts, mncore/sim/tb/*/mutate.py).
    Returns (status, output, compiled): status 'ok', 'compile error' (output: the messages) or 'timeout';
    compiled is the .vvp or the Linux path of the Verilator binary."""
    defines, incdirs = cfg.get("define", []), cfg.get("incdir", [])
    if sim == "verilator":
        import io
        import contextlib
        err = io.StringIO()
        try:
            with contextlib.redirect_stderr(err):
                b = build(files, cfg["top"], defines, incdirs, log=lambda s: None, jobs=jobs)
        except RuntimeError as e:
            return "compile error", f"{e}: {err.getvalue()}", None
        r = run(b.path, plusargs, timeout=timeout)
        return ("timeout" if r.timeout else "ok"), r.stdout, b.path
    vvp = Path(out_dir) / "sim.vvp"
    cmd = ["iverilog", "-g2012", "-Wall", "-Wno-timescale", "-o", str(vvp)]
    cmd += [f"-I{d}" for d in incdirs] + [f"-D{d}" for d in defines] + ["-s", cfg["top"]] + list(files)
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if r.returncode:
        return "compile error", r.stdout + r.stderr, None
    try:
        r = subprocess.run(["vvp", "-n", str(vvp)] + list(plusargs), cwd=ROOT, capture_output=True, text=True,
                           timeout=timeout)
    except subprocess.TimeoutExpired:
        return "timeout", "", str(vvp)
    return "ok", r.stdout, str(vvp)


# ------------------------------------------------------------------------------------------------ cli
def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("check", "build", "run"))
    ap.add_argument("unit", nargs="?")
    ap.add_argument("-D", dest="defines", action="append", default=[])
    ap.add_argument("-j", "--jobs", type=int)
    ap.add_argument("plusargs", nargs="*")
    a = ap.parse_args(argv)
    if a.cmd == "check":
        d = info()
        for k, v in d.items():
            print(f"{k:10} {v}")
        return 0 if available() else 1
    if not a.unit:
        ap.error("unit needed")
    b = build_unit(a.unit, a.defines, jobs=a.jobs)
    if a.cmd == "build":
        print(b.path)
        return 0
    r = run(b.path, a.plusargs)
    sys.stdout.write(r.stdout)
    sys.stderr.write(r.stderr)
    verdicts = [ln.strip() for ln in r.stdout.splitlines() if ln.strip().startswith(("PASS", "FAIL"))]
    ok = r.rc == 0 and bool(verdicts) and verdicts[-1].startswith("PASS")
    print(f"[sim] {'PASS' if ok else 'FAIL'} (verilator, {r.cpu:.1f} s cpu)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
