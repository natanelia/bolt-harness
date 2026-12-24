#!/usr/bin/env python3
"""Compare Bolt file tools with local Codex app-server RPCs on generated files only."""
import argparse
import base64
import ctypes
import hashlib
import os
from pathlib import Path
import random
import shutil
import signal
import subprocess
import sys
import tempfile

from check_evidence import digest
from citation_pairs import expected, run_one
from compare import distribution
from compare_files import fingerprint, read_files, review
from search_codex import Files
from search_fixtures import (NAMES, SEED, clean_env, environment, header, inputs,
                             record, require, tree)
from search_sessions import HERE, clock, close, encode, read_json, response, start_peer, stop

PROGRAMS = [Path(__file__), *[HERE/(p+".py") for p in (
    "search_sessions", "search_codex", "citation_pairs", "compare_files",
    "check_codex", "check_evidence", "compare", "measure_cli")]]
LABEL = {"search": "Search and return one line", "reads": "Nine files (99,000 bytes)",
         "large": "One file (128 KiB)"}


def timeout(seconds, _frame):
    raise TimeoutError("No complete local reply within the test deadline. "
                       "Codex command/exec needs a working read-only sandbox.")


def plan(case, cycles, previous):
    rng = random.Random(SEED + NAMES.index(case))
    for trial in range(cycles + 1):
        arms = ["bolt", "codex"]
        if case == "reads":
            arms.append("codex_serial")
        if previous:
            arms.append("previous")
        if trial:
            rng.shuffle(arms)
        for arm in arms:
            yield trial, arm


def pipelined(peer, paths):
    """Send all independent reads in one flush. Match out-of-order completions by ID."""
    pending, replies = {}, {}
    for name in paths:
        peer.seq += 1
        pending[peer.seq] = name
        peer.p.stdin.write(encode(dict(jsonrpc="2.0", method="fs/readFile", id=peer.seq,
                                       params=dict(path=str(peer.paths[name])))))
    peer.p.stdin.flush()
    while pending:
        row = read_json(peer.p)
        if "id" not in row:
            continue
        require(row["id"] in pending and "result" in row and "method" not in row,
                "Unexpected Codex read response or duplicate ID")
        name = pending.pop(row["id"])
        replies[name] = base64.b64decode(row["result"]["dataBase64"], validate=True)
    return replies


def native(peer, fixture, case, serial):
    _, sources, target = fixture
    start = clock()
    if case == "search":
        # The sandboxed literal search already supplies the matching line.
        # Files.search validates the entire path, line number and line bytes.
        peer.search()
        result = target
    else:
        data = ({name:peer.read(name)[0] for name in sources}
                if serial or case == "large" else pipelined(peer, sources))
        result = b"".join(data[name] for name in sources)
    elapsed = clock() - start
    require(result == target and (case == "search" or data == sources), "Codex bytes changed")
    return dict(wall_ns=elapsed, bytes=len(result), requests=1 if case=="search" else len(sources),
                sha256=hashlib.sha256(result).hexdigest(), match=True)


def assemble(events, sources, total, first=1):
    """Decode UTF-8 pages, requiring every ordered file, offset and completion marker."""
    files = list(sources)
    current, used = 0, 0
    output = bytearray()
    handles = []
    for page, event in enumerate(events):
        r = event["result"]
        require(event["event"] == "observation" and event["op"] == "inspect" and event["base"] == "r0"
                and r["part"] == page and r["bytes"] == total and r["files"]
                and r["more"] is (page + 1 != len(events)), "Missing or incomplete source page")
        for part in r["files"]:
            require(current < len(files), "Unexpected extra data")
            name = files[current]
            data = part["text"].encode()
            require(part["path"] == name and part["offset"] == used
                    and part["bytes"] == len(sources[name]) and part["span"] == f"s{current+first}"
                    and used+len(data) <= part["bytes"] and (data or not part["bytes"]),
                    "Changed source order, extent, or handle")
            output.extend(data)
            used += len(data)
            if used == part["bytes"]:
                handles.append(part["span"])
                current += 1
                used = 0
    require(current==len(files) and len(output)==total, "Source stream stopped early")
    return bytes(output), handles


