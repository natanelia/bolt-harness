#!/usr/bin/env python3
"""Exercise both Bolt transports directly with the same ten files as the Codex bridge trial."""
import argparse
import json
from pathlib import Path
import random
import signal
import tempfile

from check_evidence import digest
from compare import distribution
from compare_codex import PROGRAMS, assemble
from compare_files import review
from search_fixtures import clean_env, environment, inputs, record, require, sha, tree
from search_sessions import HERE, clock, close, encode, read_json, response, start_peer, stop, timeout

PROGRAMS = [Path(__file__),HERE/"search_fixtures.py",*PROGRAMS]
SEED = 51010


def plan(cycles):
    rng = random.Random(SEED)
    for i in range(cycles+1):
        arms = ["session","mcp"]
        if i:
            rng.shuffle(arms)
        for arm in arms:
            yield i,arm


def direct(binary,arm,folder,project,cases):
    env = clean_env(folder)
    args = ["--base",project,"--state",folder/"state","--context","reads","--context","large"]
    goal = "Read and cite the selected tables."
    mcp = arm=="mcp"
    cmd = [binary,"mcp",*args] if mcp else [binary,"--json","ask",goal,"--provider","session",*args]
    start = clock()
    peer = start_peer(cmd,folder,env)
    seq = 0

    def send(**fields):
        peer.stdin.write(encode(dict(jsonrpc="2.0",**fields) if mcp else fields))
        peer.stdin.flush()

    def rpc(method,**params):
        nonlocal seq
        seq += 1
        send(method=method,id=seq,params=params)
        row = read_json(peer)
        require(row["id"]==seq and "error" not in row,"Wrong MCP response")
        return row["result"]

    def action(name,**args):
        if not mcp:
            send(op=name,**args)
            return response(peer)
        result = rpc("tools/call",name="bolt_"+name,arguments=args)
        require(not result["isError"],"Tool error")
        return json.loads(result["content"][0]["text"])["events"]

    try:
        if mcp:
            rpc("initialize",protocolVersion="2025-11-25",capabilities={},clientInfo={"name":"fixture","version":"1"})
            send(method="notifications/initialized")
            plan = action("start",mode="ask",goal=goal)
        else:
            plan = response(peer)
        opened = clock()
        require(plan[0]["event"]=="plan" and plan[-1]["event"]=="decision_required","Missing opening")
        metrics,refs,expected = {},[],[]
        for case,(sources,original) in cases.items():
            request = clock()
            events = action("inspect",files=list(sources))
            body,handles = assemble(events[:-1],sources,len(original),len(refs)+1)
            elapsed = clock()-request
            require(body==original and events[-1]["event"]=="decision_required","Incomplete read")
            refs.extend(handles)
            metrics[case] = dict(wall_ns=elapsed,bytes=len(original),pages=len(events)-1,spans=len(handles))
            for path,data in sources.items():
                expected.append({"path":path,"line":1,"from":0,"to":len(data),
                                 "revision":plan[0]["base"],"content":digest("bolt.span/1",data)})
        terminal, = action("finish",answer="Cited the selected tables.",refs=refs)
        delivered = clock()
        close(peer)
        end = clock()
    finally:
        stop(peer)
    r = terminal["receipt"]
    require(terminal["status"] == r["status"] == "answered" and terminal["exit"]==0
            and r["references"]==expected and r["usage"]["decisions"]==3 and
            not r["host_changes"] and not r["unresolved_effects"] and
            all(r["usage"][k]==0 for k in ("codex_invocations","api_key_calls","edits","checks","guest_attempts")),
            "Unexpected result")
    review(binary,folder,project,env,r)
    return dict(measurements=metrics,process_ns=end-start,open_ns=opened-start,exit_ns=end-delivered,
                status=r["status"],decisions=r["usage"]["decisions"],task=r["task"],base=r["base"],
                checker=r["checker"],references=r["references"],pss_kib=r["memory"]["controller_pss_peak_sample_kib"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary",type=Path)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--cycles",type=int,default=3)
    args = parser.parse_args()
    require(1<=args.cycles<=1000,"Invalid cycle count")
    signal.signal(signal.SIGALRM,timeout)
    binary = args.binary.resolve(strict=True)
    pinned = sha(binary)
    with tempfile.TemporaryDirectory(prefix="bolt-transports-") as base,args.out.open("x",encoding="utf-8") as out:
        root = Path(base)
        project = root/"code"
        project.mkdir()
        cases = {}
        for case in ("reads","large"):
            _,sources,body = inputs(project,case)
            cases[case] = ({case+"/"+path:data for path,data in sources.items()},body)
        before = tree(project)
        results = {"mcp":[],"session":[]}
        record(out,dict(schema="bolt.transports/1",seed=SEED,trials=args.cycles,executable=pinned,
                        source={p.name:sha(p) for p in PROGRAMS},start=environment()))
        for i,arm in plan(args.cycles):
            signal.alarm(20)
            with tempfile.TemporaryDirectory(dir=root) as folder:
                row = direct(binary,arm,Path(folder),project,cases)
            signal.alarm(0)
            record(out,dict(arm=arm,trial=i,**row))
            if i:
                results[arm].append(row)
        require(tree(project)==before and sha(binary)==pinned,"Changed file or executable")
        record(out,dict(end=environment()))
        for arm,rows in results.items():
            for name in cases:
                values = distribution([r["measurements"][name]["wall_ns"] for r in rows])
                print(arm,name,values)


if __name__=="__main__":
    main()
