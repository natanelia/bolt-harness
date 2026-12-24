#!/usr/bin/env python3
"""Four independent literal lookups versus one grouped lookup and one native Codex rg command."""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import signal
import tempfile

from check_evidence import digest
from compare import distribution
from compare_codex import PROGRAMS, timeout
from compare_files import fingerprint, review
from search_codex import Files
from search_fixtures import clean_env, environment, header, inputs, record, require, tree
from search_sessions import clock, close, encode, response, start_peer, stop

SEED = 61704
SCRIPTS = [Path(__file__),*PROGRAMS]
WORDS = ("x + 111 + 69.5","x + 009 + 15.5","x + 077 + 39.5","x + 000 + 24.5")


def plan(cycles):
    rng = random.Random(SEED)
    for i in range(cycles+1):
        arms = ["single","group","codex"]
        if i:
            rng.shuffle(arms)
        for arm in arms:
            yield i,arm


def oracle(bodies):
    expected, refs, lines = [], [], []
    for i,word in enumerate(WORDS):
        found = []
        for path,body in bodies.items():
            offset = 0
            for line,src in enumerate(body.splitlines(True),1):
                if word.encode() in src:
                    require(src.count(word.encode())==1 and src.endswith(b"\n"),"Changed line")
                    found.append((path,offset,line,src))
                offset += len(src)
        (path,offset,line,src), = found
        pos = src.index(word.encode())
        text = src.decode()
        lines.append(f"{path}:{line}:{text.rstrip()}")
        expected.append(dict(matches=1,truncated=False,scope="selected files only",edit="read only",
                       hits=[dict(path=path,line=line,byte=offset+pos,excerpt=text[pos:].rstrip())],
                       citation=dict(path=path,start=line,end=line,span=f"s{i+1}",base="r0",
                                     more=offset+len(src)<len(bodies[path]),editable=False,new_file=False,text=text)))
        refs.append({"path":path,"line":line,"from":offset,"to":offset+len(src),"content":digest("bolt.span/1",src)})
    require(len(set(lines))==len(WORDS),"Queries are not independent")
    fingerprint = hashlib.sha256("\n".join(sorted(lines)).encode()).hexdigest()
    return expected,refs,sorted(lines),fingerprint


def parameters(rg, project):
    # One fixed, multi-pattern command against the generated tree. No user input.
    args = [str(rg),"--no-config","--no-ignore","--hidden","-nHF",
            "--no-heading","--color","never","-j1",*[a for w in WORDS for a in ("-e",w)],"--","."]
    return dict(command=args,cwd=str(project),timeoutMs=7000,
                sandboxPolicy=dict(type="readOnly",networkAccess=False))


def native(peer,witness):
    r,start = peer.rpc("command/exec",**parameters(peer.rg,peer.project))
    return verified(r,start,witness)


def verified(r,start,witness):
    lines = sorted(line.removeprefix("./") for line in r["stdout"].splitlines())
    ready = clock()
    require(r["exitCode"]==0 and not r["stderr"] and lines==witness[2],"Wrong rg output")
    return dict(requests=1,wall_ns=ready-start,match=True,sha256=witness[3])


