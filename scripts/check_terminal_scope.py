#!/usr/bin/env python3
"""Compare a chat directory request with the same explicit startup grant offline."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time

from check_chat import terminal, receive, PLAIN
from compare import require, sha


def submit(fd, line):
    os.write(fd, line.encode() + b"\r")
    return receive(fd, PLAIN)


def exercise(exe, root, grant, path, startup):
    args = ["chat", "-p", "--state", root/"state"]
    if startup:
        args += ["--"+grant, path]
    with terminal(exe, root, args) as (_, fd, _):
        screen = receive(fd, PLAIN)
        began = time.monotonic_ns()
        if not startup:
            screen = submit(fd, "/"+grant+" "+path)
        match = submit(fd, "/find add_fee")
        elapsed = (time.monotonic_ns()-began)//1000
        detail = submit(fd, "/view "+path+"/pricing.py")
        attempt = submit(fd, "/view outside.py")
        invalid = submit(fd, "/context ../outside")
        after = submit(fd, "/show")
        os.write(fd, b"/exit\r")
    role = (b"read tree" if grant=="context" else b"edit tree")
    selected = role in screen and role in after and path.encode() in after
    observed = re.search(rb"Local .+? ([0-9a-f]{12}) ", match)
    require(b"withheld_sentinel" not in match + detail + attempt and b"path" in invalid.lower(),
            "Unexpected scope expansion or path acceptance")
    return dict(selected=selected, first_lookup_us=elapsed,
                revision_preview=observed[1].decode() if observed else None,
                found=(path+"/pricing.py:1").encode() in match and b"1 matches" in match,
                viewed=b"def add_fee" in detail, outside_withheld=True,
                invalid_path_refused=True, transcript_hash=hashlib.sha256(match).hexdigest())


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("binary",type=Path)
    p.add_argument("--control",type=Path,help="Earlier executable expected to reject slash directory grants")
    p.add_argument("--out",type=Path)
    args=p.parse_args()
    arms={"candidate":args.binary.resolve(strict=True)}
    if args.control:
        arms["control"]=args.control.resolve(strict=True)
    report=dict(schema="bolt.terminal-scope/1",script=sha(Path(__file__)),inference=False,
                binaries={k:sha(v) for k,v in arms.items()},cases=[])
    with tempfile.TemporaryDirectory(prefix="bolt-dir-") as tmp:
        root=Path(tmp)
        work=root/"project"
        paths=["src","lib/sub folder"]
        for name in paths:
            folder=work/name
            folder.mkdir(parents=True)
            (folder/"pricing.py").write_text("def add_fee(): return 7\n")
        (work/"outside.py").write_text("def add_fee(): return 'withheld_sentinel'\n")
        before={f:sha(f) for f in work.rglob("*") if f.is_file()}
        for name in paths:
            for grant in ["context","scope"]:
                for arm,exe in arms.items():
                    base=exercise(exe,root,grant,name,True)
                    actual=exercise(exe,root,grant,name,False)
                    require(base["selected"] and base["found"] and base["viewed"] and
                            base["revision_preview"], "Startup path must work")
                    if arm=="candidate":
                        for field in ("selected","found","viewed","revision_preview","transcript_hash"):
                            require(actual[field]==base[field], f"{name} {grant} differs on {field}")
                    else:
                        require(not actual["selected"] and not actual["found"] and not actual["viewed"],
                                "The requested earlier failing control did not reproduce the error")
                    report["cases"].append(dict(grant=grant,path=name,arm=arm,startup=base,interactive=actual))
        require(before=={f:sha(f) for f in work.rglob("*") if f.is_file()} and
                not (root/"state").exists(), "The local lookup wrote source or history")
    if args.out:
        with args.out.open("x") as out:
            json.dump(report,out,indent=2)
            out.write("\n")
    print("Matched all four interactive requests to startup grants" + (" and reproduced four failures in the control" if args.control else ""))


if __name__=="__main__":
    main()
