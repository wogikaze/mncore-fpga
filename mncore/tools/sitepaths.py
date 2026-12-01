"""Paths that depend on the machine (WP42b): environment variables with defaults, no fixed absolute paths.

docs/tools.md lists the variables. In short:

  NANO20K_BOARD_LOCK   the board lock file (contract 06 section 9). Default: mncore/.board.lock of the main
                       checkout, so that every git worktree of it uses the same file
  NANO20K_WSL_DISTRO   the WSL distribution (default Ubuntu). Older names, still read: MNCORE_WSL_DISTRO,
                       MNISA_WSL_DISTRO
  NANO20K_WSL_MOUNT    where WSL mounts the Windows drives (e.g. /mnt/). Default: asked once with `wslpath`
  MNCORE_EMUENV        the directory with the official assemble3 and gpfn3_package_main, as WSL (or Linux) sees
                       it. Older names, still read: MNCORE_EMU_DIR_WSL, MNCORE_EMU_DIR. Default: the first of
                       EMUENV_SEARCH that holds an executable assemble3 (a clone of wogikaze/mncore in the home
                       directory, or one level below it, after its `bash setup_judge.sh`)
  NANO20K_GOLDEN_DUMP  the golden_dump executable (mncore/golden_rs). Default: the one built in this checkout

The official binaries are only called, never copied (contract 06 section 9).
"""
from __future__ import annotations

import os
import posixpath
import re
import shlex
import subprocess
from pathlib import Path
from typing import List, Optional

ROOT = Path(__file__).resolve().parents[2]

EMUENV_VARS = ("MNCORE_EMUENV", "MNCORE_EMU_DIR_WSL", "MNCORE_EMU_DIR")
# searched in this order when no variable is set ($HOME of the WSL / Linux side)
EMUENV_SEARCH = ("$HOME/mncore/judge/judge-py/mncore2_emuenv", "$HOME/*/mncore/judge/judge-py/mncore2_emuenv")
# bash: sets E to the directory of the official tools (empty when none is found). The same search is written out
# in the WSL scripts that run the tools (emu_batch.sh and others), which can also be started by hand.
EMUENV_SH = r'''E=${MNCORE_EMUENV:-${MNCORE_EMU_DIR_WSL:-${MNCORE_EMU_DIR:-}}}; E=${E/#\~/$HOME}
if [ -z "$E" ]; then
  for d in "$HOME"/mncore/judge/judge-py/mncore2_emuenv "$HOME"/*/mncore/judge/judge-py/mncore2_emuenv; do
    if [ -x "$d/assemble3" ]; then E=$d; break; fi
  done
fi
'''


# --------------------------------------------------------------------------------------------- checkout
def main_checkout(root: Path = ROOT) -> Path:
    """The main checkout of the repository: `root` itself, or, in a git worktree (whose .git is a file
    'gitdir: <main>/.git/worktrees/<name>'), <main>."""
    g = root / ".git"
    if g.is_file():
        m = re.match(r"gitdir:\s*(.+)", g.read_text(encoding="utf-8", errors="replace").strip())
        if m:
            d = Path(m.group(1).strip())
            d = (d if d.is_absolute() else root / d).resolve()
            if d.parent.name == "worktrees" and d.parent.parent.name == ".git":
                return d.parent.parent.parent
    return root


def board_lock() -> Path:
    """The board lock (contract 06 section 9): $NANO20K_BOARD_LOCK, else mncore/.board.lock of the main checkout."""
    v = os.environ.get("NANO20K_BOARD_LOCK")
    return Path(v) if v else main_checkout() / "mncore" / ".board.lock"


# --------------------------------------------------------------------------------------------- WSL
def wsl_distro() -> str:
    for v in ("NANO20K_WSL_DISTRO", "MNCORE_WSL_DISTRO", "MNISA_WSL_DISTRO"):
        if os.environ.get(v):
            return os.environ[v]
    return "Ubuntu"


def wsl_mount() -> str:
    """The directory under which WSL mounts the Windows drives, with a trailing slash ('/mnt/' unless
    /etc/wsl.conf moves it): $NANO20K_WSL_MOUNT, else asked once with `wslpath` and kept in the environment
    (worker processes started later inherit it)."""
    v = os.environ.get("NANO20K_WSL_MOUNT")
    if v:
        return v if v.endswith("/") else v + "/"
    try:
        r = subprocess.run(["wsl", "-d", wsl_distro(), "--", "wslpath", "-u", "C:/"], capture_output=True,
                           timeout=60)
        out = r.stdout.decode("utf-8", "replace").strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(f"cannot ask WSL ({wsl_distro()}) where the drives are: {e}; set NANO20K_WSL_MOUNT")
    if r.returncode != 0 or not out.startswith("/"):
        raise RuntimeError(f"wslpath in WSL ({wsl_distro()}) failed ({r.returncode}): {out!r}; "
                           f"set NANO20K_WSL_MOUNT (docs/tools.md)")
    root = posixpath.dirname(out.rstrip("/"))           # "<root>/c/" -> "<root>"
    root = root if root.endswith("/") else root + "/"
    os.environ["NANO20K_WSL_MOUNT"] = root
    return root


def to_wsl(p, resolve: bool = True) -> str:
    """The path as WSL sees it (C:\\x\\y -> <mount>c/x/y); on Linux the path itself."""
    p = Path(p)
    s = str(p.resolve() if resolve else p)
    if os.name != "nt":
        return s
    m = re.match(r"^(?:\\\\\?\\)?([A-Za-z]):[\\/]?(.*)$", s)
    if not m:
        if s.startswith("/"):
            return s
        raise ValueError(f"not a drive path: {s}")
    return wsl_mount() + m.group(1).lower() + "/" + m.group(2).replace("\\", "/")


def emuenv_setting() -> Optional[str]:
    """The directory of the official tools given in the environment of this side, or None (the scripts search)."""
    for v in EMUENV_VARS:
        if os.environ.get(v):
            return os.environ[v]
    return None


def wsl_env() -> List[str]:
    """`env NAME=value` for a command started in WSL, so that it sees MNCORE_EMUENV of the Windows side
    (wsl.exe passes only the variables named in WSLENV). Empty when it is not set."""
    v = emuenv_setting()
    return ["env", f"MNCORE_EMUENV={v}"] if v else []


def emuenv_shell(cmd: str) -> str:
    """A bash command line that first finds the official tools (E), then runs cmd."""
    v = emuenv_setting()
    head = f"MNCORE_EMUENV={shlex.quote(v)}\n" if v else ""
    return head + EMUENV_SH + cmd


# --------------------------------------------------------------------------------------------- Rust
def golden_dump() -> Path:
    """$NANO20K_GOLDEN_DUMP, else mncore/golden_rs/target/release/golden_dump(.exe) of this checkout."""
    v = os.environ.get("NANO20K_GOLDEN_DUMP")
    if v:
        return Path(v)
    exe = "golden_dump.exe" if os.name == "nt" else "golden_dump"
    return ROOT / "mncore" / "golden_rs" / "target" / "release" / exe


if __name__ == "__main__":
    print(f"repository     {ROOT}")
    print(f"main checkout  {main_checkout()}")
    print(f"board lock     {board_lock()}")
    print(f"WSL distro     {wsl_distro()}")
    print(f"official tools {emuenv_setting() or '(searched: ' + ', '.join(EMUENV_SEARCH) + ')'}")
    print(f"golden_dump    {golden_dump()}")
    if os.name == "nt":
        print(f"WSL mount      {wsl_mount()}")
