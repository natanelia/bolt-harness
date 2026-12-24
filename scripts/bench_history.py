#!/usr/bin/env python3
"""Open the first page of real synthetic Bolt journals. Never uses existing history."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import tempfile
import time

from compare import environment, distribution, require
from search_fixtures import clean_env

BODY = b'{"op":"inspect","path":"entry.py"}\n{"op":"finish","answer":"Look here","refs":["s1"]}\n'


def invoke(binary, root, args, data=b""):
    cmd = [binary, "--state", root/"tasks", "--json", *args]
    env = clean_env(root)
    start = time.monotonic_ns()
    p = subprocess.run(cmd, cwd=root/"project", env=env, input=data, capture_output=True, timeout=30)
    elapsed = time.monotonic_ns() - start
    rows = list(map(json.loads, p.stdout.splitlines()))
    require(p.returncode == 0 and rows and rows[-1]["event"] == "terminal"
            and sum(v["event"] == "terminal" for v in rows) == 1, (p.returncode,p.stdout[-500:]))
    return rows[-1],elapsed


def setup(binary, root, count, workers):
    def generate(_):
        row, _ = invoke(binary, root, ["ask","Find entry","--provider","session","--read","entry.py"], BODY)
        receipt = row["receipt"]
        require(receipt["status"] == "answered" and len(receipt["references"])==1
                and not receipt["host_changes"] and not receipt["unresolved_effects"], "Incomplete history")
    (root/"project").mkdir()
    (root/"project/entry.py").write_bytes(b"def entry(): return 1\n")
    (root/"tasks").mkdir(mode=0o700)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for start in range(0,count,128):
            list(pool.map(generate, range(start,min(count,start+128))))
            if start and start%2048==0:
                print("Prepared",min(count,start+128),"tasks",flush=True)
    # Demand historical display even when the original sources are gone.
    (root/"project/entry.py").rename(root/"archived.py")
    paths = list((root/"tasks").glob("*.bolt"))
    require(len(paths)==count, "Missing journal")
    return sorted(paths, key=lambda p:(p.stat().st_mtime_ns,p.stem), reverse=True)


def trial(exe, root, expected):
    result, elapsed = invoke(exe, root, ["tasks","--limit",str(len(expected))])
    page = result["result"]
    require(page["freshness"]=="historical" and page["project_access"] is False, "History must be inert")
    rows = page["tasks"]
    require([x["task"] for x in rows]==expected and all(
        x["recorded"]=="answered" and x["first_path"]=="entry.py" and not x["pending"] for x in rows
    ),"Stale, skipped or damaged history")
    return elapsed


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("binary",type=Path)
    p.add_argument("--control",type=Path)
    p.add_argument("--sessions",type=int,default=10000)
    p.add_argument("--workers",type=int,default=3)
    p.add_argument("--cycles",type=int,default=100)
    p.add_argument("--page",type=int,default=10)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    require(1<=a.page<=min(50,a.sessions) and a.sessions<=25000 and 1<=a.cycles<=500 and 1<=a.workers<=8,
            "Outside measured scope")
    arms = {"candidate":a.binary.resolve(strict=True)}
    if a.control:
        arms["control"]=a.control.resolve(strict=True)
    def metadata(binary):
        return dict(sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
                    version=subprocess.check_output([binary,"--version"],text=True).strip())
    report=dict(schema="bolt.history/1", os=platform.system(),kernel=platform.release(),
                machine=platform.machine(),sessions=a.sessions,page=a.page,workers=a.workers,
                cycles=a.cycles,executables={k:metadata(b) for k,b in arms.items()},
                scope="Warm directory, one warmup, new process to exit, local session tasks. Synthetic inputs. Original source removed.",samples=[])
    with tempfile.TemporaryDirectory(prefix="bolt-history-") as tmp:
        root=Path(tmp)
        start=time.monotonic_ns()
        journals=setup(arms["candidate"],root,a.sessions,a.workers)
        report.update(setup_ns=time.monotonic_ns()-start, bytes=sum(p.stat().st_size for p in journals))
        targets=[p.stem for p in journals[:a.page]]
        report["before"]=environment()
        report["warmup_ns"]={arm:trial(exe,root,targets) for arm,exe in arms.items()}
        rng=random.Random(81053)
        for i in range(a.cycles):
            order=list(arms)
            rng.shuffle(order)
            for arm in order:
                report["samples"].append(dict(arm=arm,trial=i+1,wall_ns=trial(arms[arm],root,targets)))
        report["after"]=environment()
        # A new task must be visible. Invalidating its last frame must
        # withhold the delivery even if the timestamp ordering is intact.
        (root/"archived.py").rename(root/"project/entry.py")
        fresh,_=invoke(arms["candidate"],root,["ask","Find entry","--provider","session","--read","entry.py"],BODY)
        task=fresh["receipt"]["task"]
        path=root/"tasks"/f"{task}.bolt"
        future=max(path.stat().st_mtime_ns,journals[0].stat().st_mtime_ns)+2_000_000_000
        os.utime(path,ns=(future,future))
        trial(arms["candidate"],root,[task])
        prior=path.read_bytes()
        path.write_bytes(prior[:-1])
        os.utime(path,ns=(future,future))
        v,_=invoke(arms["candidate"],root,["tasks","--limit","1"])
        newest,=v["result"]["tasks"]
        require(newest["task"]==task and newest["recorded"]=="unknown","Torn task was promoted")
        report["fresh_insert"]=report["torn_withheld"]=True
        # In-place changes don't update the parent directory mtime. The
        # newer timestamp and repaired bytes must both be observed.
        path.write_bytes(prior)
        os.utime(path, ns=(future, future))
        trial(arms["candidate"], root, [task])
        old = journals[-1]
        os.utime(old, ns=(future + 2_000_000_000, future + 2_000_000_000))
        trial(arms["candidate"], root, [old.stem])
        os.utime(path, ns=(future + 2_000_000_000, future + 2_000_000_000))
        trial(arms["candidate"], root, sorted([task, old.stem], reverse=True))
        old.unlink()
        trial(arms["candidate"], root, [task])
        report.update(restored=True, in_place_rerank=True, tied_names=True, removal=True)
    report["distribution_ns"]={k:distribution([s["wall_ns"] for s in report["samples"] if s["arm"]==k]) for k in arms}
    print(report["distribution_ns"])
    with a.out.open("x") as output:
        json.dump(report,output,indent=2)
        output.write("\n")


if __name__=="__main__":
    main()
