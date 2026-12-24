#!/usr/bin/env python3
"""Inject Linux storage failures before any session decision and inspect recovery."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

from bench_history import BODY, invoke
from compare import require, sha
from search_fixtures import clean_env

OPS = ("write","lseek","fsync","read","fdatasync")
ASK = ["ask","Find entry","--provider","session","--read","entry.py","--session"]


def trial(binary, fault=None):
    with tempfile.TemporaryDirectory(prefix="bolt-session-barrier-") as temp:
        root = Path(temp)
        (root/"project").mkdir()
        (root/"project/entry.py").write_bytes(b"def entry(): return 1\n")
        (root/"tasks").mkdir(mode=0o700)
        info, _ = invoke(binary,root,["session","new"])
        key = info["result"]["session"]
        first, _ = invoke(binary,root,[*ASK,key],BODY)
        checkpoint = "session-"+key+".bin"
        trace = root/"trace"
        prefix = ["strace","-s","0","-yy","-qq","-o",trace,"-e","trace="+",".join(OPS)]
        if fault is not None:
            operation,n,error = fault
            prefix += ["-e",f"inject={operation}:error={error}:when={n}"]
        cmd = [binary,"--json","--state",root/"tasks"]
        p = subprocess.run([*prefix,*cmd,*ASK,key],cwd=root/"project",env=clean_env(root),
                           capture_output=True,timeout=20,input=BODY)
        lines = trace.read_text().splitlines()
        for line in lines:
            require("strace:" not in line, "Tracing failed")
        rows = list(map(json.loads,p.stdout.splitlines()))
        require(rows and sum(v["event"]=="terminal" for v in rows)==1 and rows[-1]["event"]=="terminal",
                ("Invalid command output",p.stderr[:150]))
        decision = sum(v["event"]=="decision_required" for v in rows)
        selected = []
        for operation in OPS:
            calls = [s for s in lines if s.startswith(operation+"(")]
            for n,call in enumerate(calls,1):
                if checkpoint in call:
                    selected.append((operation,n, "ENOSPC" if operation=="write" else "EIO"))
        check = subprocess.run([*cmd,"session",key],cwd=root/"project",env=clean_env(root),
                               stdin=subprocess.DEVNULL,timeout=10,capture_output=True)
        recovered, = list(map(json.loads,check.stdout.splitlines()))
        result = dict(fault=fault,live=rows[-1]["status"],decisions=decision,recovery=recovered["status"])
        if fault is None:
            require(p.returncode==check.returncode==0 and decision==2 and recovered["result"]["turns"]==2
                    and recovered["result"]["latest"]==rows[-1]["task"], "Invalid positive control")
            require({f[0] for f in selected} >= {"read","write","fsync","lseek"} and
                    sum(f[0]=="write" for f in selected)==2, "Check the storage protocol")
            result["operations"] = selected
        else:
            injected = [line for line in lines if "INJECTED" in line]
            require(len(injected)==1 and checkpoint in injected[0] and error in injected[0]
                    and injected[0].startswith(fault[0]+"("),
                    ("Wrong fault location",fault,injected))
            require(p.returncode!=0 and decision==0 and rows[-1]["status"] not in ("verified","answered")
                    and "receipt" not in rows[-1], ("Failed checkpoint released work",result))
            if check.returncode==0:
                require(recovered["result"]["turns"]==1 and recovered["result"]["latest"]==first["task"],
                        "Unexpected session advancement")
            else:
                require(check.returncode==6 and recovered["status"]=="unresolved"
                        and "result" not in recovered,"Ambiguous session resumed")
            require((root/"project/entry.py").read_bytes()==b"def entry(): return 1\n","Checkout changed")
        return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("binary",type=Path)
    p.add_argument("--out",type=Path,required=True)
    args = p.parse_args()
    exe = args.binary.resolve(strict=True)
    control = trial(exe)
    rows = [trial(exe, f) for f in control["operations"]]
    report = dict(schema="bolt.session-barriers/1",binary=sha(exe),script=sha(Path(__file__)),
                  control=control,faults=rows)
    with args.out.open("x") as out:
        json.dump(report,out,indent=2,sort_keys=True)
        out.write("\n")
    print(f"Checked {len(rows)} failed session operations. No decision dispatched.")


if __name__ == "__main__":
    main()
