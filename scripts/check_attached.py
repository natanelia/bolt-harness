#!/usr/bin/env python3
"""Verify grouped reads via an ephemeral Codex client and the actual MCP tool transport."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from check_codex import Peer
from check_evidence import digest
from citation_pairs import connect
from compare_codex import assemble
from compare_files import review
from search_fixtures import clean_env, inputs, require, sha, tree
from search_sessions import clock, stop


def unsubscribe(peer,thread):
    """Acknowledge release of this one ephemeral subscription before closing the pipe."""
    peer.seq += 1
    peer.send(dict(jsonrpc="2.0",id=peer.seq,method="thread/unsubscribe",params=dict(threadId=thread)))
    for _ in range(64):
        line = peer.queue.get(timeout=5)
        require(line,"Client exited without acknowledging unsubscribe")
        row = json.loads(line)
        if "id" not in row:
            continue
        require(row["id"]==peer.seq and "method" not in row and "error" not in row
                and row["result"]["status"]=="unsubscribed","Failed to release the ephemeral thread")
        return
    raise ValueError("Missing thread/unsubscribe response")


def exercise(binary, codex, folder, pair=None):
    project, home, state = folder/"code", folder/"profile", folder/"state"
    project.mkdir()
    home.mkdir()
    cases = {}
    for case in ("reads","large"):
        _, sources, output = inputs(project,case)
        cases[case] = ({case+"/"+name:data for name,data in sources.items()}, output)
    original = tree(project)
    env = dict(clean_env(home),CODEX_HOME=str(home))
    argv = ["mcp","--base",str(project),"--state",str(state),"--context","reads","--context","large"]
    server = "mcp_servers.bolt={command="+json.dumps(str(binary))+",args="+json.dumps(argv)+"}"
    cmd = [codex,"--no-daemon","app-server","--stdio","-c",server,
           "-c","analytics.enabled=false","-c","feedback.enabled=false","--disable","apps",
           "--disable","plugins","--disable","hooks","--disable","multi_agent","--enable","skip_host_skill_discovery"]
    version = subprocess.check_output([codex,"--version"],cwd=folder,env=env,timeout=6,text=True).strip()
    start = clock()
    process = subprocess.Popen(cmd,cwd=folder,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL)
    try:
        peer = Peer(process)
        thread = connect(peer,folder)
        connected = clock()
        opening = peer.tool(thread,"bolt_start",mode="ask",goal="Read and cite the selected tables.")
        opened = clock()
        require(opening[0]["event"]=="plan" and opening[-1]["event"]=="decision_required","Missing plan")
        if pair is not None:
            pair.open(peer,project)
        refs, expected, measurements = [], [], {}
        for case,(sources, output) in cases.items():
            if pair is not None and pair.first[case]:
                pair.control(case,sources)
            sent = clock()
            events = peer.tool(thread,"bolt_inspect",files=list(sources))
            body, handles = assemble(events[:-1],sources,len(output),len(refs)+1)
            elapsed = clock() - sent
            require(body==output and events[-1]["event"]=="decision_required","Unexpected group result")
            if pair is not None and not pair.first[case]:
                pair.control(case,sources)
            refs.extend(handles)
            for name,content in sources.items():
                expected.append({"path":name,"line":1,"from":0,"to":len(content),
                                 "revision":opening[0]["base"],"content":digest("bolt.span/1",content)})
            measurements[case]=dict(wall_ns=elapsed,bytes=len(output),pages=len(events)-1,spans=len(handles))
        final, = peer.tool(thread,"bolt_finish",answer="Cited the selected tables.",refs=refs)
        r = final["receipt"]
        require(final["status"]==r["status"]=="answered" and r["references"]==expected and
                final["exit"]==0 and r["usage"]["decisions"]==3 and not r["host_changes"] and
                not r["unresolved_effects"] and all(r["usage"][k]==0 for k in
                ("codex_invocations","api_key_calls","edits","checks","guest_attempts")),"Incorrect receipt")
        if pair is not None:
            pair.finish(r)
        begin_release = clock()
        unsubscribe(peer,thread)
        released = clock()
        process.stdin.close()
        require(process.wait(timeout=8)==0,"App-server shutdown failed")
        ended=clock()
    finally:
        stop(process)
    require(tree(project)==original,"Unexpected project change")
    review(binary,folder,project,env,r)
    return dict(schema="bolt.attached/1",version=version,binary_sha256=sha(binary),task=r["task"],
                base=r["base"],checker=r["checker"],open_ns=opened-connected,connect_ns=connected-start,
                process_ns=ended-start,measurements=measurements,decisions=r["usage"]["decisions"],status="answered",
                model_calls=0,references=expected,review=True,unsubscribe_ns=released-begin_release)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary",type=Path)
    parser.add_argument("--codex",type=Path,default=shutil.which("codex"))
    parser.add_argument("--out",type=Path)
    args = parser.parse_args()
    require(args.codex,"Codex is unavailable")
    with tempfile.TemporaryDirectory(prefix="bolt-attached-") as tmp:
        report = exercise(args.binary.resolve(strict=True),args.codex.resolve(strict=True),Path(tmp))
    if args.out:
        with args.out.open("x",encoding="utf-8") as f:
            f.write(json.dumps(report,sort_keys=True,indent=2)+"\n")
    print("Verified two MCP reads, ten references and a matching review",report["measurements"])


if __name__=="__main__":
    main()
