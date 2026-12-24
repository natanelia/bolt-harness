#!/usr/bin/env python3
"""Attribute PSS at two protocol boundaries on a single Linux controller."""
import argparse
from pathlib import Path
import signal
import tempfile
from unittest.mock import patch

import citation_pairs
import compare_releases
from compare import distribution
from compare_codex import PROGRAMS, timeout
from search_fixtures import environment, header, inputs, record, require, sha, tree
from search_sessions import response

SEED=compare_releases.SEED
SCRIPTS=[Path(__file__),Path(compare_releases.__file__),*PROGRAMS]
FIELDS=("Pss","Pss_Anon","Pss_File","Pss_Shmem","Rss","SwapPss")


def measure(p):
    # Only inspect a waiting child that our own driver started.
    require(p.poll() is None,"Controller stopped before sampling")
    text=Path("/proc",str(p.pid),"smaps_rollup").read_text()
    values={}
    for line in text.splitlines():
        key,_,value=line.partition(":")
        if key in FIELDS:
            n,unit=value.split()
            require(unit=="kB" and key not in values,"Unsupported smaps layout")
            values[key]=int(n)
    require(set(values)==set(FIELDS),"Missing PSS counters")
    return values


def sample(exe,root,project,witness):
    snapshots=[]
    def boundary(peer):
        events=response(peer)
        if events[-1]["event"]=="decision_required":
            snapshots.append(measure(peer))
        return events
    # Reuse the exact single-hit measurement and durable replay. Discard
    # timings because sampling overhead is deliberately inside the call.
    with tempfile.TemporaryDirectory(dir=root) as task, patch.object(citation_pairs,"response",boundary):
        result=citation_pairs.run_one(exe,None,Path(task),project,"inline","single",witness)
    require(len(snapshots)==2 and result["inline"] and result["match"],"Changed search path")
    return dict(ready=snapshots[0],cited=snapshots[1],
                **{k:result[k] for k in ("task","base","checker","ref","decisions","matches","pss_kib")})


def run(programs,root,n,out):
    with out.open("x",encoding="utf-8") as log:
        work=inputs(root,"search")
        witness=citation_pairs.expected(work[1],"single")
        initial=tree(root)
        metadata=header("residency",{"search":work},SCRIPTS)
        metadata.update(trials=n,executables={k:sha(p) for k,p in programs.items()},seed=SEED,unit="KiB")
        record(log,metadata)
        samples={k:[] for k in programs}
        for index,arm in compare_releases.plan("search",n):
            signal.alarm(15)
            item=sample(programs[arm],root,work[0],witness)
            signal.alarm(0)
            record(log,dict(trial=index,arm=arm,**item))
            if index:
                samples[arm].append(item)
        require(initial==tree(root) and metadata["executables"]=={k:sha(p) for k,p in programs.items()},
                "Changed fixture or executable")
        record(log,dict(end=environment()))
    for arm,rows in samples.items():
        for point in ("ready","cited"):
            print(arm,point,"median KiB",{k:distribution([s[point][k] for s in rows])["p50"] for k in FIELDS})


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("control",type=Path)
    parser.add_argument("candidate",type=Path)
    parser.add_argument("--cycles",type=int,default=3)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    require(1<=args.cycles<=200,"Choose 1 to 200 cycles")
    signal.signal(signal.SIGALRM,timeout)
    with tempfile.TemporaryDirectory(prefix="bolt-memory-") as dirname:
        run(dict(control=args.control.resolve(strict=True),candidate=args.candidate.resolve(strict=True)),
            Path(dirname),args.cycles,args.out)