def bolt(binary,root,project,group,witness):
    env = clean_env(root)
    cmd = [binary,"--json","--state",root/"state","ask","Locate four declarations.","--provider","session",
           "--context","support","--read","label.ts"]
    requests = ([dict(op="inspect",queries=WORDS,include_line=True)] if group else
                [dict(op="inspect",query=q,include_line=True,path="") for q in WORDS])
    start = clock()
    p = start_peer(cmd,project,env)

    def send(item):
        p.stdin.write(encode(item))
        p.stdin.flush()
        return response(p)

    try:
        plan,prompt = response(p)
        opened = clock()
        output = []
        for req in requests:
            item,prompt = send(req)
            require(item["op"]=="inspect" and prompt["event"]=="decision_required","Missing observation")
            if group:
                for index,row in enumerate(item["result"]["results"]):
                    require(row.pop("query")==WORDS[index],"Wrong response order")
                    output.append(row)
            else:
                output.append(item["result"])
        handles = [item["citation"]["span"] for item in output]
        ready = clock()
        end, = send(dict(op="finish",answer="Located all four declarations.",refs=handles))
        delivered = clock()
        close(p)
        exited = clock()
    finally:
        stop(p)
    r = end["receipt"]
    require(plan["event"]=="plan" and r["base"]==plan["base"] and end["event"]=="terminal" and
            end["exit"]==0 and r["status"]==end["status"]=="answered" and not r["host_changes"]
            and not r["unresolved_effects"] and output==witness[0]
            and r["references"]==[dict(ref,revision=r["base"]) for ref in witness[1]]
            and r["usage"]["decisions"]==len(requests)+1 and
            all(r["usage"][key]==0 for key in ("edits","checks","guest_attempts","api_key_calls",
                                                 "codex_invocations","invalid_actions","repeated_reads")),
            "Incomplete search result or unexpected effect")
    review(binary,root,project,env,r)
    return dict(open_ns=opened-start,wall_ns=ready-opened,finish_ns=delivered-ready,exit_ns=exited-delivered,
                process_ns=exited-start,requests=len(requests),decisions=len(requests)+1,base=r["base"],
                task=r["task"],checker=r["checker"],references=r["references"],match=True,sha256=witness[3],
                pss_kib=r["memory"]["controller_pss_peak_sample_kib"])


def bench(exes,root,log,n):
    project,bodies,body = inputs(root,"search")
    original = tree(project)
    witness = oracle(bodies)
    home = root/"home"
    home.mkdir()
    env = dict(clean_env(home),CODEX_HOME=str(home))
    meta = header("grouped-literals",{"search":(project,bodies,body)},SCRIPTS)
    signal.alarm(15)
    start = clock()
    peer = Files(exes["codex"],project,env,{})
    try:
        peer.initialize()
        exes["rg"] = peer.rg
        binaries = {k:fingerprint(p,True)["sha256"] for k,p in exes.items()}
        meta.update(seed=SEED,trials=n,queries=WORDS,executables=binaries,ready_ns=clock()-start,
                    expected=witness[3])
        record(log,meta)
        rows = []
        for index,arm in plan(n):
            signal.alarm(12 if n>=100 else 5)
            with tempfile.TemporaryDirectory(dir=root) as temp:
                result = (native(peer,witness) if arm=="codex" else
                          bolt(exes["bolt"],Path(temp),project,arm=="group",witness))
            signal.alarm(0)
            record(log,dict(trial=index,arm=arm,**result))
            if index:
                rows.append((arm,result))
                if len(rows)%75==0:
                    print(f"Completed {index}/{n}",flush=True)
        signal.alarm(10)
        close(peer.p)
    finally:
        stop(peer.p)
    reaped = 0
    while True:
        try:
            _,status = os.waitpid(-1,0)
        except ChildProcessError:
            break
        require(os.waitstatus_to_exitcode(status)==0,"Unexpected child exit")
        reaped += 1
    signal.alarm(0)
    require(original==tree(project) and binaries=={k:fingerprint(p,True)["sha256"] for k,p in exes.items()},"Changed executable or data")
    record(log,dict(reaped=reaped,end=environment()))
    for arm in ("single","group","codex"):
        dist = distribution([r["wall_ns"] for name,r in rows if name==arm])
        print(f"{arm:7} tool p50 {dist['p50']/1e6:.3f} ms   p95 {dist['p95']/1e6:.3f} ms")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary",type=Path)
    parser.add_argument("--codex",type=Path,default=shutil.which("codex"))
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--cycles",type=int,default=3)
    args = parser.parse_args()
    require(1<=args.cycles<=1000 and args.codex is not None,"Missing Codex CLI or invalid cycle count")
    require(ctypes.CDLL(None).prctl(36,1,0,0,0)==0,"Linux subreaper unavailable")
    signal.signal(signal.SIGALRM,timeout)
    with tempfile.TemporaryDirectory(prefix="bolt-query-") as temp,args.out.open("x",encoding="utf-8") as log:
        bench(dict(bolt=args.binary.resolve(strict=True),codex=args.codex.resolve(strict=True)),Path(temp),log,args.cycles)


if __name__=="__main__":
    main()
