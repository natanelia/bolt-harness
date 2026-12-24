#!/usr/bin/env python3
"""Time tools in one local Codex client with fresh, ephemeral Bolt tasks. No inference."""
import argparse
import ctypes
import hashlib
import json
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile

import bench_queries
from check_attached import unsubscribe
from check_codex import Peer
from check_evidence import digest
from compare import distribution
from compare_codex import assemble, timeout
from compare_files import fingerprint, review
from compare_releases import plan
from measure_attached import Pair, collect_helpers, order, PROGRAMS
from measure_cli import fixture
from search_fixtures import clean_env, environment, inputs, record, require, sha, tree
from search_sessions import clock, stop

SCRIPTS = [Path(__file__), Path(__file__).with_name("compare_releases.py"), Path(bench_queries.__file__), *PROGRAMS]
GOAL = "Use Gray and preserve the mark."


def workload(root, case):
    if case=="search":
        project,files,_ = inputs(root,"search")
        return project, ["--read","label.ts","--context","support"], bench_queries.oracle(files)
    project = root/"code"
    if case == "focus":
        original = fixture(project)
        return project, ["--file","label.ts","--contract",str(project/"checks.json")], original
    tables = {}
    project.mkdir()
    for name in ("reads", "large"):
        _, files, target = inputs(project,name)
        tables[name] = ({name+"/"+key:text for key,text in files.items()},target)
    return project, ["--context","reads","--context","large"], tables


def repairs(call, focus, source):
    args = {"focus":"label.ts"} if focus else {}
    opening = call("start", mode="fix",goal=GOAL,**args)
    inspect = opening if focus else call("inspect",path="label.ts",start=1,end=0,query="")
    observation, = [e["result"] for e in inspect if e.get("op")=="inspect"]
    require(observation["text"].encode()==source and observation["editable"] is True
            and observation["base"]=="r0" and observation["span"]=="s1", "Different first observation")
    answer = call("change",base="r0",edits=[dict(span=observation["span"],old="Grey",new="Gray")])
    r = answer[-1]["receipt"]
    require(r["status"]=="verified" and r["before"]["passed"]==r["after"]["passed"]==3
            and r["before"]["skips"]==r["after"]["skips"]==0
            and r["usage"]["decisions"]==(1 if focus else 2) and r["usage"]["checks"]==2
            and r["usage"]["edits"]==1,"Unexpected decision count or grade")
    return r, dict(focus=focus,observation=sha_bytes(observation["text"].encode()),
                   candidate=r["candidate"], patch=r["patch_digest"],first_valid_us=r["first_eligible_us"],
                   evidence=[r[k]["observed_digest"] for k in ("before","after")])


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def tables(call, first, cases, peer, project):
    opening = call("start",mode="ask",goal="Read and cite the selected tables.")
    pair = Pair(first)
    pair.open(peer,project)
    refs, citations, measurements = [], [], {}
    for name, (sources, target) in cases.items():
        if first[name]:
            pair.control(name,sources)
        start = clock()
        result = call("inspect",files=list(sources))
        output, handles = assemble(result[:-1],sources,len(target),len(refs)+1)
        duration = clock()-start
        require(output==target,"Wrong complete source bytes")
        if not first[name]:
            pair.control(name,sources)
        refs.extend(handles)
        for path, body in sources.items():
            citations.append(dict(path=path, line=1, to=len(body), revision=opening[0]["base"],
                                  content=digest("bolt.span/1",body),**{"from":0}))
        measurements[name] = dict(wall_ns=duration,sha256=sha_bytes(output),bytes=len(output),
                                  pages=len(result)-1,spans=len(handles))
    final, = call("finish",answer="Cited the selected tables.",refs=refs)
    r = final["receipt"]
    require(r["status"]=="answered" and r["references"]==citations and r["usage"]["decisions"]==3
            and not r["usage"]["checks"] and not r["usage"]["edits"],"Missing answer or citation")
    pair.finish(r)
    return r, dict(measurements=measurements, references=citations,**pair.out)


