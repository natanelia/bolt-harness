#!/usr/bin/env python3
"""Time direct local status with no CLI or credentials. Optionally exercise signed-out repair ordering."""
import argparse
import json
import os
import random
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from check_lanes import CONTRACT, FIXTURE, GOAL
from compare import ROOT, distribution, environment, require, sha, terminal, tree
from compare_files import fingerprint
from search_fixtures import SEED, clean_env, header, record

PEER = ROOT/"tests/fixtures/codex_signed_out.py"
SCRIPTS = [Path(__file__),PEER,*(ROOT/"scripts"/(p+".py") for p in
            ("check_lanes","compare","compare_files","search_fixtures"))]


def status(exe,root,env):
    env=dict(env, PATH=str(root/"profile"))
    start = time.monotonic_ns()
    p = subprocess.run([exe,"--state",root/"unused","login","status","--json"],
                       env=env,cwd=root/"empty",stdin=subprocess.DEVNULL,capture_output=True,timeout=22)
    ns = time.monotonic_ns()-start
    row, = map(json.loads,p.stdout.splitlines())
    require(not p.stderr and row["event"]=="terminal" and p.returncode==row["exit"]==4 and
            row["status"]=="provider" and not (root/"unused").exists() and
            not (root/"home"/".bolt-auth").exists() and
            row["result"]==dict(login="signed_out",account="default",credential_owner="bolt",inference=False,
                                mcp=False,codex_cli=False,direct=True,protection=None,plan_grant=False,
                                api_key_route=False,entitlement="unknown",manage_usage="https://chatgpt.com/settings/usage"),"Ambiguous local status")
    return dict(wall_ns=ns,exit=p.returncode,result=row["result"])


def control(exe,root,env):
    # Only the status command with a disposable home, profile and empty PATH.
    # No browser or inference path is part of this comparison.
    env=dict(env, PATH=str(root/"empty"))
    start=time.monotonic_ns()
    p=subprocess.run([exe,"login","status"],env=env,cwd=root/"empty",
                     stdin=subprocess.DEVNULL,capture_output=True,timeout=22)
    ns=time.monotonic_ns()-start
    lines=p.stderr.splitlines()
    warning=len(lines)==2 and lines[0].startswith(b"WARNING: proceeding, even though we could not create PATH aliases: Refusing to create helper binaries under temporary dir ")
    require(p.returncode==1 and not p.stdout and (len(lines)==1 or warning) and lines[-1]==b"Not logged in",
            "Codex did not report a clean, signed-out profile")
    return dict(wall_ns=ns,exit=p.returncode,login="signed_out",temporary_dir_warning=warning)


def order(count):
    plan=[i%2 for i in range(count)]
    random.Random(SEED).shuffle(plan)
    return ["bolt", *["codex" if i else "bolt" for i in plan]]


def ordering(exe,root,env,old):
    # Deliberately select an offline fixture here, never the real CLI.
    # It can only report signed-out and has no implementation of inference.
    peer = root/"signed-out"
    if old:
        shutil.copyfile(PEER,peer)
        peer.chmod(0o700)
    else:
        env=dict(env, PATH=str(root/"profile"))
    initial = tree(FIXTURE)
    args = [exe,"--state",root/"state","--json","fix",GOAL,"--base",FIXTURE,
            "--file","graph.py","--contract",CONTRACT,"--timeout","180"]
    if old:
        args.extend(["--codex",peer])
    start = time.monotonic_ns()
    p = subprocess.run(args,env=env,cwd=root/"empty",stdin=subprocess.DEVNULL,capture_output=True,timeout=210)
    ns = time.monotonic_ns()-start
    rows = terminal(p.stdout)
    r = rows[-1]["receipt"]
    calls = peer.with_suffix(".calls")
    trace = calls.read_text().splitlines() if calls.exists() else []
    require(trace==(["version","status"] if old else []) and r["provider"]==("codex" if old else "chatgpt") and p.returncode==r["exit"]==4 and r["status"]=="provider"
            and not r["host_changes"] and not r["unresolved_effects"] and r["candidate"] is None
            and all(r["usage"][k]==0 for k in ("api_key_calls","decisions","codex_invocations","edits"))
            and r["usage"]["guest_attempts"]==r["usage"]["checks"]==int(old)
            and tree(FIXTURE)==initial,"Unexpected signed-out repair")
    return dict(wall_ns=ns,calls=trace,receipt=r)


def measure(args):
    exes = dict(current=args.binary.resolve(strict=True))
    if args.previous:
        exes["previous"] = args.previous.resolve(strict=True)
    client=args.compare_codex.resolve(strict=True) if args.compare_codex else None
    with tempfile.TemporaryDirectory(prefix="bh-status-") as folder,args.out.open("x",encoding="utf-8") as out:
        base = Path(folder)
        h = header("local-status",{},SCRIPTS)
        require(h["seed"]==SEED,"Unexpected trial seed")
        h.update(trials=args.cycles,executables={k:sha(v) for k,v in exes.items()},
                 comparison=fingerprint(client,True)["sha256"] if client else None,
                 direct=True,empty_path=True,source_fixture=sha(FIXTURE/"graph.py"),
                 contract=sha(CONTRACT),live_login=False,inference=False)
        record(out,h)
        times, controls = [], []
        def isolate(tag):
            root = base/tag
            root.mkdir(mode=0o700)
            for d in ("empty","home","profile"):
                (root/d).mkdir(mode=0o700)
            return root,dict(clean_env(root/"home"),CODEX_HOME=str(root/"profile"))
        for i,first in enumerate(order(args.cycles)):
            sample={}
            if client and first=="codex":
                sample["codex"]=control(client,*isolate("control-"+str(i)))
            sample.update(status(exes["current"],*isolate(str(i))))
            if client and first=="bolt":
                sample["codex"]=control(client,*isolate("control-"+str(i)))
            record(out,dict(kind="status",trial=i,first=first if client else "bolt",**sample))
            if i:
                times.append(sample["wall_ns"])
                if client:
                    controls.append(sample["codex"]["wall_ns"])
        if client:
            require(fingerprint(client,True)["sha256"]==h["comparison"],"Changed comparison tool")
            stats = distribution(controls)
            print(f"Codex signed-out status n={args.cycles} p50 {stats['p50']/1e6:.3f} ms "
                  f"p95 {stats['p95']/1e6:.3f} ms",flush=True)
        stats = distribution(times)
        print(f"Local signed-out status n={args.cycles} p50 {stats['p50']/1e6:.3f} ms "
              f"p95 {stats['p95']/1e6:.3f} ms",flush=True)
        # This is an operation count control. Only the previous version boots
        # real guests, twice. Do not treat those two timings as a distribution.
        if args.previous:
            for i,arm in enumerate(("previous","current","current","previous"),1):
                row = ordering(exes[arm],*isolate("task-"+str(i)),arm=="previous")
                record(out,dict(kind="ordering",trial=i,arm=arm,**row))
                print(arm,"signed-out task, guests",row["receipt"]["usage"]["guest_attempts"],flush=True)
        record(out,dict(kind="end",end=environment()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary",type=Path)
    parser.add_argument("--compare-codex",type=Path,help="Optional trusted native binary for a paired signed-out status comparison.")
    parser.add_argument("--cycles",type=int,default=3)
    parser.add_argument("--previous",type=Path,
                        help="Also run the alpha.5 ordering control with two offline guest baselines.")
    parser.add_argument("--out",type=Path,required=True)
    args = parser.parse_args()
    require(1<=args.cycles<=200,"Choose 1 to 200 cycles")
    os.umask(0o077)
    measure(args)


if __name__=="__main__":
    main()
