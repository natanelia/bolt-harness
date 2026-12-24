#!/usr/bin/env python3
"""Synthetic Codex protocol peer for local integration tests. No network or auth."""
import json
import os
from pathlib import Path
import sys

program = Path(__file__)
mode = program.name
audit = program.with_suffix(".audit")
args = sys.argv[1:]
assert not any(k in os.environ for k in ("OPENAI_API_KEY", "CODEX_API_KEY", "BOLT_TEST_SENTINEL", "HTTPS_PROXY"))
assert Path.cwd().name.startswith("bolt-codex-")
if args == ["--version"]:
    print("codex-cli 0.0.0-fixture")
    sys.exit()
if args == ["login", "status"]:
    eligible = mode != "wrong-login" and not (mode == "revoked" and audit.exists())
    print("Logged in using ChatGPT" if eligible else "Logged in using an API key", file=sys.stderr)
    sys.exit()

for needed in ["--no-daemon","never","exec","--ignore-user-config","--ephemeral","--skip-git-repo-check",
               "read-only","--json",'forced_login_method="chatgpt"','web_search="disabled"',
               'shell_environment_policy.inherit="none"', "skip_host_skill_discovery"]:
    assert needed in args, needed
assert args[args.index("--model")+1] == "test-coding"
for feature in ["shell_tool","hooks","plugins","apps","multi_agent","image_generation","unified_exec"]:
    assert args[args.index(feature)-1] == "--disable"
schema = json.loads(Path(args[args.index("--output-schema")+1]).read_text())
operations = {item["properties"]["op"]["enum"][0] for item in schema["properties"]["action"]["anyOf"]}
assert args[-1] == "-"
data = sys.stdin.read()
assert "never-share-this" not in data
ctx = json.loads(data.strip().splitlines()[-1])
assert set(p["path"] for p in ctx["files"]) == ({"src/view.ts","src/util.py"} if mode=="preserve" else {"src/view.ts"})
assert ("change" in operations) == (ctx["mode"] != "ask")
with audit.open("a") as f:
    f.write(f"{ctx['base']}\n")

def report(event, **data):
    print(json.dumps({"type": event, **data}))

report("thread.started", thread_id="fixture-thread")
report("turn.started")
if mode in ("hold-4","left-4"):
    import fcntl
    import time
    sys.stdout.flush()
    if os.fork()==0:
        with program.with_suffix(".lease").open("xb") as lease:
            fcntl.flock(lease, fcntl.LOCK_EX)
            program.with_suffix(".ready").touch()
            time.sleep(14)
        os._exit(0)
    if mode=="hold-4":
        time.sleep(14)
    sys.exit(1)
if mode=="bad-id":
    report("item.updated",item={"type":"agent_message","id":"m1","text":"withheld-message"})
if mode=="unfinished":
    report("item.started",item={"type":"reasoning","id":"r1"})
if mode=="mismatch":
    report("item.started",item={"type":"reasoning","id":"m1"})
if mode=="dupe-field":
    print('{"type":"bad","type":"error","message":"withheld-message"}')
if mode=="deep":
    print('{"type":"error","message":"'+"X"*128+'","unknown":'+"["*35+"0"+"]"*35+'}')
if mode=="failed-tail":
    report("turn.failed",error={"message":"access token invalid withheld-message"})
    report("turn.started")
    sys.exit(1)
if mode=="failed-signal":
    import signal
    report("turn.failed",error={"message":"error"})
    sys.stdout.flush()
    os.kill(os.getpid(),signal.SIGKILL)
if mode=="failed-zero":
    report("turn.failed",error={"message":"error"})
    sys.exit(0)
if mode == "auth":
    report("error",message="unauthorized HTTP 401 withheld-message")
    report("turn.failed",error={"message":"access token invalid"})
    sys.exit(1)
if mode == "unexpected":
    report("item.completed",item={"id":"a","type":"tool_call"})
if mode == "oversize":
    print("x" * 280000)
if mode == "flood":
    sys.stderr.write("x" * 1600000)
