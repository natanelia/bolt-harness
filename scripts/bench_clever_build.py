#!/usr/bin/env python3
"""Build an isolated CleverLang revision, repeat make, edit and run the edited command.

Use on trusted Bolt sources. Writes and build products stay in a fresh directory.
Times include generation, native compilation, linkage and build orchestration.
Executable checks and disk accounting are outside those times.
"""
import argparse
import io
import json
import os
from pathlib import Path
import platform
import re
import resource
import shutil
import statistics
import subprocess
import sys
import tarfile
import tempfile
import time

from bench_build import DIAGNOSTIC, title_for, unique_size
from package import require, sha
from search_fixtures import record, environment, clean_env

DRIVER = Path(__file__).resolve()
SCHEMA = "bolt.clever-build/1"
LEAF = "src/task.clvr"
PROFILES = {"dev":("dev","build/dev","-O0"),
            "release":("build/bh","build/bh","-O3 -DNDEBUG"),
            "ssse3":("build/bh","build/bh","-O3 -DNDEBUG -mssse3")}
SUBDIRS = ("build","providers/build",".clever-home")
BUILD_INPUTS = ("Makefile","providers/Makefile","tools/input-id.sh")
ID = re.compile("[0-9a-f]{64}")


def timed(command):
    # This process has a fresh resource ledger and only one child tree.
    start = time.perf_counter_ns()
    p = subprocess.run(command,stdout=sys.stderr,stdin=subprocess.DEVNULL)
    elapsed = time.perf_counter_ns()-start
    u = resource.getrusage(resource.RUSAGE_CHILDREN)
    print(json.dumps(dict(wall_ns=elapsed,code=p.returncode,cpu_us=round((u.ru_utime+u.ru_stime)*1e6),
                          max_child_rss_kib=u.ru_maxrss,minor_faults=u.ru_minflt,major_faults=u.ru_majflt,
                          forced_switches=u.ru_nivcsw)))


def extract(repository, revision, source):
    def git(*args):
        return subprocess.check_output(["git","-C",repository,*args],timeout=120)
    commit = git("rev-parse","--verify","--end-of-options",revision+"^{commit}").decode().strip()
    data = git("archive","--format=tar",commit)
    with tarfile.open(fileobj=io.BytesIO(data),mode="r:") as archive:
        require(all(m.isfile() or m.isdir() for m in archive), "Unsupported source file")
        archive.extractall(path=source,filter="data")
    return commit, sha(data)


def overlay(repository,revision,source):
    """Replace only the build rules in a separate source snapshot for causal comparisons."""
    if not revision:
        return None
    commit = subprocess.check_output(["git","-C",repository,"rev-parse","--verify","--end-of-options",
                                      revision+"^{commit}"],timeout=15).decode().strip()
    files = {}
    for name in BUILD_INPUTS:
        b = subprocess.check_output(["git","-C",repository,"show",commit+":"+name],timeout=15)
        dest = source/name
        dest.parent.mkdir(exist_ok=True,parents=True)
        dest.write_bytes(b)
        files[name] = sha(b)
    return dict(revision=commit,files=files)


def confirm(binary, text, home):
    p = subprocess.run([binary,"--json","ask","","--provider","session","--file","label.ts"],
                       env=clean_env(home),cwd=home,stdin=subprocess.DEVNULL,capture_output=True,timeout=15)
    [event] = map(json.loads,p.stdout.splitlines())
    require(p.returncode == 2 and not p.stderr and event.get("event") == "terminal" and
            event.get("seq") == 1 and event.get("schema") == "bolt.event/1" and
            event.get("exit") == 2 and event.get("status") == "blocked" and event.get("reason") == text and
            not any(home.iterdir()),"Missing or stale compiled diagnostic")
    return sha(p.stdout)


def sequence(n):
    return [("initial",0),("unchanged",0),*[("edit",i+1) for i in range(n)]]


