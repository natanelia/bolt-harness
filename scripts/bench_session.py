#!/usr/bin/env python3
"""Measure session recovery and the next safe terminal prompt on Linux. Offline only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import struct
import subprocess
import tempfile
import time

from bench_history import BODY, invoke
from bench_journal import SOURCE
from check_chat import terminal, receive, PROMPT
from compare import distribution, environment, require, sha
from search_fixtures import clean_env


def prepare(binary, root, turns):
    project = root/"project"
    project.mkdir()
    source = project/"entry.py"
    source.write_bytes(b"def entry(): return 1\n")
    (root/"tasks").mkdir(mode=0o700)
    session, _ = invoke(binary, root, ["session","new"])
    key = session["result"]["session"]
    tasks, samples = [], []
    for n in range(1, turns+1):
        row, elapsed = invoke(binary, root, ["ask",f"Find entry at turn {n}","--provider","session",
                                             "--session",key,"--read","entry.py"],BODY)
        r = row["receipt"]
        require(r["status"] == "answered" and len(r["references"]) == 1
                and r["session"] == dict(id=key,turn=n) and r["usage"]["decisions"] == 2
                and not r["host_changes"] and not r["unresolved_effects"], ("Incomplete turn",n))
        tasks.append(r["task"])
        samples.append(elapsed)
        if n % 500 == 0:
            print("Durable turns",n,flush=True)
    require(len(set(tasks)) == turns == len(list((root/"tasks").glob("*.bolt"))), "Task omission or reuse")
    index = root/"tasks"/f"session-{key}.bin"
    checkpoint = index.read_bytes()
    magic, count, ctx, digest = struct.unpack_from("<4sI32s32s",checkpoint)
    entries = checkpoint[72:]
    require(magic == b"BHS1" and count == turns and len(entries) == turns*48 and
            [task.hex() for task,_ in struct.iter_unpack("<16s32s",entries)] == tasks and
            hashlib.sha256(b"bolt.session-list/1"+magic+key.encode()+ctx+entries+checkpoint[4:8]).digest()==digest,
            "Checkpoint differs from the independently recorded sequence")
    # Navigation must work after working files change. Any read for a fresh
    # answer needs a new selection, and recovery cannot reopen old grants.
    source.rename(project/"archived.py")
    return key, tasks, index, samples


def measured(launcher, binary, root, key, tasks, audit=False):
    suffix = ["--audit"] if audit else []
    p = subprocess.run([launcher,binary,"--state",root/"tasks","--json","session",key,*suffix],
                       cwd=root/"project", env=clean_env(root), stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=25,check=True)
    event, = list(map(json.loads,p.stdout.splitlines()))
    header = event["result"]
    expected = [dict(turn=n,task=tasks[n-1]) for n in range(max(1,len(tasks)-11),len(tasks)+1)]
    require(event["event"]=="terminal" and event["status"]=="answered"
            and header["schema"]=="bolt.session/1" and header["turns"]==len(tasks)
            and header["session"]==key and header["latest"]==tasks[-1] and not header["current"]
            and header["entries"]==expected and header["through"]==len(tasks) and not header["more"]
            and header["recorded"]=="answered" and header["grants_restored"]==header["effects_replayed"]==0
            and header["context_restored"] is False, "Incomplete control recovery")
    if audit:
        require(header["replay"]=="all" and header["journals_checked"]==len(tasks),"Incomplete full replay")
    else:
        require(header.get("replay","latest")=="latest" and header.get("journals_checked",1)==1,
                "Unexpected replay depth")
    return json.loads(p.stderr)


def prompt(binary,root,key,tasks):
    with terminal(binary,root,["chat","--state",root/"tasks","--session",key]) as (_,fd,start):
        frame = receive(fd,PROMPT,10)
        elapsed = time.monotonic_ns()-start
        require(all(v in frame for v in (f"Reopened turn {len(tasks)}".encode(),tasks[-1].encode(),key.encode(),
                                         b"No grants",b"No files selected")), "Incomplete terminal resume")
        os.write(fd,b"/exit\r")
    return elapsed


def negative(binary, root, key, path, tasks, audit):
    checkpoint = path.read_bytes()
    def rejected(*flags):
        cmd = [binary,"--json","--state",root/"tasks","session",key,*flags]
        p = subprocess.run(cmd,env=clean_env(root),cwd=root/"project",capture_output=True,timeout=20)
        last, = list(map(json.loads,p.stdout.splitlines()))
        require(p.returncode==6 and last["status"]=="unresolved" and "result" not in last,"Damaged state restored")
    broken = bytearray(checkpoint)
    broken[72] ^= 1
    for corrupt in [broken,checkpoint[:-1],checkpoint[:-48]]:
        path.write_bytes(corrupt)
        rejected()
    path.write_bytes(checkpoint)
    latest = root/"tasks"/(tasks[-1]+".bolt")
    body = latest.read_bytes()
    latest.write_bytes(body[:-1])
    rejected()
    latest.write_bytes(body)
    rejected_cases = ["earliest_entry","short_tail","complete_entry_missing","task_torn"]
    if audit and len(tasks)>1:
        first = root/"tasks"/(tasks[0]+".bolt")
        body = first.read_bytes()
        first.write_bytes(body[:-1])
        page,_ = invoke(binary,root,["session",key])
        require(page["result"]["journals_checked"]==1 and page["result"]["latest"]==tasks[-1],
                "Historical page made an unsupported claim")
        rejected("--audit")
        first.write_bytes(body)
        rejected_cases.append("earliest_task_torn_on_full_replay")
    return rejected_cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary",type=Path)
    parser.add_argument("--turns",type=int,default=128,help="Use 5000 for the PRD latency condition")
    parser.add_argument("--samples",type=int,default=20)
    parser.add_argument("--audit-samples",type=int,default=0,help="Separate complete journal replay trials")
    parser.add_argument("--out",type=Path,required=True)
    args = parser.parse_args()
    require(platform.system()=="Linux" and 1<=args.samples<=500 and 0<=args.audit_samples<=500 and 1<=args.turns<=10000,"Invalid measurement condition")
    exe = args.binary.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="bolt-session-") as temp:
        root = Path(temp).resolve()
        launcher = root/"measure"
        subprocess.run(["g++","-O2","-std=c++23","-Wall","-Wextra","-Werror",SOURCE,"-o",launcher],
                       check=True,timeout=30)
        t0 = time.monotonic_ns()
        key,tasks,path,create = prepare(exe,root,args.turns)
        setup = time.monotonic_ns()-t0
        previous = sha(path)
        measured(launcher,exe,root,key,tasks)
        prompt(exe,root,key,tasks)
        report = dict(schema="bolt.session-bench/1", script=sha(Path(__file__)), launcher=sha(SOURCE),
                      binary=sha(exe), turns=len(tasks), history_bytes=path.stat().st_size,
                      setup_ns=setup, append_command_ns=create, samples=[], before=environment(),
                      host=dict(arch=platform.machine(),kernel=platform.release(),affinity=sorted(os.sched_getaffinity(0)),
                                cpu=next(l.split(":",1)[1].strip() for l in Path("/proc/cpuinfo").read_text().splitlines()
                                         if l.startswith("model name")),quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip()))
        for trial in range(args.samples):
            if trial%2==0:
                ready = prompt(exe,root,key,tasks)
            stats = measured(launcher,exe,root,key,tasks)
            if trial%2==1:
                ready = prompt(exe,root,key,tasks)
            report["samples"].append(dict(prompt_ns=ready,**stats))
        report["after"] = environment()
        if args.audit_samples:
            measured(launcher,exe,root,key,tasks,True)
            report["audit_before"] = environment()
            report["audit"] = []
            for i in range(args.audit_samples):
                report["audit"].append(measured(launcher,exe,root,key,tasks,True))
                if (i+1)%20==0:
                    print("Full replays",i+1,flush=True)
            report["audit_after"] = environment()
            report["audit_summary"] = {k:distribution(row[k] for row in report["audit"])
                                       for k in report["audit"][0]}
            print("Full audit",json.dumps(report["audit_summary"]),flush=True)
        require(previous==sha(path) and len(list((root/"tasks").glob("*.bolt")))==args.turns,
                "Unexpected mutation during recovery")
        report["rejected"] = negative(exe,root,key,path,tasks,args.audit_samples)
        report["summary"] = {k:distribution(row[k] for row in report["samples"]) for k in report["samples"][0]}
    with args.out.open("x") as f:
        json.dump(report,f,separators=(",",":"))
        f.write("\n")
    print(json.dumps(report["summary"]))


if __name__ == "__main__":
    main()
