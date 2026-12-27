"""Compare admitted, blocked and fallback batches using a disposable directory."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path.cwd()/"scripts"))
from search_fixtures import clean_env

def require(value, message):
    if not value:
        raise ValueError(message)

def revision(project, files):
    h = hashlib.sha256(b"bolt.live-scan/1")
    for tag, path in [(b"r",project),(b"d",project),*((b"f",p) for p in files)]:
        name = b"." if path == project else path.name.encode()
        s = path.stat()
        h.update(tag + struct.pack("<Q",len(name)) + name + struct.pack(
            "<QQI",s.st_dev,s.st_ino,stat.S_IMODE(s.st_mode)))
        if tag == b"f":
            h.update(struct.pack("<Q",s.st_size) + path.read_bytes())
    h.update(struct.pack("<Q",0))
    return h.hexdigest()

def run(tmp, bins):
    project,home = tmp / "src",tmp / "home"
    project.mkdir()
    home.mkdir()
    env = dict(clean_env(home), TMPDIR=str(tmp))
    state = tmp/"state"
    outcomes = {}
    selected = [0,95,96,191,192,287,288,575,576,4031,4032,4223]
    files = [project/f"s{i:05}.ts" for i in range(4224)]
    def body(i):
        value = "xyxyxy 🌐 " + ("edge-case" if i in selected else "okay")
        return value.encode().ljust(511) + b"\n"
    for i,p in enumerate(files):
        p.write_bytes(body(i))
    def trial(label, flags=(), code=0):
        args = ["--json","--no-history","--state",state,"search","--base",project,"--context",".",
                "edge-case","xy","yx","🌐","absent","x","okay","e-case",*flags]
        rows = []
        for exe in bins:
            p=subprocess.run([exe,*args],cwd=project,env=env,stdin=subprocess.DEVNULL,
                             capture_output=True,timeout=8)
            require(not p.stderr and p.returncode==code and not state.exists(),label)
            event=json.loads(p.stdout)
            require(event["event"]=="terminal" and event["seq"]==1 and event["exit"]==code,label)
            if code:
                require("result" not in event and event["status"]=={2:"blocked",3:"exhausted",5:"stale"}[code],label)
            else:
                result=event["result"]
                for key in ("observed_us","recheck_us"):
                    require(result.pop(key)>0,label)
                require(not result["host_changes"] and not result["model_calls"],label)
                rows.append(result)
        outcomes[label]=code
        if rows:
            require(rows[0]==rows[1],label)
            return rows[0]
    original=trial("base")
    require(original["revision"]==revision(project,files),"independent digest")
    terms=original["results"]
    require([q["matches"] for q in terms]==[12,12672,8448,4224,0,12672,4212,12],"counts")
    require([hit["path"] for hit in terms[0]["hits"]]==[files[i].name for i in selected[:8]],"merge order")
    trial("insufficient-memory",["--memory-mib","31"],3)
    require(trial("serial-floor",["--memory-mib","32"])==original,"memory fallback")
    trial("filtered",["--glob","s*.ts"])
    i=191
    count=96
    padding=65536-count*(37+len(files[0].name)+512)
    for extra in (0,1):
        files[i].write_bytes(body(i)+b" "*(padding+extra))
        row=trial(f"framing-plus-{extra}")
        require(row["revision"]==revision(project,files),"frame identity")
    files[i].write_bytes(body(i))
    for i in (0,96,192,287,576,4223):
        files[i].write_bytes(b"")
        trial(f"empty-{i}")
        files[i].write_bytes(b" " * 65537)
        trial(f"large-{i}")
        files[i].write_bytes(b"client_secret")
        trial(f"marker-{i}",code=2)
        files[i].write_bytes(body(i))
    files[95].write_bytes(b"\xff")
    files[96].write_bytes(b" " * 65537)
    trial("ordered-failure-before-fallback",code=2)
    files[95].write_bytes(body(95))
    files[96].write_bytes(body(96))
    require(trial("restored",["--expected-revision",original["revision"]])==original,"restoration")
    return outcomes

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("control",type=Path)
    p.add_argument("candidate",type=Path)
    p.add_argument("output",type=Path)
    args=p.parse_args()
    bins=[args.control.resolve(strict=True),args.candidate.resolve(strict=True)]
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="tree-parity-") as tmp:
        checks=run(Path(tmp),bins)
    with args.output.open("x") as out:
        print(json.dumps(dict(schema="bolt.search-boundaries/1",
            builds=[hashlib.sha256(p.read_bytes()).hexdigest() for p in bins],checks=checks),indent=2),file=out)
    print(f"{len(checks)} batch checks passed")