def measure(args):
    target, exe, flags = PROFILES[args.profile]
    with tempfile.TemporaryDirectory(dir=args.work,prefix="bolt-clever-build-") as td:
        root = Path(td).resolve()
        source = root/"tree"
        home = root/"clean"
        home.mkdir()
        commit, archive = extract(args.repository,args.revision,source)
        rules=overlay(args.repository,args.build_revision,source)
        cc = shutil.which(args.cc)
        clever = shutil.which("clever")
        require(cc and clever,"Need Clever and a C compiler")
        env={k:v for k,v in os.environ.items() if k in ("PATH","LD_LIBRARY_PATH","LIBRARY_PATH","CPATH")}
        env.update(HOME=str(home),LANG="C",LC_ALL="C",CLEVER_HOME=str(source/".clever-home"))
        def version(exe):
            return subprocess.check_output([exe,"--version"],cwd=source,env=env,text=True,
                                           timeout=45,stderr=subprocess.STDOUT).strip().splitlines()[0]
        cmd=["make",f"-j{args.jobs}","CC="+args.cc,"CFLAGS="+flags,target]
        h=dict(schema=SCHEMA,profile=args.profile,revision=commit,rules=rules,archive=archive,leaf=LEAF,
               driver=sha(DRIVER.read_bytes()),compiler=version(cc),clever=version(clever),
               host=platform.system(),arch=platform.machine(),kernel=platform.release(),
               quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
               edits=args.edits,jobs=args.jobs,command=cmd,started_ns=time.time_ns(),env=environment())
        template=(source/LEAF).read_bytes()
        require(template.count(DIAGNOSTIC.encode())==1,"Unexpected diagnostic fixture")
        require(not (source/exe).exists(),"Unexpected cached executable")
        with args.out.open("x") as f:
            record(f,h)
            for phase,index in sequence(args.edits):
                text = title_for(index,DIAGNOSTIC) if index else DIAGNOSTIC
                if index:
                    (source/LEAF).write_bytes(template.replace(DIAGNOSTIC.encode(),text.encode()))
                worker=subprocess.run([sys.executable,"-EsB",DRIVER,"--worker",*cmd],cwd=source,env=env,
                                      stdin=subprocess.DEVNULL,capture_output=True,timeout=1800,check=True)
                row=json.loads(worker.stdout)
                if row["code"]:
                    sys.stderr.buffer.write(worker.stderr[-2000:])
                    raise ValueError("Build failed. No comparison for this profile")
                binary = source/exe
                result = confirm(binary,text,home)
                data = binary.read_bytes()
                header = source/"build/dev-checker.h"
                if args.profile != "dev" or not header.exists():
                    header = source/"build/checker.h"
                ident = header.read_text()
                checker,=re.findall('"([0-9a-f]{64})"',ident)
                require(checker.encode() in data, "Compiled checker identity missing")
                if args.keep_binary and phase=="initial":
                    with args.keep_binary.open("xb") as out:
                        require(out.write(data)==len(data),"Short binary copy")
                    args.keep_binary.chmod(0o500)
                row.update(phase=phase,index=index,diagnostic=result,binary=sha(data),checker=checker,
                           executable_bytes=len(data),target_bytes=sum(unique_size(source/p) for p in SUBDIRS),
                           log=sha(worker.stderr),log_bytes=len(worker.stderr),
                           codegen=worker.stderr.count(b"clever c "),environment=environment())
                record(f,row)
                print(args.profile,phase,index,round(row["wall_ns"]/1e9,3),"s,",
                      row["max_child_rss_kib"],"KiB, generated",row["codegen"],flush=True)
            record(f,dict(finished_ns=time.time_ns()))


def audit(path):
    head,*rows,end = map(json.loads,path.read_bytes().splitlines())
    count = head["edits"]
    target,_,flags = PROFILES[head["profile"]]
    require(head["schema"]==SCHEMA and head["host"]=="Linux" and head["leaf"]==LEAF and
            head["command"][:2]==["make",f"-j{head['jobs']}"] and 1<=head["jobs"]<=64 and
            head["command"][3:]==["CFLAGS="+flags,target] and
            re.fullmatch("[a-f0-9]{40}",head["revision"]) and ID.fullmatch(head["archive"]) and
            ID.fullmatch(head["driver"]) and 0<head["started_ns"]<end["finished_ns"] and
            type(count) is int and 1<=count<=30 and
            [(r["phase"],r["index"]) for r in rows]==sequence(count),"Incomplete build sequence")
    rules=head.get("rules")
    if rules is not None:
        require(re.fullmatch("[a-f0-9]{40}",rules["revision"]) and
                set(rules["files"])==set(BUILD_INPUTS) and all(ID.fullmatch(x) for x in rules["files"].values()),
                "Unidentified build overlay")
    for r in rows:
        require(r["code"]==0 and all(type(r[k]) is int and r[k]>0 for k in
                ["wall_ns","cpu_us","max_child_rss_kib","executable_bytes","target_bytes"]) and
                r["target_bytes"]>=r["executable_bytes"] and ID.fullmatch(r["log"]),"Bad build counters")
    for k in ("binary","diagnostic","checker"):
        require(all(ID.fullmatch(r[k]) for r in rows) and rows[0][k]==rows[1][k] and
                len({r[k] for r in rows})==count+1,"Lost or stale "+k)
    return head,rows


def show(path):
    head,rows=audit(path)
    print(head["revision"][:9],head["profile"],"clean / unchanged / median edit",
          *(round(n/1e9,3) for n in (rows[0]["wall_ns"],rows[1]["wall_ns"],
                                     statistics.median(r["wall_ns"] for r in rows[2:]))),"s")


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repository",type=Path)
    ap.add_argument("--revision",default="HEAD")
    ap.add_argument("--build-revision",help="Use these Make rules on the unchanged source revision")
    ap.add_argument("--profile",choices=PROFILES,default="dev")
    ap.add_argument("--cc",choices=["cc","clang","gcc"],default="clang")
    ap.add_argument("--jobs",type=int,default=4)
    ap.add_argument("--edits",type=int,default=1)
    ap.add_argument("--work",type=Path)
    ap.add_argument("--out",type=Path)
    ap.add_argument("--keep-binary",type=Path)
    ap.add_argument("--audit",type=Path)
    args=ap.parse_args()
    if args.audit:
        show(args.audit)
        return
    if not (args.out and args.repository and 1<=args.edits<=30 and 1<=args.jobs<=64):
        ap.error("Choose a source repository, output file, 1–30 edits and 1–64 jobs")
    measure(args)
    show(args.out)


if __name__=="__main__":
    if sys.argv[1:2]==["--worker"]:
        timed(sys.argv[2:])
    else:
        main()
