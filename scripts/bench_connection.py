#!/usr/bin/env python3
"""Test one Codex discovery change with fresh clients, fixed sources and no inference."""
import argparse
import ctypes
from pathlib import Path
import random
import shutil
import signal
import sys
import tempfile
from unittest.mock import patch

import check_attached
import measure_attached as pairs
from compare import distribution
from compare_codex import timeout
from compare_files import fingerprint
from search_fixtures import environment, record, require, sha

SEED=61172
SCRIPTS=[Path(__file__),*pairs.PROGRAMS]
METHODS=("global","scoped")


def scoped(peer,folder):
    peer.rpc("initialize",clientInfo={"name":"bolt_citations","version":"1.0.0"},capabilities={"experimentalApi":True})
    peer.send({"jsonrpc":"2.0","method":"initialized"})
    joined=peer.rpc("thread/start",cwd=str(folder),ephemeral=True,sandbox="read-only",approvalPolicy="never")
    thread=joined["thread"]["id"]
    status=peer.rpc("mcpServerStatus/list",threadId=thread,serverName="bolt",detail="full")
    entry,=[item for item in status["data"] if item["name"]=="bolt"]
    require(sorted(entry["tools"])==["bolt_discover","bolt_finish","bolt_inspect","bolt_start"],
            "Unexpected read-only tools")
    return thread


def schedule(n):
    first=[i%2 for i in range(n)]
    random.Random(SEED).shuffle(first)
    for index,reads in enumerate(pairs.order(n)):
        arms=METHODS[::-1] if index and first[index-1] else METHODS
        for method in arms:
            yield index,method,reads


def one(binary,codex,method,reads):
    # Preserve the historical comparison code and change just its discovery step.
    # One foreground sample runs at a time. These RPCs never start a model turn.
    connector={"global":check_attached.connect,"scoped":scoped}[method]
    signal.alarm(24)
    try:
        with tempfile.TemporaryDirectory(prefix="bolt-connection-") as tmp, \
                patch.object(check_attached,"connect",connector):
            pair=pairs.Pair(reads)
            out=check_attached.exercise(binary,codex,Path(tmp),pair)
            helpers=pairs.collect_helpers()
            return dict(attached=out,helpers=helpers,**pair.out)
    finally:
        signal.alarm(0)


def run(binary,codex,n,out):
    require(sys.platform=="linux" and ctypes.CDLL(None).prctl(36,1,0,0,0)==0,
            "This diagnostic needs a Linux child subreaper")
    signal.signal(signal.SIGALRM,timeout)
    programs=dict(bolt=binary,codex=codex)
    def hashes():
        return {k:fingerprint(p,True)["sha256"] for k,p in programs.items()}
    start=hashes()
    runs={k:[] for k in METHODS}
    exits={k:[] for k in METHODS}
    with out.open("x",encoding="utf-8") as log:
        record(log,dict(schema="bolt.connection/1",executables=start,trials=n,seed=SEED,
                        source={p.name:sha(p) for p in SCRIPTS},start=environment(),model_calls=0))
        for index,method,reads in schedule(n):
            result=one(binary,codex,method,reads)
            if any(x["exit"] for x in result["helpers"]):
                exits[method].append(index)
            record(log,dict(trial=index,method=method,**result))
            if index:
                runs[method].append(result["attached"]["connect_ns"])
                if len(runs["global"])==len(runs["scoped"]) and index%20==0:
                    print(f"{index}/{n} pairs completed",flush=True)
        require(start==hashes(),"Executable changed during run")
        record(log,dict(end=environment(),abnormal_exit_trials=exits))
    for name,run in runs.items():
        stats=distribution(run)
        print(f"{name} startup p50 {stats['p50']/1e6:.3f} ms, p95 {stats['p95']/1e6:.3f} ms, "
              f"abnormal child exits on trials {exits[name]}")
    if any(exits.values()):
        raise SystemExit("Complete comparisons retained with child exit incidents.")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary",type=Path)
    parser.add_argument("--codex",type=Path,default=shutil.which("codex"))
    parser.add_argument("--cycles",type=int,default=2)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    require(args.codex and 1<=args.cycles<=200,"Supply a local Codex binary and 1 to 200 cycles")
    run(args.binary.resolve(strict=True),args.codex.resolve(strict=True),args.cycles,args.out)
