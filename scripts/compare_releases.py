#!/usr/bin/env python3
"""Pair two Bolt releases on identical local requests. No model, network or guest."""
import argparse
from pathlib import Path
import random
import signal
import tempfile

from compare import distribution
from compare_files import fingerprint
from compare_codex import PROGRAMS, expected, run_arm, timeout
from measure_cli import fixture, trial
from measure_transports import direct
from search_fixtures import NAMES, environment, header, inputs, record, require, tree

HERE = Path(__file__).resolve().parent
SCRIPTS = [Path(__file__), HERE/"measure_transports.py", *PROGRAMS]
SEED = 51606
CASES = (*NAMES, "repair", "repair-wide", "session", "mcp")


def plan(name, cycles):
    """One warm-up per process path. Balance and shuffle the measured pair order."""
    rng = random.Random(SEED + CASES.index(name))
    starts = [i % 2 for i in range(cycles)]
    rng.shuffle(starts)
    for index, first in enumerate([0, *starts]):
        for arm in (("candidate", "control") if first else ("control", "candidate")):
            yield index, arm


def prepare(root):
    work = {name: inputs(root,name) for name in NAMES}
    for name in ("repair","repair-wide"):
        fixture(root/name, context=name=="repair-wide")
    bridge = root/"connection"
    bridge.mkdir()
    tables = {}
    for name in ("reads","large"):
        _,sources,body = inputs(bridge,name)
        tables[name] = ({name+"/"+path:data for path,data in sources.items()},body)
    return work, tables


def run_one(exe, root, name, work, tables, witness):
    if name in NAMES:
        # Both versions use the same inline citation and whole-file APIs.
        return run_arm(None, {"bolt":exe, "codex":None}, root, name, "bolt", work[name], witness)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        if name.startswith("repair"):
            return trial(exe,root/name,Path(tmp)/"state","fresh", context=name=="repair-wide")
        return direct(exe,name,Path(tmp),root/"connection",tables)


def compare_rows(name, a, b):
    if name in NAMES:
        keys = ("base", "sha256", "bytes", "references", "requests", "decisions", "match")
        keys += ("ref",) if name=="search" else ("pages",)
    elif name.startswith("repair"):
        keys = ("base", "revision", "checks", "patch", "observable", "decisions", "input_bytes")
    else:
        keys = ("base", "references", "decisions", "status")
    require(all(a[k]==b[k] for k in keys), f"Different results for {name}")


def metric(row):
    return row["process_ns"] if "process_ns" in row else row["process_us"]*1000


def exercise(exes, log, root, cycles, cases):
    work,tables = prepare(root)
    witness = expected(work["search"][1],"single")
    previous = tree(root)
    meta = header("paired-releases",work,SCRIPTS)
    hashes = {arm:fingerprint(exe,True)["sha256"] for arm,exe in exes.items()}
    meta.update(seed=SEED,trials=cycles,executables=hashes,cases=cases)
    record(log,meta)
    for name in cases:
        data = {arm:[] for arm in exes}
        pair = {}
        for i,arm in plan(name,cycles):
            signal.alarm(12)
            result = run_one(exes[arm],root,name,work,tables,witness)
            signal.alarm(0)
            record(log,dict(name=name,arm=arm,trial=i,**result))
            if i:
                data[arm].append(metric(result))
            pair[arm] = result
            if len(pair)==2:
                compare_rows(name,pair["control"],pair["candidate"])
                pair.clear()
            if i and not pair and i % 25==0:
                print(f"{name} {i}/{cycles}",flush=True)
        times = [distribution(data[k])["p50"]/1e6 for k in ("control","candidate")]
        print(f"{name:12} full process median {times[0]:7.3f} -> {times[1]:7.3f} ms",flush=True)
    require(previous==tree(root) and hashes=={k:fingerprint(p,True)["sha256"] for k,p in exes.items()},"Fixture or binary changed")
    record(log,dict(end=environment()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("control",type=Path)
    parser.add_argument("candidate",type=Path)
    parser.add_argument("--out",required=True,type=Path)
    parser.add_argument("--cycles",type=int,default=3)
    parser.add_argument("--case",choices=CASES,action="append")
    args = parser.parse_args()
    cases = args.case or list(CASES)
    require(1<=args.cycles<=1000 and len(cases)==len(set(cases)),"Check trials and cases")
    exes = {k:getattr(args,k).resolve(strict=True) for k in ("control","candidate")}
    signal.signal(signal.SIGALRM,timeout)
    with tempfile.TemporaryDirectory(prefix="bolt-paired-") as base,args.out.open("x",encoding="utf-8") as log:
        exercise(exes,log,Path(base),args.cycles,cases)


if __name__=="__main__":
    main()
