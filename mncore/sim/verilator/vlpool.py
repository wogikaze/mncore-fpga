#!/usr/bin/env python3
"""The Linux side of the Verilator backend (WP43): runs simulations for one client, one at a time.

    python3 mncore/sim/verilator/vlpool.py

On Windows, mncore/sim/verilator/vl.py starts one of these per worker through `wsl -d Ubuntu -- python3 ...`
and keeps it for the whole regression, so that a simulation does not pay the start of WSL (vl.Runner).

stdin: one JSON object per line: {"argv": [...], "cwd": "<dir>", "timeout": <seconds or null>}
stdout: per job, one JSON line {"rc", "n", "timeout", "wall", "cpu", "err"} and then the n bytes of the
simulation's stdout. "cpu" is the user + system time of the simulation (getrusage of the children);
"err" is the end of its stderr.
"""
import json
import resource
import subprocess
import sys
import time


def cpu_children() -> float:
    r = resource.getrusage(resource.RUSAGE_CHILDREN)
    return r.ru_utime + r.ru_stime


def main() -> int:
    inp, out = sys.stdin.buffer, sys.stdout.buffer
    for line in inp:
        if not line.strip():
            continue
        job = json.loads(line)
        t0, c0 = time.time(), cpu_children()
        timed_out = False
        try:
            p = subprocess.run(job["argv"], cwd=job.get("cwd"), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               timeout=job.get("timeout"))
            rc, data, err = p.returncode, p.stdout, p.stderr
        except subprocess.TimeoutExpired as e:
            rc, data, err, timed_out = -9, e.stdout or b"", e.stderr or b"", True
        except OSError as e:
            rc, data, err = 127, b"", str(e).encode()
        hdr = {"rc": rc, "n": len(data), "timeout": timed_out, "wall": round(time.time() - t0, 3),
               "cpu": round(cpu_children() - c0, 3), "err": err[-4000:].decode("utf-8", "replace")}
        out.write(json.dumps(hdr).encode() + b"\n")
        out.write(data)
        out.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
