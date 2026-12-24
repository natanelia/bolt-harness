#!/usr/bin/env python3
"""Cancel a temporary CLI whose child holds both pipes. Never launches an installed agent."""
import argparse
import fcntl
import hashlib
import json
from pathlib import Path
import signal
import subprocess
import time

from check_streams import scope,run


def probe(exe,mode):
    with scope(mode,4) as (root,options,progress):
        cmd = [exe,"--json","--state",root/"state","--timeout","8","ask","Find label",*options]
        with subprocess.Popen(cmd,cwd=root/"project",stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE,env=dict(HOME=str(root),PATH="",TERM="dumb",LANG="C.UTF-8")) as child:
            try:
                end=time.monotonic()+6
                signal_file=progress.with_suffix(".ready")
                while not signal_file.exists() and time.monotonic()<end and child.poll() is None:
                    time.sleep(.002)
                assert signal_file.exists(),"Fixture did not launch"
                start=time.monotonic_ns()
                if mode=="hold":
                    child.send_signal(signal.SIGINT)
                out,err=child.communicate(timeout=10)
                delay=(time.monotonic_ns()-start)//1000
                assert child.returncode==6 and not err,(child.returncode,err)
                events=list(map(json.loads,out.splitlines()))
                assert sum(e["event"]=="terminal" for e in events)==1
                r=events[-1]["receipt"]
                assert r["status"]=="unresolved" and len(r["unresolved_effects"])==1
                assert r["usage"]["codex_invocations"]==1 and r["usage"]["edits"]==0
                assert not r["host_changes"]
                assert not r["references"] and not r["answer"]
                review=run(exe,root,6,["review",r["task"]])[-1]["receipt"]
                assert review["unresolved_effects"]==r["unresolved_effects"]
                deadline=time.monotonic()+.5
                with progress.with_suffix(".lease").open("rb") as lease:
                    while True:
                        try:
                            fcntl.flock(lease,fcntl.LOCK_EX|fcntl.LOCK_NB)
                            break
                        except BlockingIOError:
                            if time.monotonic()>=deadline:
                                raise RuntimeError("CLI descendant still holds the fixture lease")
                            time.sleep(.002)
                assert delay < 3_000_000, "A leaked pipe delayed the reply"
                return dict(mode=mode,delay_us=delay,lock_released=True,terminal=r["status"],
                            attempted=1,pending=1,review_confirmed=True)
            finally:
                if child.poll() is None:
                    child.kill()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary",type=Path)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    exe=args.binary.resolve(strict=True)
    trials=[probe(exe,mode) for mode in ("hold","left")]
    print(trials)
    with args.out.open("x") as f:
        json.dump(dict(schema="bolt.adapter-shutdown/1",binary=hashlib.sha256(exe.read_bytes()).hexdigest(),
                       scope="Synthetic Unix CLI process group and pipes only",trials=trials),f,indent=2)
        f.write("\n")
