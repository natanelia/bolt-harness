#!/usr/bin/env python3
"""Exercise a concurrent reader and single storage faults in a generated Linux review."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from compare import require, sha, terminal, tree
from measure_cli import change, fixture


def trial(binary, base, test, change_input):
    project = base/"project"
    state = base/"private"
    trace = base/"calls"
    fixture(project)
    before = tree(project)
    cmd = [binary,"--json","--state",state]
    env = dict(HOME=str(base),PATH=os.defpath,LANG="C")
    options = dict(cwd=project,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    data = (json.dumps(change("r0","s1","Grey","Gray"))+"\n").encode()
    fix = subprocess.run([*cmd,"fix","Use Gray","--provider","session","--file","label.ts",
                          "--contract","checks.json","--focus","label.ts"],input=data,timeout=12,**options)
    receipt = terminal(fix.stdout)[-1]["receipt"]
    require(fix.returncode==0 and receipt["status"]=="verified", "Cannot create verified fixture")
    task = receipt["task"]
    journal = state/(task+".bolt")
    note = state/(task+".review")
    origin = sha(journal)
    read = [*cmd,"review",task]
    record = [*read,"--record","accept","--revision",receipt["candidate"],"--review-ms","322"]

    def lookup():
        proc = subprocess.run(read,stdin=subprocess.DEVNULL,timeout=8,**options)
        result = terminal(proc.stdout,task)[-1]
        feedback = result.get("receipt",{}).get("review")
        if feedback == "pending":
            feedback = None
        if feedback:
            require(feedback["task"]==task and feedback["revision"]==receipt["candidate"]
                    and feedback["action"]=="accept" and feedback["review_ms"]==322,
                    "Wrong review delivered")
        require(result["exit"]==proc.returncode, "Incorrect read status")
        return dict(status=result["status"], noted=bool(feedback),code=proc.returncode)

    prefix = ["strace","-y","-qq","-o",trace,"-e","trace=fsync,fdatasync,write,lseek,ftruncate"]
    if test:
        prefix.extend(["-e","inject="+test])
    concurrent = None
    source = project/"label.ts"
    old = source.read_bytes()
    crash = "signal=SIGKILL" in test
    proc = subprocess.Popen([*prefix,*record],stdin=subprocess.DEVNULL,**options)
    try:
        if "delay_enter" in test:
            start = time.monotonic()
            while (not note.exists() or not note.stat().st_size or
                   (test.endswith("when=3") and not note.read_bytes().endswith(b"}"))):
                require(proc.poll() is None and time.monotonic()-start<8,"Writer never reached sync")
                time.sleep(.003)
            if change_input:
                source.write_bytes(old+b"// new edit\n")
            else:
                concurrent = lookup()
            require(proc.poll() is None, "Reader missed the delayed sync")
        output, errors = proc.communicate(timeout=15)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=4)
    if change_input:
        require(source.read_bytes()==old+b"// new edit\n", "User change overwritten")
        source.write_bytes(old)
    require(not errors, errors.decode(errors="replace")[:300])
    if crash:
        require(proc.returncode in (-9,137) and b'"event":"terminal"' not in output,
                ("Expected interrupted save",proc.returncode))
        end = dict(status="unknown",exit=proc.returncode)
    else:
        end = terminal(output,task)[-1]
    require(end["exit"]==proc.returncode and sha(journal)==origin and tree(project)==before,
            "Inconsistent delivery or changed task")
    lines = trace.read_text().splitlines()
    require(not any(x.startswith("fdatasync(") for x in lines),"Unexpected fdatasync")
    if test and "delay_enter" not in test and not crash:
        injected = [x for x in lines if "INJECTED" in x]
        destination = state if test=="fsync:error=EIO:when=2" else note
        require(len(injected)==1 and f"<{destination}>" in injected[0],
                ("Wrong syscall selected",injected[:1]))
    calls = {name:[i for i,row in enumerate((l for l in lines if l.startswith(name+"(")),1)
                   if ".review>" in row] for name in ("write","fsync","lseek","ftruncate")}
    after = lookup()
    result = dict(test=test or "control", changed=change_input, code=proc.returncode,status=end["status"],
                  reader=concurrent, after=after, calls=calls, bytes=note.stat().st_size if note.exists() else None)
    if not test or concurrent:
        require(proc.returncode==0 and after["noted"] and after["code"]==0,"Clean review not visible")
    else:
        require(proc.returncode!=0,"Injected failure unexpectedly succeeded")
    return result


def exercise(binary, strict):
    runs = []

    def run(injection="", change_input=False):
        with tempfile.TemporaryDirectory(prefix="review-barrier-") as tmp:
            result = trial(binary,Path(tmp),injection,change_input)
        runs.append(result)
        return result

    calls = run()["calls"]
    require(len(calls["write"])==(2 if strict else 1)
            and calls["fsync"]==([1,3] if strict else [1]), "Recheck review syscall sequence")
    for number in calls["fsync"]:
        waiting = run(f"fsync:delay_enter=1s:when={number}")
        if strict:
            require(not waiting["reader"]["noted"] and waiting["reader"]["code"]==6,
                    "Uncommitted decision visible")
    if strict:
        require(len(calls["lseek"])==2, "Check both readback locations")
        stale = run("fsync:delay_enter=1s:when=1", True)
        require(stale["code"]==5 and not stale["after"]["noted"] and stale["bytes"] is None,
                "Conflicting edit during save")
        crashed = run("fsync:signal=SIGKILL:when=1")
        require(crashed["after"]["code"]==6 and not crashed["after"]["noted"],
                "Incomplete decision survived a crash")
    for name,kind,ordinals in [("fsync","EIO",range(1,max(calls["fsync"]+[2])+1)),
                               ("write","ENOSPC",calls["write"]),("lseek","EIO",calls["lseek"])]:
        for number in ordinals:
            failed = run(f"{name}:error={kind}:when={number}")
            if strict:
                require(failed["code"]==6 and not failed["after"]["noted"]
                        and failed["after"]["code"]==0 and failed["bytes"] is None,
                        ("A failed decision survived reopening",failed))
    return dict(binary=sha(binary),strict=strict,observations=runs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary",type=Path)
    parser.add_argument("--baseline",type=Path)
    parser.add_argument("--out",required=True,type=Path)
    args = parser.parse_args()
    out = dict(schema="bolt.review-barriers/1",driver=sha(Path(__file__)))
    if args.baseline:
        out["baseline"] = exercise(args.baseline.resolve(strict=True),False)
    out["current"] = exercise(args.binary.resolve(strict=True),True)
    with args.out.open("x") as handle:
        print(json.dumps(out,indent=2),file=handle)
    print("Verified review lock, saved note and failed writes")


if __name__=="__main__":
    main()