if mode.startswith(("stream-", "duplex-")) and not ctx["recent"]:
    import threading
    megabytes = int(mode.rsplit("-",1)[1])
    assert 1 <= megabytes <= 512
    block = b"." * 1048576
    def produce(stream, marker):
        with program.with_suffix(".progress" if marker else ".second").open("xb",buffering=0) as pulse:
            for n in range(megabytes):
                chunk = block
                if n == megabytes // 2 and marker:
                    start = b"AssertionError: private-fixture-sentinel "
                    chunk = start + block[len(start):]
                if n == megabytes - 1 and marker:
                    end = b"client_secret=synthetic-only"
                    chunk = block[:-len(end)] + end
                stream.write(chunk)
                pulse.write(b"+")
            stream.flush()
    if mode.startswith("duplex-"):
        # The protocol preamble is text. Flush it before the raw writer
        # takes over so byte offsets match the order of the events.
        sys.stdout.flush()
        worker = threading.Thread(target=produce,args=(sys.stdout.buffer,False))
        worker.start()
    produce(sys.stderr.buffer,True)
    if mode.startswith("duplex-"):
        worker.join()

recent = ctx["recent"]
if mode in ("guided", "corrected"):
    if mode=="guided" and len(recent)==1:
        assert ctx["guidance"].startswith("Use discover tools")
    else:
        assert "guidance" not in ctx
if mode=="preserve" and not recent:
    action={"op":"inspect","path":"src/util.py","start":1,"end":0,"query":""}
elif mode=="preserve" and ctx["base"]=="r0" and len(recent)==1:
    action={"op":"inspect","path":"src/view.ts","start":1,"end":0,"query":""}
elif mode=="preserve" and ctx["base"]=="r1":
    assert [event["op"] for event in recent]==["inspect","change"]
    helper=recent[0]["result"]
    assert helper["base"]==recent[0]["base"]=="r1" and helper["span"]!="s1"
    assert helper["path"]=="src/util.py" and "stable_source" in helper["text"]
    assert "Grey" not in json.dumps(recent)
    span=recent[-1]["result"]["fresh"][0]
    action={"op":"change","base":"r1","edits":[{"span":span["span"],"old":"Blue","new":"Gray"}]}
elif mode == "invalid" or (mode in ("corrected","guided") and not recent):
    action = {"op":"bad_operation"}
elif not recent or recent[-1]["op"] != "inspect":
    action = {"op":"inspect","path":"src/view.ts","start":1,"end":0,"query":""}
elif ctx["mode"] == "ask":
    action = {"op":"finish","refs":[recent[-1]["result"]["span"]],"answer":"Look at label."}
else:
    span = recent[-1]["result"]
    before = "Grey" if ctx["base"] == "r0" else "Blue"
    assert before in span["text"]
    if ctx["base"] != "r0":
        assert ctx["checks"]["candidate"]["failures"]
    after = "Blue" if mode in {"retry","preserve"} and ctx["base"]=="r0" else "Gray"
    action = {"op":"change","base":ctx["base"],"edits":[{"span":span["span"],"old":before,"new":after}]}

if mode=="framed":
    report("item.started",item={"id":"r1","type":"reasoning","text":"withheld-message"})
    report("item.updated",item={"id":"r1","type":"reasoning","text":"withheld-message"})
    report("item.completed",item={"id":"r1","type":"reasoning","text":"withheld-message"})
    report("item.started",item={"id":"m1","type":"agent_message","text":""})
    report("item.updated",item={"id":"m1","type":"agent_message","text":"withheld-message"})
item = {"id":"m1", "type":"agent_message", "text":json.dumps({"action":action})}
report("item.completed",item=item)
if mode == "lost":
    sys.exit()
if mode == "duplicate":
    report("item.completed",item=item)
report("turn.completed",usage={"input_tokens":120,"cached_input_tokens":60,"output_tokens":24})
if mode == "tail":
    print("{}")
if mode=="contradict-exit":
    sys.exit(7)
