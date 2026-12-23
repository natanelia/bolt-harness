#!/usr/bin/env python3
"""Diagnostic file-backed and anonymous PSS samples. No concurrent processes or timed claims."""
import argparse
from pathlib import Path
import random
import shutil
import signal
import tempfile

from search_fixtures import SEED, clean_env, environment, header, inputs, record, require, sha
from search_sessions import close, encode, response, start_peer, stop, timeout

ARMS = ("release","narrow","wide")
COPIES, REPEATS = 10,10


def memory(pid):
    fields = {}
    for line in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines():
        if line.startswith(("Pss_Anon:","Pss_File:","Pss_Shmem:","Pss:","Rss:")):
            field,count,unit=line.split()
            require(unit=="kB","Unsupported memory unit")
            fields[field[:-1]]=int(count)
    require(len(fields)==5 and 0<fields["Pss"]<=fields["Rss"],"Missing memory counter")
    return fields


def observe(binary,lines,root,env,state,target):
    cmd = [binary,"--state",state,"--json","ask","Find the relevant lines.",
           "--provider","session","--read","large.ts"]
    peer = start_peer(cmd,root,env)
    try:
        require(response(peer)[-1]["event"]=="decision_required","No prompt")
        opened=memory(peer.pid)
        refs=[]
        for i in range(0,2048,lines):
            peer.stdin.write(encode(dict(op="inspect",path="large.ts",start=i+1,end=i+lines)))
            peer.stdin.flush()
            result,prompt=response(peer)
            require(result["result"]["text"].encode()==target[i*64:(i+lines)*64]
                    and prompt["event"]=="decision_required","Invalid page")
            refs.append(result["result"]["span"])
        filled=memory(peer.pid)
        peer.stdin.write(encode(dict(op="finish",answer="Located.",refs=refs)))
        peer.stdin.flush()
        r=response(peer)[-1]["receipt"]
        close(peer)
        require(r["status"]=="answered" and not r["host_changes"] and r["usage"]["decisions"]==len(refs)+1
                and len(r["references"])==len(refs),"Invalid delivery")
        return dict(open=opened,after=filled,task=r["task"],base=r["base"],checker=r["checker"],
                    sampled_peak=r["memory"]["controller_pss_peak_sample_kib"])
    finally:
        stop(peer)


def positions():
    rng=random.Random(SEED)
    for repeat in range(REPEATS):
        entries = [(copy,arm) for copy in range(COPIES) for arm in ARMS]
        rng.shuffle(entries)
        for copy,arm in entries:
            yield repeat,copy,arm


def run(release,variant,output):
    with tempfile.TemporaryDirectory(prefix="bolt-pss-") as tmp,output.open("x",encoding="utf-8") as f:
        root=Path(tmp)
        home=root/"home"
        home.mkdir()
        env=clean_env(home)
        project,bodies,target=inputs(root,"large")
        info=header("memory",{"large":(project,bodies,target)},[Path(__file__),Path(__file__).with_name("search_sessions.py")])
        info.pop("trials")
        info.update(copies=COPIES,repeats=REPEATS,unit="KiB",binaries={"release":sha(release),"variant":sha(variant)})
        record(f,info)
        binaries={}
        for copy in range(COPIES):
            for label,path in (("release",release),("variant",variant)):
                dest=root/f"{label}-{copy}"/"bh"
                dest.parent.mkdir()
                shutil.copyfile(path,dest)
                dest.chmod(0o500)
                require(sha(dest)==info["binaries"][label],"Incorrect file copy")
                binaries[copy,label]=dest
        require(len({p.stat().st_ino for p in binaries.values()})==COPIES*2,"Aliased binaries")
        for repeat,copy,arm in positions():
            path=binaries[copy,"release" if arm=="release" else "variant"]
            state=root/f"s-{repeat}-{copy}-{arm}"
            signal.alarm(20)
            data=observe(path,512 if arm=="wide" else 192,project,env,state,target)
            signal.alarm(0)
            record(f,dict(arm=arm,copy=copy,repeat=repeat,**data))
        record(f,dict(end=environment()))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release",type=Path)
    parser.add_argument("variant",type=Path)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    signal.signal(signal.SIGALRM,timeout)
    run(args.release,args.variant,args.out)
