#!/usr/bin/env python3
"""Quick, local Codex vs Bolt comparison. No model call, repository discovery or VM."""
import argparse
import ctypes
import hashlib
import json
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
from search_codex import Files
from search_fixtures import (
    HIT, LINE, SEED, clean_env, environment, header, inputs, record, require, tree,
)
from search_sessions import HERE, clock, close, encode, response, start_peer, stop, timeout

SOURCES = [Path(__file__), *[HERE/(n+".py") for n in
           ("citation_pairs","search_sessions","search_codex","check_codex")]]
CASES = ("single","reads","large","multiple","client")
KINDS = dict(single="search",multiple="search",client="search",reads="reads",large="large")


def arms(case,pilot):
    result = ["preview"]
    if pilot:
        if case!="reads":
            result.append("ordinary")
        result.append("inline")
    if case in ("single","reads","large"):
        result.append("codex")
    return result


def cycles(case,n,pilot):
    rng = random.Random(SEED+CASES.index(case))
    for i in range(n+1):
        names = arms(case,pilot)
        if i:
            rng.shuffle(names)
        for arm in names:
            yield i,arm


def read_files(binary,folder,fixture,wide):
    project,bodies,target=fixture
    paths=list(bodies)
    big=len(paths)==1
    step = (512 if wide else 192) if big else 200
    todo = [(p,i+1,i+step) for p in paths for i in range(0,2048 if big else 200,step)]
    refs = [f"s{i+1}" for i in range(len(todo))]
    cmd=[binary,"--state",folder/"state","--json","ask","Read the selected tables.",
         "--provider","session",*[arg for p in paths for arg in ("--read",p)]]
    env = clean_env(folder)
    start=clock()
    peer=start_peer(cmd,project,env)
    calls,observations=[],[]
    try:
        plan=response(peer)
        opened=clock()
        for path,a,b in todo:
            sent=clock()
            peer.stdin.write(encode(dict(op="inspect",path=path,start=a,end=b)))
            peer.stdin.flush()
            frames=response(peer)
            calls.append(clock()-sent)
            observations.append(frames)
        ready=clock()
        peer.stdin.write(encode(dict(op="finish",answer="Located the selected tables.",refs=refs)))
        peer.stdin.flush()
        terminal=response(peer)[-1]
        delivered=clock()
        close(peer)
        end=clock()
    finally:
        stop(peer)
    r=terminal["receipt"]
    require(plan[-1]["event"]=="decision_required" and terminal["exit"]==0 and
            r["status"]==terminal["status"]=="answered" and len(r["references"])==len(todo)
            and r["usage"]["decisions"]==len(todo)+1 and not r["host_changes"] and
            not r["unresolved_effects"] and all(r["usage"][k]==0 for k in
            ("checks","edits","guest_attempts","codex_invocations","api_key_calls")),"Unexpected action")
    total=0
    for i,((path,a,b),batch,citation) in enumerate(zip(todo,observations,r["references"])):
        observed,prompt=batch
        item=observed["result"]
        lo=(a-1)*64 if big else 0
        hi=min(b*64,len(bodies[path])) if big else len(bodies[path])
        body=bodies[path][lo:hi]
        require(prompt["event"]=="decision_required" and observed["event"]=="observation" and
                item["span"]==refs[i] and not item["editable"] and item["more"] is (hi<len(bodies[path])) and
                item["path"]==citation["path"]==path and item["text"].encode()==body and
                citation["from"]==lo and citation["to"]==hi and citation["revision"]==r["base"]
                and citation["content"]==digest("bolt.span/1",body),"Changed bytes, page boundary or reference")
        total+=len(body)
    require(total==len(target),"Incomplete result")
    review(binary,folder,project,env,r)
    return dict(calls_ns=calls,open_ns=opened-start,wall_ns=ready-opened,finish_ns=delivered-ready,
                exit_ns=end-delivered,process_ns=end-start,bytes=total,decisions=len(calls)+1,
                references=len(refs),match=True,base=r["base"],checker=r["checker"],task=r["task"],
                pss_kib=r["memory"]["controller_pss_peak_sample_kib"])


def review(binary,folder,project,env,r):
    saved=subprocess.run([binary,"--state",folder/"state","--json","review",r["task"]],cwd=project,env=env,
                         stdin=subprocess.DEVNULL,capture_output=True,timeout=10,check=True)
    require(json.loads(saved.stdout.splitlines()[-1])["receipt"]==r,"Durable receipt changed")


def native(peer,fixture,case):
    _,bodies,target=fixture
    calls=[]
    total=0
    if case=="single":
        calls.append(peer.search())
    for path in ([HIT] if case=="single" else list(bodies)):
        data,ns=peer.read(path)
        calls.append(ns)
        require(data==bodies[path],"Codex returned different bytes")
        total+=len(data)
    if case=="single":
        require(data.splitlines(True)[LINE-1]==target,"Wrong hit")
    else:
        require(total==len(target),"Missing read")
    return dict(calls_ns=calls,wall_ns=sum(calls),bytes=total,match=True)


