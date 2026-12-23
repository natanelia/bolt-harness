"""Compare two-step lookup with explicit single-hit citations. Synthetic sources, no inference."""
import json
import subprocess

from check_codex import Peer
from check_evidence import digest
from search_fixtures import PATTERN, clean_env, require
from search_sessions import clock, close, encode, response, start_peer, stop


GRANTS = ["--read","label.ts","--context","support"]
GOAL = "Find and cite the first declaration with this offset in selected path order."


def expected(bodies,case):
    needle = "x + 111 +" if case=="multiple" else PATTERN
    hits = []
    for name,body in sorted(bodies.items()):
        offset = 0
        for i,line in enumerate(body.splitlines(True),1):
            pos = line.find(needle.encode())
            if pos!=-1:
                require(line.count(needle.encode())==1,"Ambiguous test fixture")
                hits.append(dict(path=name,line=i,byte=offset+pos,excerpt=line[pos:].decode().removesuffix("\n")))
            offset+=len(line)
    require(len(hits)==(60 if case=="multiple" else 1),"Fixture changed")
    first = hits[0]
    path,num = first["path"],first["line"]
    lines = bodies[path].splitlines(True)
    text = lines[num-1]
    start = sum(map(len,lines[:num-1]))
    reference = dict(path=path,line=num,content=digest("bolt.span/1",text),**{"from":start,"to":start+len(text)})
    return needle,hits,text,reference


def client(codex,binary,parent,project,state,env):
    argv = ["mcp","--base",str(project),"--state",str(state),*GRANTS]
    server = "mcp_servers.bolt={command="+json.dumps(str(binary))+",args="+json.dumps(argv)+"}"
    cmd = [codex,"--no-daemon","app-server","--stdio","-c",server,
           "-c","analytics.enabled=false","-c","feedback.enabled=false","--disable","apps",
           "--disable","plugins","--disable","hooks","--disable","multi_agent","--enable","skip_host_skill_discovery"]
    return subprocess.Popen(cmd,cwd=parent,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL)


def connect(peer,folder):
    peer.rpc("initialize",clientInfo={"name":"bolt_citations","version":"1.0.0"},
             capabilities={"experimentalApi":True})
    peer.send({"jsonrpc":"2.0","method":"initialized"})
    status = peer.rpc("mcpServerStatus/list",serverName="bolt",detail="full")
    entry, = [x for x in status["data"] if x["name"]=="bolt"]
    require(sorted(entry["tools"])==["bolt_discover","bolt_finish","bolt_inspect","bolt_start"],
            "Expected only four read-only tools")
    data = peer.rpc("thread/start",cwd=str(folder),ephemeral=True,sandbox="read-only",approvalPolicy="never")
    return data["thread"]["id"]


def run_one(binary,codex,folder,project,arm,case,witness):
    via_client = case=="client"
    state,home = folder/"state",folder/"home"
    home.mkdir()
    env = dict(clean_env(home),CODEX_HOME=str(home))
    cmd = [binary,"--state",state,"--json","ask",GOAL,"--provider","session",*GRANTS]
    needle,hits,text,ref = witness
    request = dict(path="",query=needle,start=0,end=0)
    if arm=="inline":
        request["include_line"]=True
    calls = []
    start = clock()
    p = (client(codex,binary,folder,project,state,env) if via_client else start_peer(cmd,project,env))
    try:
        if via_client:
            peer = Peer(p)
            thread = connect(peer,folder)
            initialized = clock()
            plan = peer.tool(thread,"bolt_start",mode="ask",goal=GOAL)
        else:
            initialized = start
            plan = response(p)
        opened = clock()

        def call(op,**fields):
            sent = clock()
            if via_client:
                events = peer.tool(thread,"bolt_"+op,**fields)
            else:
                p.stdin.write(encode(dict(op=op,**fields)))
                p.stdin.flush()
                events = response(p)
            calls.append(clock()-sent)
            return events

        first = call("inspect",**request)
        found = first[0]["result"]
        line = found.get("citation")
        shortcut = line is not None
        if not shortcut:
            hit = found["hits"][0]
            another = call("inspect",path=hit["path"],start=hit["line"],end=hit["line"],query="")
            line = another[0]["result"]
            require(another[-1]["event"]=="decision_required","Missing prompt for the final answer")
        ready = clock()
        conclusion = call("finish",answer="Located the requested declaration.",refs=[line["span"]])
        delivered = clock()
        if via_client:
            p.stdin.close()
            require(p.wait(timeout=8)==0,"App-server failed to close")
        else:
            close(p)
        end = clock()
    finally:
        stop(p)

    require(plan[0]["event"]=="plan" and plan[-1]["event"]=="decision_required" and
            first[0]["event"]=="observation" and first[-1]["event"]=="decision_required",
            "Protocol incomplete")
    require(found["hits"]==hits[:24] and found["matches"]==len(hits) and
            found["truncated"] is (len(hits)>24) and shortcut is (arm=="inline" and len(hits)==1),
            "Invalid result or unsupported shortcut")
    require(line["text"].encode()==text and line["path"]==ref["path"] and
            line["start"]==line["end"]==ref["line"] and line["span"]=="s1" and
            not line["editable"] and not line["new_file"], "Wrong selected bytes")
    terminal = conclusion[-1]
    r = terminal["receipt"]
    require(terminal["event"]=="terminal" and terminal["exit"]==0 and
            terminal["status"]==r["status"]=="answered" and r["base"]==plan[0]["base"] and
            not r["host_changes"] and not r["unresolved_effects"] and
            r["references"]==[{**ref,"revision":r["base"]}] and
            r["usage"]["decisions"]==len(calls) and
            all(r["usage"][k]==0 for k in ("edits","checks","guest_attempts","codex_invocations","api_key_calls")),
            "Missing reference or unexpected effect")
    verify = subprocess.run([binary,"--state",state,"--json","review",r["task"]],cwd=project,env=env,
                            stdin=subprocess.DEVNULL,capture_output=True,timeout=10,check=True)
    require(json.loads(verify.stdout.splitlines()[-1])["receipt"]==r,"Durable review mismatch")
    return dict(calls_ns=calls,open_ns=opened-start,initialize_ns=initialized-start,wall_ns=ready-opened,
                finish_ns=delivered-ready,exit_ns=end-delivered,process_ns=end-start,
                decisions=len(calls),matches=len(hits),inline=shortcut,match=True,ref=r["references"][0],
                task=r["task"],base=r["base"],checker=r["checker"],pss_kib=r["memory"]["controller_pss_peak_sample_kib"])
