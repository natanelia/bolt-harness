#!/usr/bin/env python3
"""Inject journal failures in local sessions with Linux strace. Never time traced runs."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import tempfile

from compare import require, sha, terminal, tree
from measure_cli import change, fixture


def invoke(binary, root, project, intent, fault=None):
    state = root/"state"
    state.mkdir(mode=0o700)
    trace = root/"trace"
    prefix = ["strace", "-qq", "-o", trace, "-e", "trace=fsync,fdatasync,lseek,ftruncate,openat,openat2"]
    if fault:
        syscall, number = fault
        prefix.extend(["-e", f"inject={syscall}:error=EIO:when={number}"])
    cmd = [binary, "--json", "--state", state]
    args = [intent, "Use Gray", "--provider", "session"]
    if intent == "fix":
        args.extend(["--file", "label.ts", "--contract", "checks.json", "--focus", "label.ts"])
        actions = [change("r0", "s1", "Grey", "Gray")]
    else:
        args.extend(["--read", "label.ts", "--context", "support"])
        actions = [dict(op="inspect", path="label.ts"), dict(op="finish", answer="label", refs=["s1"])]
    body = b"".join(json.dumps(a).encode()+b"\n" for a in actions)
    live = subprocess.run([*prefix,*cmd,*args], cwd=project, input=body, capture_output=True, timeout=15)
    events = terminal(live.stdout)
    task = events[0]["task"]
    review = subprocess.run([*cmd, "review", task], cwd=project, stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=15)
    reviewed = terminal(review.stdout)[-1]
    lines = trace.read_text().splitlines()
    require(not any("fdatasync(" in l for l in lines), "Unexpected data-only sync")
    calls = lambda name: [l for l in lines if l.startswith(name+"(")]
    result = dict(intent=intent, fault=list(fault) if fault else None, syncs=len(calls("fsync")),
                  opens=sum('"module00.ts"' in l and "O_RDONLY" in l and "O_PATH" not in l
                            for l in lines if l.startswith(("openat(", "openat2("))),
                  seeks=len(calls("lseek")), truncated=len(calls("ftruncate")),
                  live=[live.returncode,events[-1]["status"]], review=[review.returncode,reviewed["status"]])
    if fault:
        injected = [l for l in lines if "INJECTED" in l]
        require(len(injected)==1 and injected[0].startswith(syscall+"(") and "EIO" in injected[0],
                "Injection did not reach selected call")
        require(live.returncode and review.returncode and
                all(s[1] not in ("verified","answered") for s in [result["live"],result["review"]]),
                f"Failed barrier accepted: {result}")
    else:
        ok = "verified" if intent=="fix" else "answered"
        r = events[-1]["receipt"]
        require(result["live"] == result["review"] == [0,ok] and not r["unresolved_effects"]
                and not r["host_changes"] and r["usage"]["checks"]==(2 if intent=="fix" else 0)
                and r["usage"]["guest_attempts"]==r["usage"]["codex_invocations"]==0
                and all(re.search(r"= 0$",l) for l in calls("fsync")), "Unexpected control")
        result["base"] = r["base"]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("control", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    old, new = (x.resolve(strict=True) for x in (args.control,args.candidate))
    report = dict(schema="bolt.barriers/1", script=sha(Path(__file__)), control=sha(old),
                  candidate=sha(new), runs=[])
    with tempfile.TemporaryDirectory(prefix="bolt-sync-") as tmp:
        project = Path(tmp)/"code"
        fixture(project, context=True)
        before = tree(project)

        def trial(exe, intent, fault=None):
            with tempfile.TemporaryDirectory(dir=tmp) as here:
                result = invoke(exe, Path(here), project, intent, fault)
            require(tree(project)==before, "Host fixture changed")
            print(json.dumps(result),flush=True)
            return result

        report["previous"] = trial(old,"ask")
        for intent in ("ask","fix"):
            arm = trial(new,intent)
            report["runs"].append(arm)
            for n in range(1,arm["syncs"]+1):
                report["runs"].append(trial(new,intent,("fsync",n)))
            require(arm["seeks"]==1, "Review the readback fault location")
            report["runs"].append(trial(new,intent,("lseek",1)))
        require(report["previous"]["base"]==report["runs"][0]["base"], "Different read scope")
    with args.out.open("x",encoding="utf-8") as output:
        output.write(json.dumps(report,indent=2,sort_keys=True)+"\n")


if __name__=="__main__":
    main()
