#!/usr/bin/env python3
"""Run a scripted ChatGPT protocol peer and the isolated stale-link checker together."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading

from check_lanes import CONTRACT, CORRECT, FIXTURE, GOAL, expectations
from check_login import (AUTH, LOGIN, MARK, MODEL, RESPONSES, REVOKE, SECRET,
                         Service, interact)
from compare import ROOT, require, sha, terminal, tree
from measure_cli import change

ORIGINAL = "return [edge for edge in links if edge[0] not in gone]"
EMPTY = "return []"
QUERIES = ["def remove_lanes","gone = set","edge[0]","edge[1]"]
SEARCH = "Locate the remove_lanes definition, the removal set and the endpoint checks."
LOCATE = "Which endpoint does remove_lanes filter in graph.py?"


class ReadingService(Service):
    """Hold the answers and citations fixed. Vary how the client obtains them."""

    def response(self,request):
        # Re-encode the parsed request independently. Compare lengths with the
        # controller's exact serialized request. Retain neither prompts nor headers.
        self.sizes.append(len(json.dumps(request,ensure_ascii=False,separators=(",",":")).encode()))
        return super().response(request)

    def decision(self,context):
        require(context["mode"]=="ask" and context["base"]=="r0"
                and len(context["files"])==1 and context["files"][0]["path"]=="graph.py",
                "Unexpected read scope")
        items = [e["result"] for e in context["recent"]]
        if self.mode in ("focus","read"):
            require(context["goal"]==LOCATE,"Changed question")
            if not items and self.mode=="read":
                return dict(op="inspect",path="graph.py",start=1,end=0,query="")
            require(len(items)==1 and items[0]["text"]==(FIXTURE/"graph.py").read_text(),
                    "Missing exact file evidence")
            return dict(op="finish",refs=[items[0]["span"]],answer="It filters only the first endpoint.")
        require(context["goal"]==SEARCH,"Changed search goal")
        if self.mode=="group":
            if not items:
                return dict(op="inspect",queries=QUERIES,include_line=True)
            items=items[0]["results"]
        elif self.mode=="single" and len(items)<len(QUERIES):
            return dict(op="inspect",query=QUERIES[len(items)],path="",start=0,end=0)
        require([item["matches"] for item in items]==[1,1,1,0],"Unexpected search results")
        return dict(op="finish",refs=[i["citation"]["span"] for i in items if i["matches"]],
                    answer="The definition, removal set and first endpoint check are present. No edge[1] match.")


class LaneService(Service):
    """Two fixed hypotheses. Only the protected guest can supply their grades."""

    def decision(self, context):
        require(context["mode"]=="fix" and context["goal"]==GOAL
                and context["checks"]["baseline"]["example"]["actual"]==[["A","B"],["A","C"]]
                and len(context["files"])==1 and context["files"][0]["path"]=="graph.py",
                "Unexpected baseline or access")
        observation=context["recent"][-1]
        result=observation["result"]
        if context["base"]=="r0":
            require(observation["op"]=="inspect" and result["editable"] and ORIGINAL in result["text"]
                    and context["remaining_decisions"]==2 and result["span"]=="s1",
                    "Missing initial focus")
            return change("r0",result["span"],ORIGINAL,EMPTY)
        require(context["base"]=="r1" and observation["op"]=="change"
                and context["remaining_decisions"]==1
                and result["check"]==context["checks"]["candidate"]
                and result["check"]["example"]["actual"]==[]
                and result["check"]["passed"]==2 and len(result["check"]["failures"])==4,
                "No reliable evidence of the faulty patch")
        refreshed,=result["fresh"]
        require(refreshed["span"]=="s2" and refreshed["base"]=="r1"
                and refreshed["path"]=="graph.py" and EMPTY in refreshed["text"]
                and ORIGINAL not in refreshed["text"],"Correction used obsolete source")
        return change("r1",refreshed["span"],EMPTY,CORRECT)


def write(path, rows):
    with path.open("x",encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row,sort_keys=True,separators=(",",":"))+"\n")


def run(root,service,binary,unit,destination):
    home,work,state=root/"home",root/"checkout",root/"state"
    for folder in (home,work,root/"empty"):
        folder.mkdir(mode=0o700)
    (root/"temporary-fixture").touch()
    expectations()
    shutil.copyfile(FIXTURE/"graph.py",work/"graph.py")
    shutil.copyfile(CONTRACT,root/"cases.json")
    initial=tree(work)
    env=dict(HOME=str(home),PATH=str(root/"empty"),LC_ALL="C",LANG="C")

    def exercise(stage,args):
        service.mode=stage
        cmd=["bh","--state",str(state),*args]
        local=dict(env,BOLT_UNIT_PORT=str(service.server_port),BOLT_UNIT_ARGS=json.dumps(cmd))
        rc,events,screen=interact([unit,"--ignored","--exact",MARK,"--nocapture"],local,
                                  work,service,stage,False,True,False,deadline_seconds=235)
        if events:
            write(destination/(stage+".jsonl"),events)
        require(rc==0 and screen==int(stage=="login") and not service.failed,
                f"Failed during {stage}, exit {rc}, peer errors {service.failed}")
        return events

    exercise("login",LOGIN)
    if isinstance(service,ReadingService):
        trials={}
        for mode,goal,count in (("single",SEARCH,5),("group",SEARCH,2),("focus",LOCATE,1),("read",LOCATE,2)):
            service.sizes=[]
            args=["ask",goal,"--read","graph.py","--json","--model",MODEL,"--max-decisions","5"]
            if mode=="focus":
                args.extend(["--focus","graph.py"])
            events=exercise(mode,args)
            r=events[-1]["receipt"]
            sizes=[e["data"]["bytes"] for e in events if e.get("operation")=="decision"]
            require(len(sizes)==count==r["usage"]["chatgpt_requests"]==r["usage"]["decisions"]
                    and r["status"]=="answered" and r["provider"]=="chatgpt" and not r["host_changes"]
                    and sizes==service.sizes and not r["unresolved_effects"],"Incomplete direct read")
            p=subprocess.run([binary,"--json","--state",state,"review",r["task"]],cwd=work,env=env,
                             stdin=subprocess.DEVNULL,capture_output=True,timeout=20)
            require(p.returncode==0 and not p.stderr and terminal(p.stdout)[-1]["receipt"]==r,
                    "Read-only replay failed")
            trials[mode]=dict(task=r["task"],bodies=sizes)
            print(f"{mode} · {count} requests · {sum(sizes)} body bytes",flush=True)
        for a,b in (("group","single"),("focus","read")):
            left,right=[json.loads((destination/(k+".jsonl")).read_bytes().splitlines()[-1])["receipt"]
                        for k in (a,b)]
            require(all(left[k]==right[k] for k in ("base","scope","checker","answer","references","limits")),
                    "Different answers, citations or authority")
        exercise("logout",["logout","--json"])
        require(service.calls==AUTH+[RESPONSES]*10+[REVOKE] and tree(work)==initial,"Retry or mutation")
        report=dict(schema="bolt.direct-read/1",binary=sha(binary),unit=sha(unit),script=sha(Path(__file__)),
                    peer=sha(ROOT/"tests/fixtures/chatgpt_server.py"),source=sha(work/"graph.py"),
                    trials=trials,model="synthetic",external_network=False,live_login=False,
                    checkout_changed=False,release_replay=True)
        (destination/"report.json").write_text(json.dumps(report,indent=2,sort_keys=True)+"\n")
        return
    result=exercise("fix",["fix",GOAL,"--file","graph.py","--focus","graph.py",
                           "--contract",str(root/"cases.json"),"--json","--model",MODEL,
                           "--max-decisions","2","--max-edits","2","--timeout","210"])
    receipt=result[-1]["receipt"]
    task=receipt["task"]
    require(receipt["status"]=="verified" and receipt["provider"]=="chatgpt"
            and receipt["usage"]["guest_attempts"]==receipt["usage"]["checks"]==3
            and receipt["usage"]["chatgpt_requests"]==receipt["usage"]["edits"]==2
            and not receipt["host_changes"] and not receipt["unresolved_effects"],
            "Incomplete guest run")
    exercise("logout",["logout","--json"])
    require(service.calls==AUTH+[RESPONSES,RESPONSES,REVOKE],"Unexpected request or retry")

    def replay(name,*extra):
        p=subprocess.run([binary,"--json","--state",state,name,task,*extra],cwd=work,env=env,
                         stdin=subprocess.DEVNULL,capture_output=True,timeout=20)
        require(p.returncode==0 and not p.stderr,"Release replay failed")
        events=terminal(p.stdout)
        write(destination/(name+".jsonl"),events)
        return events[-1]

    for step in ("review","explain"):
        require(replay(step)["receipt"]==receipt,"Replay differs from verified candidate")
    require(replay("export","--out",root/"delivery")["result"]["verified"],"Unverified export")
    require((root/"delivery/change.patch").read_bytes()==(FIXTURE/"correct.patch").read_bytes()
            and tree(work)==initial and (root/"cases.json").read_bytes()==CONTRACT.read_bytes(),
            "Unexpected export or project mutation")
    for f in [*destination.iterdir(),*home.rglob("*"),*state.rglob("*")]:
        if f.is_file():
            data=f.read_bytes()
            require(SECRET.encode() not in data and b"fixture-authorization-code-" not in data
                    and b"auth.openai.com/api/accounts/authorize" not in data,"Sensitive output")
    report=dict(schema="bolt.direct-repair/1",binary=sha(binary),unit=sha(unit),script=sha(Path(__file__)),
                peer=sha(ROOT/"tests/fixtures/chatgpt_server.py"),source=sha(work/"graph.py"),
                patch=sha(root/"delivery/change.patch"),contract=sha(CONTRACT),task=task,
                calls=service.calls,model="synthetic",external_network=False,live_login=False,
                checkout_changed=False,matching_export=True,guest_attempts=3)
    (destination/"report.json").write_text(json.dumps(report,indent=2,sort_keys=True)+"\n")
    print(f"Three isolated checks · two scripted Responses · {receipt['after']['passed']} cases passed")
    print("Release review and patch matched. Checkout unchanged.")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary",type=Path)
    parser.add_argument("--unit",required=True,type=Path,help="Matching trusted Rust unit-test executable")
    parser.add_argument("--out",required=True,type=Path,help="Fresh evidence directory")
    parser.add_argument("--reads",action="store_true",help="Compare fixed read-only decisions without a VM")
    args=parser.parse_args()
    os.umask(0o077)
    args.out.mkdir(mode=0o700)
    with (ReadingService() if args.reads else LaneService()) as service, \
            tempfile.TemporaryDirectory(prefix="bolt-login-test-") as tmp:
        root=Path(tmp)
        thread=threading.Thread(target=service.serve_forever,daemon=True)
        thread.start()
        try:
            run(root,service,args.binary.resolve(strict=True),args.unit.resolve(strict=True),args.out)
        except BaseException:
            if (root/"state").exists():
                held=Path(tempfile.mkdtemp(prefix="bolt-private-recovery-"))/"state"
                (root/"state").rename(held)
                print(f"Temporary state retained at {held}",flush=True)
            raise
        finally:
            service.shutdown()
            thread.join()


if __name__=="__main__":
    main()
