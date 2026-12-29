#!/usr/bin/env python3
"""One Linux lab observation. No process identifiers or arguments are recorded."""
import json
from pathlib import Path
import shutil
import subprocess
import time

NAMES = ("nymcode", "containerd-shim", "docker", "qemu-system-x86")
CG = Path("/sys/fs/cgroup")


def snapshot():
    def counter(name):
        path = CG/name
        return path.read_text().strip() if path.exists() else None

    at = time.time_ns()
    # COMM is limited to the kernel's 15 visible bytes. An orphaned zombie
    # consumes a process table slot, but has already released its address space.
    result = {n:dict(live=0, zombie=0, zombie_parent_1=0) for n in NAMES}
    stats = subprocess.run(
        ["ps","-C",",".join(NAMES),"--no-headers","-o","comm:15,ppid,state"],
        text=True,capture_output=True,timeout=10)
    if stats.returncode!=1 or stats.stderr or stats.stdout:
        stats.check_returncode()
    for row in stats.stdout.splitlines():
        comm, ppid, state = row.split()
        if comm in result:
            result[comm]["zombie" if state=="Z" else "live"] += 1
            if state=="Z" and ppid=="1":
                result[comm]["zombie_parent_1"] += 1
    return dict(time_ns=at, schema="bolt.lab/1", groups=result,
                pid_1_is_tail=Path("/proc/1/comm").read_text().strip()=="tail",
                memory_events=counter("memory.events"), pids_max=counter("pids.max"),
                pids_current=counter("pids.current"), free_bytes=shutil.disk_usage(".").free)


if __name__=="__main__":
    print(json.dumps(snapshot(), sort_keys=True))