def compare_case(folder,case,n,fixture,executables,file,peer):
    project,bodies,_=fixture
    original=tree(project)
    pilot="variant" in executables
    witness=expected(bodies,case) if KINDS[case]=="search" else None
    times={k:[] for k in arms(case,pilot)}
    for i,arm in cycles(case,n,pilot):
        signal.alarm(30)
        if arm=="codex":
            result=native(peer,fixture,case)
        else:
            binary=executables["preview" if arm=="preview" else "variant"]
            with tempfile.TemporaryDirectory(dir=folder) as task:
                if witness:
                    result=run_one(binary,executables["codex"],Path(task),project,arm,case,witness)
                else:
                    result=read_files(binary,Path(task),fixture,arm=="inline")
        record(file,dict(name=case,arm=arm,trial=i,**result))
        signal.alarm(0)
        if i:
            times[arm].append(result["wall_ns"])
        if i and i%25==0 and arm=="preview":
            print(f"{case} · cycle {i}/{n}",file=sys.stderr,flush=True)
    require(original==tree(project),"Changed fixture")
    for arm,values in times.items():
        stats=distribution(values)
        print(f"{case:9} {arm:8} n={n} median {stats['p50']/1e6:.3f} ms",flush=True)


def fingerprint(path,full):
    # Short, local diagnostics never authorize reuse or feed release evidence.
    if full:
        with path.open("rb") as stream:
            return {"sha256":hashlib.file_digest(stream,"sha256").hexdigest()}
    s=path.stat()
    return {"bytes":s.st_size,"mtime_ns":s.st_mtime_ns,"ctime_ns":s.st_ctime_ns,
            "inode":s.st_ino,"device":s.st_dev}


def measure(executables,out,count,client_checks):
    # A process-local subreaper collects any orphaned client helpers in the Linux lab.
    require(ctypes.CDLL(None).prctl(36,1,0,0,0)==0,"Linux child subreaper unavailable")
    with tempfile.TemporaryDirectory(prefix="bolt-files-") as tmp,out.open("x",encoding="utf-8") as file:
        folder=Path(tmp)
        fixtures={k:inputs(folder,k) for k in ("search","reads","large")}
        info=header("codex-files",fixtures,SOURCES)
        info.update(trials=count,client_checks=client_checks)
        env=clean_env(folder)
        full = count>=100
        info["identity"]="sha256" if full else "metadata-only"
        rg = Path(shutil.which("rg",path=env["PATH"])).resolve(strict=True)
        pinned = {**executables,"rg":rg}
        original = {key:fingerprint(p,full) for key,p in pinned.items()}
        info["executables"]={key:{**original[key],"version":subprocess.check_output(
            [p,"--version"],env=env,cwd=folder,text=True,timeout=6).splitlines()[0]} for key,p in pinned.items()}
        # Only the generated fixtures have any file handles. One disposable app-server
        # handles all native lookups. Each Bolt grant still has a fresh task and state.
        paths={name:root/name for root,bodies,_ in fixtures.values() for name in bodies}
        require(len(paths)==sum(len(f[1]) for f in fixtures.values()),"Duplicate generated path")
        home=folder/"home"
        home.mkdir()
        signal.alarm(20)
        opened=clock()
        peer=Files(executables["codex"],fixtures["search"][0],dict(clean_env(home),CODEX_HOME=str(home)),paths)
        try:
            peer.initialize()
            signal.alarm(0)
            info["app_open_ns"]=clock()-opened
            record(file,info)
            for case in ("single","reads","large"):
                compare_case(folder,case,count,fixtures[KINDS[case]],executables,file,peer)
            signal.alarm(10)
            close(peer.p)
        finally:
            stop(peer.p)
            signal.alarm(0)
        if "variant" in executables:
            compare_case(folder,"multiple",count,fixtures["search"],executables,file,None)
        if client_checks:
            compare_case(folder,"client",client_checks,fixtures["search"],executables,file,None)
        signal.alarm(10)
        reaped=0
        while True:
            try:
                _,status=os.waitpid(-1,0)
            except ChildProcessError:
                break
            require(os.waitstatus_to_exitcode(status)==0,"Local client helper exited abnormally")
            reaped+=1
        signal.alarm(0)
        require(all(fingerprint(p,full)==original[key] for key,p in pinned.items()),"Binary changed")
        record(file,dict(end=environment(),reaped=reaped))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("preview",type=Path)
    parser.add_argument("--pilot",type=Path)
    parser.add_argument("--codex",type=Path,default=shutil.which("codex"))
    parser.add_argument("--out",type=Path,required=True,help="New JSON Lines file")
    parser.add_argument("--cycles",type=int,default=3,help="Measured repetitions, default 3")
    parser.add_argument("--client-checks",type=int,default=0,help="Optional fresh official MCP sessions per build")
    args=parser.parse_args()
    require(args.codex and 1<=args.cycles<=1000 and 0<=args.client_checks<=100,"Invalid limits or missing Codex")
    executables=dict(preview=args.preview,codex=args.codex)
    if args.pilot:
        executables["variant"]=args.pilot
    signal.signal(signal.SIGALRM,timeout)
    start=clock()
    if args.cycles<100:
        print("Quick diagnostic · executable metadata only · no release claim",flush=True)
    measure({k:v.resolve(strict=True) for k,v in executables.items()},args.out,args.cycles,args.client_checks)
    print(f"Completed in {(clock()-start)/1e9:.2f} s. No model or project code ran.",flush=True)


if __name__=="__main__":
    main()
