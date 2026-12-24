#!/usr/bin/env python3
"""Pair Bolt MCP with pipelined native file reads inside the same local Codex app-server."""
import argparse
import ctypes
import hashlib
import os
from pathlib import Path
import random
import shutil
import signal
import sys
import tempfile
from types import SimpleNamespace

from check_attached import exercise
from compare import distribution
from compare_codex import PROGRAMS, pipelined, timeout
from compare_files import fingerprint
from search_fixtures import environment, record, require, sha
from search_sessions import HERE, clock

SEED = 51105
CASES = ("reads","large")
PROGRAMS = [Path(__file__),HERE/"check_attached.py",HERE/"search_fixtures.py",*PROGRAMS]


def order(cycles):
    """Balance native-first and MCP-first on each workload. Trial zero is warm-up."""
    rng = random.Random(SEED)
    starts = {}
    for case in CASES:
        starts[case] = [i%2==1 for i in range(cycles)]
        rng.shuffle(starts[case])
    yield dict.fromkeys(CASES,False)
    for i in range(cycles):
        yield {case:starts[case][i] for case in CASES}


class Pair:
    def __init__(self, first):
        self.first = first
        self.out = {"native_first":first,"native":{}}

    def open(self,peer,project):
        self.peer, self.root = peer,project
        self.out["app_pss_open_kib"] = self.pss()

    def pss(self):
        fields = Path(f"/proc/{self.peer.p.pid}/smaps_rollup").read_text().splitlines()
        return next(int(line.split()[1]) for line in fields if line.startswith("Pss:"))

    def readline(self,limit):
        # The MCP peer has a single reader. Consume that queue for native RPCs too.
        line = self.peer.queue.get(timeout=8)
        require(line and len(line)<=limit,"Missing or oversized native reply")
        return line

    def control(self,case,sources):
        reader = SimpleNamespace(seq=self.peer.seq,paths={k:self.root/k for k in sources},
                                 p=SimpleNamespace(args=self.peer.p.args,stdin=self.peer.p.stdin,stdout=self))
        start = clock()
        result = pipelined(reader,sources)
        data = b"".join(result[name] for name in sources)
        elapsed = clock()-start
        self.peer.seq = reader.seq
        require(result==sources,"Native data differs from the source selection")
        self.out["native"][case] = dict(wall_ns=elapsed,requests=len(result),bytes=len(data),
                                         sha256=hashlib.sha256(data).hexdigest())

    def finish(self,receipt):
        self.out["app_pss_end_kib"] = self.pss()
        self.out["bolt_pss_kib"] = receipt["memory"]["controller_pss_peak_sample_kib"]


def collect_helpers():
    """Collect each adopted child before deleting its profile. Keep abnormal exits in the series."""
    results = []
    while True:
        try:
            info = os.waitid(os.P_ALL,0,os.WEXITED|os.WNOWAIT)
        except ChildProcessError:
            return results
        try:
            name = Path(f"/proc/{info.si_pid}/comm").read_text().strip()
        except OSError:
            name = "unknown"
        _,status = os.waitpid(info.si_pid,0)
        results.append(dict(name=name if name in ("codex","bh","node") else "other",
                            exit=os.waitstatus_to_exitcode(status)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary",type=Path)
    parser.add_argument("--codex",type=Path,default=shutil.which("codex"))
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--cycles",type=int,default=2)
    args = parser.parse_args()
    require(args.codex and 1<=args.cycles<=1000,"Missing Codex or invalid trial count")
    require(ctypes.CDLL(None).prctl(36,1,0,0,0)==0,"Need a Linux child subreaper")
    signal.signal(signal.SIGALRM,timeout)
    programs = dict(bolt=args.binary.resolve(strict=True),codex=args.codex.resolve(strict=True))
    def hashes():
        return {k:fingerprint(p,True)["sha256"] for k,p in programs.items()}
    h = hashes()
    header = dict(schema="bolt.attached-pairs/1",trials=args.cycles,seed=SEED,executables=h,
                  start=environment(),source={p.name:sha(p) for p in PROGRAMS})
    with args.out.open("x",encoding="utf-8") as log:
        record(log,header)
        samples, incidents = [], []
        for i,first in enumerate(order(args.cycles)):
            signal.alarm(20)
            with tempfile.TemporaryDirectory(prefix="bolt-bridge-") as folder:
                pair = Pair(first)
                out = exercise(programs["bolt"],programs["codex"],Path(folder),pair)
                helpers = collect_helpers()
            signal.alarm(0)
            if any(h["exit"] for h in helpers):
                incidents.append(i)
                print(f"Trial {i} had an abnormal child exit {helpers}",file=sys.stderr,flush=True)
            record(log,dict(trial=i,attached=out,helpers=helpers,**pair.out))
            if i:
                samples.append((out["measurements"],pair.out["native"]))
                if i%10==0:
                    print(f"Completed {i}/{args.cycles} pairs",flush=True)
        require(hashes()==h,"Client changed during measurement")
        record(log,dict(end=environment(),abnormal_exit_trials=incidents))
    for case in CASES:
        for arm,tag in enumerate(("Bolt MCP","Codex FS")):
            values = distribution([pair[arm][case]["wall_ns"] for pair in samples])
            print(f"{case:6} {tag}   p50 {values['p50']/1e6:.3f} ms   p95 {values['p95']/1e6:.3f} ms")

    if incidents:
        raise SystemExit("Measurements complete with child exit incidents. See abnormal_exit_trials in the final record.")


if __name__ == "__main__":
    main()