def grouped(binary, folder, fixture):
    project, sources, target = fixture
    cmd = [binary,"--state",folder/"state","--json","ask","Read the selected tables.",
           "--provider","session",*[a for p in sources for a in ("--read",p)]]
    env = clean_env(folder)
    start = clock()
    peer = start_peer(cmd,project,env)
    try:
        opening = response(peer)
        opened = clock()
        peer.stdin.write(encode(dict(op="inspect",files=list(sources))))
        peer.stdin.flush()
        frames = response(peer)
        body, refs = assemble(frames[:-1],sources,len(target))
        ready = clock()
        peer.stdin.write(encode(dict(op="finish",answer="Located the selected tables.",refs=refs)))
        peer.stdin.flush()
        final = response(peer)
        delivered = clock()
        close(peer)
        end = clock()
    finally:
        stop(peer)
    terminal, = final
    r = terminal["receipt"]
    require(terminal["event"]=="terminal" and terminal["exit"]==0 and
            r["status"]==terminal["status"]=="answered" and len(r["references"])==len(sources)
            and r["usage"]["decisions"]==2 and not r["host_changes"] and not r["unresolved_effects"]
            and all(r["usage"][k]==0 for k in ("checks","edits","guest_attempts","codex_invocations",
                                               "api_key_calls","invalid_actions","repeated_reads")),
            "Unexpected action, status or cost")
    require(opening[0]["event"]=="plan" and opening[0]["base"]==r["base"] and
            opening[-1]["event"]==frames[-1]["event"]=="decision_required" and
            all(e["seq"]==i+1 and e["task"]==r["task"] and e["schema"]=="bolt.event/1"
                for i,e in enumerate(opening+frames+final)), "Event stream changed")
    require(body == target, "Read content changed")
    for (path,data),citation in zip(sources.items(),r["references"]):
        require(citation=={"path":path,"line":1,"from":0,"to":len(data),"revision":r["base"],
                           "content":digest("bolt.span/1",data)},"Incorrect full-file citation")
    review(binary,folder,project,env,r)
    return dict(wall_ns=ready-opened,open_ns=opened-start,finish_ns=delivered-ready,exit_ns=end-delivered,
                process_ns=end-start,bytes=len(body),sha256=hashlib.sha256(body).hexdigest(),match=True,
                requests=1,decisions=2,pages=len(frames)-1,base=r["base"],checker=r["checker"],task=r["task"],
                references=len(refs),pss_kib=r["memory"]["controller_pss_peak_sample_kib"])


def run_arm(peer, executables, folder, case, arm, fixture, witness):
    if arm.startswith("codex"):
        return native(peer,fixture,case,arm=="codex_serial")
    binary = executables[arm]
    with tempfile.TemporaryDirectory(dir=folder) as task:
        if case == "search":
            result = run_one(binary,executables["codex"],Path(task),fixture[0],
                             "inline" if arm=="bolt" else "preview","single",witness)
            result.update(bytes=len(witness[2]),references=1)
        elif arm == "previous":
            result = read_files(binary,Path(task),fixture,False)
        else:
            return grouped(binary,Path(task),fixture)
    result.update(requests=result["decisions"]-1,sha256=hashlib.sha256(fixture[2]).hexdigest())
    return result


def show(case, rows):
    print(LABEL[case],flush=True)
    for arm in sorted(set(r["arm"] for r in rows)):
        times = [r["wall_ns"] for r in rows if r["arm"]==arm and r["trial"]]
        summary = distribution(times)
        print(f"  {arm:13} p50 {summary['p50']/1e6:7.3f} ms   p95 {summary['p95']/1e6:7.3f} ms",flush=True)


