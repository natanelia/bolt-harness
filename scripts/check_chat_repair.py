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


def run(exe, root):
    work = root/"project"
    (work/"src").mkdir(parents=True)
    state = root/"state"
    source = work/"src/label.ts"
    source.write_text("const color = 'Grey';\n")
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
        with terminal(exe,root,args,BOLT_LOCAL_SECRET=key) as (_,fd,_):
            def choose(line,*expected):
                os.write(fd,line.encode()+b"\r")
                response=receive(fd,PLAIN,10)
                require(key.encode() not in response, "Synthetic credential leaked")
                for match in expected:
                    require(match.encode() in response,(line,match,response[-1500:]))
                return response
            receive(fd,PLAIN)
            choose("/regression other.py","Select the failing test")
            choose("/test focused.py","Test","focused.py")
            choose("/file focused.py","read-only")
            choose("/regression other.py","Required","other.py")
            choose("/regression one more.py","Required","one more.py")
            choose("/contract ../acceptance rules.json","already selected")
            choose("/checks","focused.py","other.py","one more.py")
            require(b"focused.py" not in choose("/clear","Checks and branch"), "Clear retained a test grant")
            choose("/fix Correct the spelling","Select project files","/edit")
            choose("/scope src","edit tree")
            choose("/contract ../acceptance rules.json","Contract","No check has run")
            choose("/test focused.py","already selected")
            choose("/checks","acceptance rules.json")
            require(not state.exists(), "Selection began a task")
            choose("/edit")
            start=time.monotonic_ns()
            choose("", "Verified for this contract","Shared","checkout untouched")
            elapsed=(time.monotonic_ns()-start)//1000
            choose("/review","impact","src/label.ts","Gray")
            choose("/preview","Preimages match","exclusive access unavailable","checkout untouched")
            choose("/checks clear","None selected")
            choose("/forget","history cleared")
            os.write(fd,b"/exit\r")
        task, = state.glob("*.bolt")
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
        require(before=={f:sha(f) for f in work.rglob("*") if f.is_file()}, "Working files changed")
        return dict(schema="bolt.terminal-repair/1",binary=sha(exe),script=sha(Path(__file__)),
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
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="bolt-tty-") as tmp:
        report=run(args.binary.resolve(strict=True),Path(tmp))
    if args.out:
        with args.out.open("x") as f:
            json.dump(report,f,indent=2)
            f.write("\n")
    print(json.dumps(report))