def search(call, first, witness, peer, project, rg):
    # Only this synthetic fixture and fixed read-only command enter the comparison.
    # Use the same single sequential response queue as the native read comparison.
    def native():
        peer.seq += 1
        request = dict(jsonrpc="2.0",id=peer.seq,method="command/exec",
                       params=bench_queries.parameters(rg,project))
        started = clock()
        peer.send(request)
        while True:
            line = peer.queue.get(timeout=8)
            require(line and len(line)<=65536,"Missing or oversized command response")
            msg = json.loads(line)
            if "id" not in msg:
                continue
            require(msg["id"]==peer.seq and "result" in msg and "method" not in msg,
                    "Codex read-only search unavailable")
            return bench_queries.verified(msg["result"],started,witness)

    opening = call("start",mode="ask",goal="Locate four declarations.")
    if first:
        control = native()
    started = clock()
    event,prompt = call("inspect",queries=bench_queries.WORDS,include_line=True)
    results = event["result"]["results"]
    hits = [e["citation"] for e in results]
    lines = sorted(f"{c['path']}:{c['start']}:{c['text'].rstrip()}" for c in hits)
    elapsed = clock()-started
    if not first:
        control = native()
    require(event["op"]=="inspect" and prompt["event"]=="decision_required" and lines==witness[2]
            and results==[dict(q,query=w) for q,w in zip(witness[0],bench_queries.WORDS,strict=True)],
            "Search result differs from the independent line scan")
    end, = call("finish",answer="Located all four declarations.",refs=[c["span"] for c in hits])
    r = end["receipt"]
    refs = [dict(item,revision=opening[0]["base"]) for item in witness[1]]
    require(r["status"]=="answered" and r["references"]==refs and r["usage"]["decisions"]==2
            and not r["usage"]["checks"] and not r["usage"]["edits"],"Incomplete grouped investigation")
    measured = dict(sha256=sha_bytes("\n".join(lines).encode()),requests=1,wall_ns=elapsed,match=True)
    return r, dict(native_first=first,native=control,measurements=measured,references=refs)


def exercise(peer, binary, root, project, env, case, inputs_used, arg, seen, rg):
    start = clock()
    joined = peer.rpc("thread/start",cwd=str(root),ephemeral=True,sandbox="read-only",approvalPolicy="never")
    thread = joined["thread"]["id"]
    opened = clock()
    require(thread not in seen,"Unexpected thread reuse")
    seen.add(thread)
    calls = []
    seq = 0
    task = None

    def call(name, **options):
        nonlocal seq, task
        begin = clock()
        events = peer.tool(thread,"bolt_"+name,**options)
        calls.append(dict(name=name,ns=clock()-begin))
        if task is None:
            task = events[0]["task"]
            require(name=="start" and events[0]["event"]=="plan","Missing opening plan")
        for event in events:
            seq += 1
            require(event["seq"]==seq and event["task"]==task and event["schema"]=="bolt.event/1",
                    "Mixed events or dropped record")
        require(events[-1]["event"]==("terminal" if name in ("finish","change") else "decision_required"),
                "Unexpected task state")
        return events

    if case=="focus":
        r, details = repairs(call,arg,inputs_used)
    elif case=="search":
        r, details = search(call,arg,inputs_used,peer,project,rg)
    else:
        r, details = tables(call,arg,inputs_used,peer,project)
    delivered = clock()
    unsubscribe(peer,thread)
    released = clock()
    require(task not in seen and task==r["task"] and r["exit"]==0 and not r["host_changes"]
            and not r["unresolved_effects"] and all(not r["usage"][k] for k in
                ("api_key_calls","codex_invocations","guest_attempts","invalid_actions","repeated_reads")),
            "Task reuse, failure or unauthorized effect")
    seen.add(task)
    review(binary,root,project,env,r)
    return dict(thread_ns=opened-start,task_ns=delivered-opened,unsubscribe_ns=released-delivered,
                review_ns=clock()-released,calls=calls,status=r["status"],base=r["base"],task=task,
                checker=r["checker"],pss_kib=r["memory"]["controller_pss_peak_sample_kib"],
                decisions=r["usage"]["decisions"],checks=r["usage"]["checks"],**details)


def sequence(case,cycles):
    if case=="focus":
        for i,arm in plan("repair",cycles):
            yield i, arm=="candidate"
    elif case=="search":
        # Each task includes both calls. Use a balanced randomized first arm.
        for i,first in enumerate(order(cycles)):
            yield i,first["reads"]
    else:
        yield from enumerate(order(cycles))