def run(executables, out, n):
    require(ctypes.CDLL(None).prctl(36,1,0,0,0)==0,"Linux child subreaper unavailable")
    with tempfile.TemporaryDirectory(prefix="bolt-local-") as tmp,out.open("x",encoding="utf-8") as log:
        folder = Path(tmp)
        fixtures = {k:inputs(folder,k) for k in NAMES}
        before = {k:tree(f[0]) for k,f in fixtures.items()}
        info = header("codex-pipeline",fixtures,PROGRAMS)
        info.update(trials=n,identity="sha256" if n>=100 else "metadata-only")
        home = folder/"home"
        home.mkdir()
        env = dict(clean_env(home),CODEX_HOME=str(home))
        rg = Path(shutil.which("rg",path=env["PATH"])).resolve(strict=True)
        pinned = {**executables,"rg":rg}
        original = {key:fingerprint(p,n>=100) for key,p in pinned.items()}
        info["executables"] = {key:{**original[key],"version":subprocess.check_output(
            [p,"--version"],env=env,cwd=folder,text=True,timeout=6).splitlines()[0]} for key,p in pinned.items()}
        paths = {name:root/name for root,bodies,_ in fixtures.values() for name in bodies}
        require(len(paths)==sum(len(f[1]) for f in fixtures.values()),"Duplicate generated path")
        signal.alarm(15)
        start = clock()
        peer = Files(executables["codex"],fixtures["search"][0],env,paths)
        try:
            peer.initialize()
            info.update(app_open_ns=clock()-start)
            record(log,info)
            for case in NAMES:
                f = fixtures[case]
                witness = expected(f[1],"single") if case == "search" else None
                rows = []
                for i,arm in plan(case,n,"previous" in executables):
                    signal.alarm(4 if n<100 else 15)
                    result = run_arm(peer,executables,folder,case,arm,f,witness)
                    row = dict(name=case,arm=arm,trial=i,**result)
                    record(log,row)
                    rows.append(row)
                    signal.alarm(0)
                    if i and i%25 == 0 and arm=="bolt":
                        print(f"{case} {i}/{n}",file=sys.stderr,flush=True)
                show(case, rows)
            signal.alarm(10)
            close(peer.p)
        finally:
            stop(peer.p)
            signal.alarm(0)
        signal.alarm(10)
        reaped = 0
        while True:
            try:
                _,status = os.waitpid(-1,0)
            except ChildProcessError:
                break
            require(os.waitstatus_to_exitcode(status)==0,"Local helper exited abnormally")
            reaped += 1
        signal.alarm(0)
        require(all(fingerprint(p,n>=100)==original[key] for key,p in pinned.items()),"Binary changed")
        require(before=={k:tree(f[0]) for k,f in fixtures.items()},"Changed source tree")
        record(log,dict(end=environment(),reaped=reaped))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary",type=Path)
    parser.add_argument("--previous",type=Path,help="Optional Bolt alpha.4 control")
    parser.add_argument("--codex",type=Path,default=shutil.which("codex"))
    parser.add_argument("--out",type=Path,required=True,help="New JSON Lines file")
    parser.add_argument("--cycles",type=int,default=3,help="Measured repetitions per case, default 3")
    args = parser.parse_args()
    require(args.codex and 1<=args.cycles<=1000,"Invalid limits or missing Codex")
    executables = dict(bolt=args.binary,codex=args.codex)
    if args.previous:
        executables["previous"] = args.previous
    signal.signal(signal.SIGALRM,timeout)
    start = clock()
    if args.cycles < 100:
        print("Quick diagnostic · metadata only · no release claim",flush=True)
    run({k:v.resolve(strict=True) for k,v in executables.items()},args.out,args.cycles)
    print(f"Completed {args.cycles} cycles in {(clock()-start)/1e9:.2f} s. No model or project code ran.",flush=True)


if __name__ == "__main__":
    main()
