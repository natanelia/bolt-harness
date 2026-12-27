#!/usr/bin/env python3
"""Start an empty terminal, select a contract, repair and review via a private fixture socket."""
import argparse
import json
import os
from pathlib import Path
import secrets
import select
import subprocess
import sys
import tempfile
import time

from check_chat import terminal, receive, PLAIN
from compare import require, sha

PEER = Path(__file__).resolve().parents[1] / "integrations/local/peer.py"


def run(exe, root, session=False, follow=False):
    work = root/"project"
    (work/"src").mkdir(parents=True)
    state = root/"state"
    source = work/"src/label.ts"
    source.write_text("const color = 'Grey';\n" + "// context\n" * 1300 + "// end retained\n")
    for name in ["focused.py","other.py","one more.py"]:
        (work/name).write_text("raise RuntimeError('not an authorized invocation')\n")
    (root/"acceptance rules.json").write_text(json.dumps(dict(kind="text",cases=[
        dict(name="new label",path="src/label.ts",literal="Gray",before=0,after=1),
        dict(name="old label",path="src/label.ts",literal="Grey",before=1,after=0),
        dict(name="same binding",path="src/label.ts",literal="const color",before=1,after=1),
    ])))
    before={f:sha(f) for f in work.rglob("*") if f.is_file()}
    key = secrets.token_hex(32)
    env = dict(PATH=os.defpath, HOME=str(root), BOLT_LOCAL_SECRET=key)
    profile = root/"peer/profile.json"
    peer = subprocess.Popen([sys.executable,"-I",PEER,root/"peer","--memory-mib","128","--fixture"],
                            cwd=root,env=env,stdout=subprocess.PIPE,text=True)
    try:
        require(select.select([peer.stdout],[],[],5)[0] and peer.stdout.readline().strip()==str(profile),
                "The fixture socket did not start")
        args=["chat","--print","--state",state,"--provider","local","--local-profile",profile,"--pool-mib","288"]
        if session:
            args += ["--session","new"]
        with terminal(exe,root,args,BOLT_LOCAL_SECRET=key) as (_,fd,_):
            def choose(line,*expected):
                os.write(fd,line.encode()+b"\r")
                response=receive(fd,PLAIN,10)
                require(key.encode() not in response, "Synthetic credential leaked")
                for match in expected:
                    require(match.encode() in response,(line,match,response[-1500:]))
                return response
            welcome=receive(fd,PLAIN)
            if session:
                index, = state.glob("session-*.bin")
                session_id = index.stem.removeprefix("session-")
                require(session_id.encode() in welcome, "Missing session ID")
                choose("/session","0 turns",session_id)
            choose("/regression other.py","Select the failing test")
            choose("/test focused.py","Test","focused.py")
            choose("/file focused.py","read-only")
            choose("/delete focused.py","read-only")
            choose("/regression other.py","Required","other.py")
            choose("/regression one more.py","Required","one more.py")
            choose("/contract ../acceptance rules.json","already selected")
            choose("/checks","focused.py","other.py","one more.py")
            require(b"focused.py" not in choose("/clear","Checks, add-ons and branch"), "Clear retained a test grant")
            choose("/delete src/label.ts","delete","src/label.ts")
            choose("/file src/label.ts","different grant")
            choose("/show","delete","src/label.ts")
            choose("/focus src/label.ts:1,src/label.ts:2-3","Focus","src/label.ts:1,src/label.ts:2-3")
            choose("/focus src/label.ts:3-2","inclusive range")
            choose("/show","src/label.ts:1,src/label.ts:2-3")
            choose("/clear","Checks, add-ons and branch")
            require(b"src/label.ts" not in choose("/show","No files selected"), "Clear retained removal")
            # With no grants a request offers a bounded preview. Cancelling
            # must leave the goal editable and avoid any dispatch.
            os.write(fd,b"/fix Correct the spelling\r")
            require(b"Local preview" in receive(fd,b"Type y and press Enter."), "Missing preview")
            choose("n","cancelled","/edit")
            choose("/scope src","edit tree")
            choose("/view src/label.ts","Grey")
            choose("/require","Later tasks must match","file")
            choose("/find absent_symbol","0 matches")
            choose("/require","Later tasks must match","tree")
            choose("/contract ../acceptance rules.json","Contract","No check has run")
            choose("/test focused.py","already selected")
            choose("/checks","acceptance rules.json")
            require((session and not list(state.glob("*.bolt"))) or not state.exists(),
                    "Selection began a task")
            choose("/edit")
            start=time.monotonic_ns()
            choose("", "Verified for this contract","Shared","Matched","checkout untouched")
            elapsed=(time.monotonic_ns()-start)//1000
            choose("/review","impact","src/label.ts","Gray")
            choose("/preview","Preimages match","exclusive access unavailable","checkout untouched")
            choose("/fork","Selected")
            choose('/find-all ["Grey","Gray","// context","absent_symbol"]',
                   "Grey · 0 matches","Gray · 1 matches","// context · 1300 matches",
                   "Showing first 8", "absent_symbol · 0 matches")
            require(b"Grey" not in choose("/view src/label.ts","Gray","next page of this revision"),
                    "Private view mixed in working bytes")
            choose("/more","end retained")
            choose("/require","First use")
            choose("/view src/label.ts","Gray","next page of this revision")
            choose("/base","working view")
            choose("/more","No next page")
            choose('/find-all ["Grey","Gray","// context","absent_symbol"]',
                   "Grey · 1 matches","Gray · 0 matches","// context · 1300 matches",
                   "absent_symbol · 0 matches")
            choose("/view src/label.ts","Grey","next page of this revision")
            choose("/checks clear","None selected")
            choose("/forget","history cleared")
            os.write(fd,b"/exit\r")
        task, = state.glob("*.bolt")
        if session:
            # Restart without the local provider, model credentials, file or
            # test grants. Historical navigation cannot perform an inference.
            previous = {p:sha(p) for p in (task,index)}
            with terminal(exe,root,["chat","-p","--state",state,"--session",session_id]) as (_,fd,_):
                ready=receive(fd,PLAIN)
                require(all(value in ready for value in [b"Reopened turn 1",b"No files selected",
                        b"No grants",task.stem.encode(),session_id.encode()]),"Incorrect restart")
                choose("/session","1 turn",task.stem)
                choose("/review","impact","src/label.ts","Gray")
                choose("/fix A fresh repair","Sign in to ChatGPT","/login","/edit")
                choose("/forget","history cleared")
                os.write(fd,b"/exit\r")
            require(previous=={p:sha(p) for p in (task,index)} and len(list(state.glob("*.bolt")))==1,
                    "Session restart wrote a new task or changed the last one")
            require(key.encode() not in index.read_bytes() and b"Correct the spelling" not in index.read_bytes(),
                    "Unexpected private context in checkpoint")
        result = subprocess.run([exe,"--state",state,"--json","explain",task.stem],env=env,cwd=work,
                                check=True,capture_output=True,timeout=8)
        require(key.encode() not in result.stdout+result.stderr, "Secret in replay")
        rows=list(map(json.loads,result.stdout.splitlines()))
        outcome=rows[-1]
        r = outcome["receipt"]
        require(outcome["status"]=="verified" and r["usage"]["local_requests"]==2
                and r["usage"]["checks"]==2 and r["usage"]["edits"]==1 and r["local"]["fixture"]
                and r["memory"]["pool"]["reserved_mib"]==160 and not r["host_changes"],
                "A private operation or check was skipped")
        require([(s["directory"],s["path"]) for s in r["matched_scans"]]==[(False,"src/label.ts"),(True,"src")],
                "Missing evidence of the required file and tree scans")
        require(before=={f:sha(f) for f in work.rglob("*") if f.is_file()}, "Working files changed")
        if session:
            require(r.get("session")=={"id":session_id,"turn":1},"Session locator missing from receipt")
        continuation = None
        if follow:
            # Open an independent session. Hand off a location across process
            # restart without carrying the original task or write permissions.
            other = root / "follow-state"
            fresh = ["chat","--print","--state",other,"--provider","local","--local-profile",profile]
            with terminal(exe,root,[*fresh,"--session","new"],BOLT_LOCAL_SECRET=key) as (_,fd,_):
                receive(fd,PLAIN)
                choose("/read src/label.ts","src/label.ts")
                choose("/ask Locate the label","Answered","defined in the cited file")
                index, = other.glob("session-*.bin")
                answer, = other.glob("*.bolt")
                os.write(fd,b"/exit\r")
            resume_args=[*fresh,"--session",index.stem.removeprefix("session-"),"--max-decisions","1"]
            with terminal(exe,root,resume_args,BOLT_LOCAL_SECRET=key) as (_,fd,_):
                ready=receive(fd,PLAIN)
                require(answer.stem.encode() in ready and b"No files selected" in ready,"Missing checkpoint")
                choose("/follow",answer.stem,"fresh excerpts only")
                choose("/focus src/label.ts","/follow clear")
                choose("/fork","/follow clear")
                choose("/follow clear","No files selected")
                choose("/scope src","edit tree")
                choose("/contract ../acceptance rules.json","No check has run")
                choose("/follow","next turn")
                choose("/fix Use Gray","fresh excerpts only","Verified for this contract")
                require(b"fresh excerpts" not in choose("/show","edit tree"),"Follow was sticky")
                choose("/session","2 turns")
                os.write(fd,b"/exit\r")
            fixed, = (p for p in other.glob("*.bolt") if p != answer)
            result = subprocess.run([exe,"--state",other,"--json","explain",fixed.stem],env=env,cwd=work,
                                    check=True,capture_output=True,timeout=8)
            new = json.loads(result.stdout.splitlines()[-1])
            repair = new["receipt"]
            require(repair["follow"]["task"]==answer.stem and new["status"]=="verified"
                    and repair["usage"]["local_requests"]==1 and repair["usage"]["checks"]==2
                    and repair["session"]["turn"]==2 and not repair["host_changes"]
                    and repair["candidate"]==r["candidate"] and b"Locate the label" not in result.stdout,
                    "Unconfirmed one-decision follow-up")
            require(before=={f:sha(f) for f in work.rglob("*") if f.is_file()}, "Follow wrote working files")
            continuation = dict(restarted=True,selection="cited lines",repair_fixture_requests=1,
                                checks=2,same_private_revision=True,changed_working_files=False)
        return dict(schema="bolt.terminal-repair/1",follow=continuation,session_restart=session,binary=sha(exe),script=sha(Path(__file__)),
                    inference=False,credential_source="temporary random fixture",runtime="local text checks",
                    selected_in_terminal=True,failed_goal_restored=True,protected_inputs=True,
                    changed_working_files=False,review="preview only",status=outcome["status"],
                    terminal_elapsed_us=elapsed,first_eligible_us=r["first_eligible_us"],elapsed_us=r["elapsed_us"],
                    checks=r["usage"]["checks"],local_fixture_requests=r["usage"]["local_requests"],
                    peak_sample_kib=r["memory"]["controller_pss_peak_sample_kib"],pool=r["memory"]["pool"])
    finally:
        peer.terminate()
        peer.wait(timeout=5)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary",type=Path)
    parser.add_argument("--session",action="store_true")
    parser.add_argument("--follow",action="store_true",help="also follow an answered investigation across restart")
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="bolt-tty-") as tmp:
        report=run(args.binary.resolve(strict=True),Path(tmp),args.session,args.follow)
    if args.out:
        with args.out.open("x") as f:
            json.dump(report,f,indent=2)
            f.write("\n")
    print(json.dumps(report))
