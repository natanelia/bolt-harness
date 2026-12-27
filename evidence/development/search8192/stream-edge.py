"""Compare two Bolt builds on generated stream boundaries with no live data."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path.cwd()/"scripts"))
from check_port_safety import version
from search_fixtures import clean_env

def require(condition, message):
    if not condition:
        raise ValueError(message)

def run(tmp, bins):
    project, home = tmp/"src",tmp/"home"
    project.mkdir()
    home.mkdir()
    env = dict(clean_env(home), TMPDIR=str(tmp))
    state = tmp/"state"
    target = project/"block.ts"
    total = 8*1024*1024
    block = 256*1024
    good = bytearray(b" "*63+b"\n") * (total//64)
    marks = []
    for i, split in enumerate([1,2,3]):
        at = block * (i+1)-split
        word = "🟥run\r\nxyxyxy".encode()
        marks.append(at)
        good[at:at+len(word)] = word
    good.extend(b"last\n")
    target.write_bytes(good)
    statuses={}
    def trial(label,command,code=0):
        stats=target.stat()
        before=(stats.st_mode,stats.st_mtime_ns,stats.st_size,stats.st_ino)
        rows=[]
        for tool in bins:
            args=[tool,"--json","--no-history","--state",state,*command,"--base",project]
            p=subprocess.run(args, cwd=project, env=env, stdin=subprocess.DEVNULL,capture_output=True,timeout=8)
            require(not p.stderr and p.returncode==code and not state.exists(),label)
            event=json.loads(p.stdout)
            require(event["event"]=="terminal" and event["seq"]==1 and event["exit"]==code,label)
            if code:
                require("result" not in event and event["status"]=={2:"blocked",5:"stale"}[code],label)
            else:
                result=event["result"]
                for key in ("observed_us","recheck_us"):
                    require(result.pop(key)>0,label)
                require(result["bytes"]==stats.st_size and not result["host_changes"] and not result["model_calls"],label)
                rows.append(result)
        after=target.stat()
        require(before==(after.st_mode,after.st_mtime_ns,after.st_size,after.st_ino),label)
        statuses[label]=code
        if rows:
            require(rows[0]==rows[1],label)
            return rows[0]
    find=["search","--read",target.name,"🟥run","xy","yx","last","absent"]
    read=["read",target.name]
    result=trial("unicode",find)
    hits=result["results"]
    require([x["matches"] for x in hits]==[3,9,6,1,0] and [x["byte"] for x in hits[0]["hits"]]==marks and hits[1]["truncated"],"counts")
    trial("page-offset",[*read,"--offset",str(marks[1]),"--bytes","61"])
    trial("offset-mid-scalar",[*read,"--offset",str(marks[1]+1),"--bytes","61"],2)
    trial("page-line",[*read,"--line","4096","--bytes","63"])
    trial("ranges",[*read,"--lines","4095-4098,8191-8194,12287-12290,131072-131073"])
    trial("legacy-pin",[*find,"--expected-revision",version(project,[target.name])])
    trial("current-pin",[*find,"--expected-revision",result["revision"]])
    tail=good[:-5]
    target.write_bytes(tail)
    trial("exact-multiple",find)
    trial("stale-pin",[*find,"--expected-revision",result["revision"]],5)
    for where,bad in [("bad-utf8",b"\xf0\x80"),("marker",b"client_secret"),("control",b"x\x1b"),
                      ("word",b"absk"+"0".encode()*40)]:
        for kind,at in [("begin",0),("across",block*7-1),("end",total-len(bad))]:
            t=tail.copy()
            t[at:at+len(bad)]=bad
            target.write_bytes(t)
            trial(f"{where}-{kind}",find,2)
    return statuses

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("control",type=Path)
    p.add_argument("candidate",type=Path)
    p.add_argument("out",type=Path)
    args=p.parse_args()
    bins=[args.control.resolve(strict=True),args.candidate.resolve(strict=True)]
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="large-stream-") as tmp:
        outcomes=run(Path(tmp),bins)
    with args.out.open("x") as out:
        print(json.dumps(dict(schema="bolt.large-stream-check/1",
            builds=[hashlib.sha256(p.read_bytes()).hexdigest() for p in bins],checks=outcomes),indent=2),file=out)
    print(f"{len(outcomes)} stream checks passed")