def report(case,rows):
    if case=="focus":
        for focused in [False,True]:
            values = [r["task_ns"] for r in rows if r["focus"]==focused]
            print(f"{'focused' if focused else 'explicit'} task median {distribution(values)['p50']/1e6:.3f} ms")
    elif case=="search":
        for key,tag in (("native","Codex rg"),("measurements","Bolt MCP")):
            summary = distribution([r[key]["wall_ns"] for r in rows])
            print(f"{tag} p50 {summary['p50']/1e6:.3f} ms   p95 {summary['p95']/1e6:.3f} ms")
    else:
        for name in ("reads","large"):
            for key,tag in (("native","Codex native"),("measurements","Bolt MCP")):
                summary = distribution([r[key][name]["wall_ns"] for r in rows])
                print(f"{name:6} {tag:13} p50 {summary['p50']/1e6:.3f} ms   p95 {summary['p95']/1e6:.3f} ms")


def run(binary,codex,root,log,cycles,case):
    home = root/"profile"
    home.mkdir()
    env = dict(clean_env(home),CODEX_HOME=str(home))
    project,scope,data = workload(root,case)
    original = tree(project)
    paths = dict(bolt=binary,codex=codex)
    if case=="search":
        paths["rg"] = Path(shutil.which("rg",path=env["PATH"])).resolve(strict=True)
    hashes = {k:fingerprint(v,True)["sha256"] for k,v in paths.items()}
    argv = ["mcp","--base",str(project),"--state",str(root/"state"),*scope]
    config = "mcp_servers.bolt={command="+json.dumps(str(binary))+",args="+json.dumps(argv)+"}"
    cmd = [codex,"--no-daemon","app-server","--stdio","-c",config,
           "-c","analytics.enabled=false","-c","feedback.enabled=false","--disable","apps",
           "--disable","plugins","--disable","hooks","--disable","multi_agent","--enable","skip_host_skill_discovery"]
    record(log,dict(schema="bolt.warm-client/1",trials=cycles,case=case,executables=hashes,
                    source={p.name:sha(p) for p in SCRIPTS},start=environment(),inference=False))
    rows, seen = [], set()
    signal.alarm(15)
    start = clock()
    process = subprocess.Popen(cmd,cwd=root,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL)
    try:
        peer = Peer(process)
        peer.rpc("initialize",clientInfo={"name":"bolt_local_bench","version":"1.0.0"},
                 capabilities={"experimentalApi":True})
        peer.send(dict(jsonrpc="2.0",method="initialized"))
        record(log,dict(connect_ns=clock()-start))
        witness = None
        for i,arg in sequence(case,cycles):
            signal.alarm(12)
            row = exercise(peer,binary,root,project,env,case,data,arg,seen,paths.get("rg"))
            record(log,dict(trial=i,**row))
            signal.alarm(0)
            if case=="focus":
                active = [row[k] for k in ("checker","base","candidate","patch","observation","evidence")]
                if witness is None:
                    witness = active
                require(witness==active,"Different result with preselected inspection")
            if i:
                rows.append(row)
                if i%25==0 and (case!="focus" or len(rows)%2==0):
                    print(f"Completed {i}/{cycles}",flush=True)
        signal.alarm(10)
        process.stdin.close()
        require(process.wait(timeout=8)==0,"Codex failed to exit cleanly")
    finally:
        stop(process)
    helpers = collect_helpers()
    signal.alarm(0)
    elapsed = clock()-start
    require(original==tree(project) and hashes=={k:fingerprint(v,True)["sha256"] for k,v in paths.items()},"Source or binary changed")
    record(log,dict(end=environment(),process_ns=elapsed,helpers=helpers))
    print(f"One Codex client, {len(rows)} measured tasks, {elapsed/1e9:.2f} s including warm-up and review")
    report(case,rows)
    require(not any(h["exit"] for h in helpers),"Child exit incident recorded in final row")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary",type=Path)
    parser.add_argument("--codex",type=Path,default=shutil.which("codex"))
    parser.add_argument("--case",choices=("read","focus","search"),default="read")
    parser.add_argument("--cycles",type=int,default=3)
    parser.add_argument("--out",type=Path,required=True)
    args = parser.parse_args()
    require(1<=args.cycles<=1000 and args.codex is not None,"Check Codex path and cycle count")
    require(ctypes.CDLL(None).prctl(36,1,0,0,0)==0,"Linux subreaper unavailable")
    signal.signal(signal.SIGALRM,timeout)
    with tempfile.TemporaryDirectory(prefix="bolt-bench-") as tmp,args.out.open("x",encoding="utf-8") as log:
        run(args.binary.resolve(strict=True),args.codex.resolve(strict=True),Path(tmp),log,args.cycles,args.case)


if __name__=="__main__":
    main()
