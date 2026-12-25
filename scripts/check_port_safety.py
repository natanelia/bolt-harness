#!/usr/bin/env python3
"""Exercise independent negative controls against a compiled Bolt CLI.

Only synthetic files are read. Do not write raw stdout or stderr to the report.
A nonzero result means one or more obligations failed or are unsupported.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import struct
import subprocess
import tempfile

from bench_tree import digest
from search_fixtures import clean_env, describe

SCHEMA = "bolt.port-controls/1"
SECRET = b"WITHHOLD_45ad13"
OK = (0,"answered")
DENY = (2,"blocked")
STALE = (5,"stale")
LIMIT = (3,"exhausted")


def version(root, paths, names=False):
    """Independent calculation of the live view for these fixtures only."""
    h = hashlib.sha256(b"bolt.live-paths/1" if names else b"bolt.live-scan/1")
    for label in [".", *(["src"] if names or len(paths)>1 else []), *paths]:
        path = root/label
        data = label.encode()
        s = path.lstat()
        tag = {".":b"r","src":b"d"}.get(label,b"p" if names else b"f")
        h.update(tag + struct.pack("<Q",len(data)) + data + struct.pack(
            "<QQI",s.st_dev,s.st_ino,stat.S_IMODE(s.st_mode)))
        if not names and label in paths:
            h.update(struct.pack("<Q",s.st_size) + path.read_bytes())
    h.update(struct.pack("<Q",0))
    return h.hexdigest()


def image(root):
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        s = p.lstat()
        h.update(str((p.relative_to(root),s.st_mode,s.st_dev,s.st_ino,s.st_nlink,s.st_size,
                      s.st_mtime_ns,s.st_ctime_ns)).encode())
        if stat.S_ISREG(s.st_mode):
            h.update(p.read_bytes())
        if p.is_symlink():
            h.update(os.fsencode(os.readlink(p)))
    return h.digest()


class Trial:
    def __init__(self, root, exe):
        self.executable = exe
        self.work = root/"tree"
        self.work.mkdir()
        self.home = root/"home"
        self.home.mkdir()
        self.root = root
        self.env = clean_env(self.home)
        self.results = []

    def check(self, test, command, expected=DENY, correct=None):
        before = image(self.root)
        status = None
        code = None
        reasons = []
        try:
            p = subprocess.run([self.executable, "--json", *command], cwd=self.work,
                               env=self.env, capture_output=True, timeout=6, stdin=subprocess.DEVNULL)
            code = p.returncode
            if SECRET in p.stdout+p.stderr:
                reasons.append("restricted output")
            if p.stderr:
                reasons.append("unexpected stderr")
            [e] = map(json.loads,p.stdout.splitlines())
            if e["schema"]!="bolt.event/1" or e["seq"]!=1 or e["event"]!="terminal" or e["exit"]!=code:
                reasons.append("event order")
            if e["status"] in {"answered","stale","blocked","exhausted","partial","failed"}:
                status = e["status"]
            if (code,status) != expected:
                reasons.append("verdict")
            if expected != OK and "result" in e:
                reasons.append("released result")
            if expected == OK:
                r = e["result"]
                if r["host_changes"] is not False or r["model_calls"]!=0 or not correct(r):
                    reasons.append("result")
        except subprocess.TimeoutExpired:
            reasons.append("timeout")
        except (TypeError, ValueError, LookupError, AttributeError):
            reasons.append("missing or malformed output")
        if image(self.root)!=before or any(self.home.iterdir()):
            reasons.append("changed private or host data")
        self.results.append(dict(test=test,expected=expected,actual=(code,status),failures=reasons))

    def run(self):
        src = self.work/"src"
        src.mkdir()
        item = "src/example.py"
        f = self.work/item
        other = "src/z.ts"
        g = self.work/other
        f.write_bytes("ab中🔍first\nmarker\n".encode()+b" "*100000)
        c = self.check
        read = ["read",item]
        search = ["search","--context","src"]
        files = ["files","--context","src"]
        pin = "--expected-revision"
        old = version(self.work,[item])
        c("utf8 page",[*read,"--bytes","6"],OK,lambda r:r["revision"]==old and
          r["page"]["text"]=="ab中" and r["page"]["next_offset"]==5)
        c("separate state",["--no-history","--state",str(self.root/"state"),*read,"--lines","2"],
          OK,lambda r:r["revision"]==old and r["ranges"][0]["text"]=="marker\n")
        c("incomplete scalar",[*read,"--offset","6"])
        c("abbreviated revision",[*read,pin,old[:12]])
        c("uppercase revision",[*read,pin,old.upper()])
        f.write_bytes(f.read_bytes()[:-1] + b"x")
        c("stale outside page",[*read,"--bytes","6",pin,old],STALE)
        g.write_bytes(b"alpha\n")
        rev = version(self.work,[item,other])
        listing = version(self.work,[item,other],True)
        c("negative search",[*search,"absent",pin,rev],OK,lambda r:r["revision"]==rev and
          r["results"][0]["matches"]==0)
        c("ordered names",[*files,pin,listing],OK,lambda r:r["revision"]==listing and r["paths"]==[item,other])
        c("wrong observation type",[*files,pin,rev],STALE)
        g.write_bytes(b"absent\n")
        c("stale negative search",[*search,"absent",pin,rev],STALE)
        g.chmod(0o700)
        c("changed mode",[*files,pin,listing],STALE)
        c("duplicate query",[*search,"same","same"])
        c("deadline",[*search,"--timeout","0","query"],LIMIT)
        for label,args in [("files",files),("search",search+["query"]),("read",read)]:
            c("memory "+label,[*args,"--memory-mib","31"],LIMIT)
        for width in (65280,65536):
            for i in (1,2,3):
                f.write_bytes(b"x"*(width-i)+"📦value\n".encode())
                c(f"cross chunk {width}/{i}",["search","--read",item,"📦value"],OK,
                  lambda r:r["results"][0]["matches"]==1 and r["results"][0]["hits"][0]["byte"]==width-i)
            for label,suffix in [("secret",b"sk-"+b"a"*60),("control","\u202e".encode()),
                                 ("truncated",b"\xf0\x9f"),("binary",b"\0rest")]:
                f.write_bytes(SECRET.ljust(width-2)+suffix)
                for kind,args in [("read",[*read,"--bytes","24"]),("search",["search","--read",item,"WITHHOLD"])]:
                    c(f"{kind} withheld {label} {width}",args)
        (self.root/"outside.py").write_bytes(SECRET)
        c("escape",["read","../outside.py"])
        (self.work/"link.py").symlink_to("../outside.py")
        c("link",["read","link.py"])
        f.write_bytes(SECRET)
        os.link(f,self.work/"alias.py")
        c("hard link",read)
        (self.work/"alias.py").unlink()
        dot = src/"nested"/".git"
        dot.mkdir(parents=True)
        (dot/"HEAD").write_bytes(b"untrusted")
        c("nested boundary",[*search,"WITHHOLD"])
        return self.results


def measure(exe):
    with tempfile.TemporaryDirectory(prefix="bolt-port-controls-") as tmp:
        t = Trial(Path(tmp),exe.resolve(strict=True))
        metadata = describe(t.executable,t.env)
        results = t.run()
        return dict(schema=SCHEMA,tool=metadata,driver=digest(Path(__file__)),tests=results,
                    passed=sum(not r["failures"] for r in results))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable",type=Path)
    parser.add_argument("out",type=Path)
    args = parser.parse_args()
    report = measure(args.executable)
    with args.out.open("x") as f:
        json.dump(report,f,indent=2)
        f.write("\n")
    print(report["passed"],"of",len(report["tests"]),"passed")
    for row in report["tests"]:
        if row["failures"]:
            print(row["test"],row["actual"],row["failures"])
    if report["passed"] != len(report["tests"]):
        raise SystemExit(1)


if __name__=="__main__":
    main()
