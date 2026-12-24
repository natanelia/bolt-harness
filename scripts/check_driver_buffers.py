#!/usr/bin/env python3
"""Compare the two benchmark drivers' executable digests in fresh Python processes on Linux."""
import argparse
import json
from pathlib import Path
import platform
import resource
import shutil
import subprocess
import sys
import tracemalloc

from compare import require, sha
from compare_files import fingerprint


def worker(path, method):
    tracemalloc.start()
    value = sha(path) if method=="whole" else fingerprint(path,True)["sha256"]
    _,peak = tracemalloc.get_traced_memory()
    print(json.dumps(dict(method=method,sha256=value,peak_python_bytes=peak,
                          peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex",type=Path,default=shutil.which("codex"))
    parser.add_argument("--worker",choices=["whole","stream"],help=argparse.SUPPRESS)
    parser.add_argument("--out",type=Path)
    args = parser.parse_args()
    require(platform.system()=="Linux" and args.codex,"Use a local Linux Codex executable")
    path = args.codex.resolve(strict=True)
    size = path.stat().st_size
    require(path.is_file() and 0<size<=384*1024*1024,"Outside the size range of this memory probe")
    if args.worker:
        return worker(path,args.worker)
    require(args.out,"Supply a new report path with --out")
    probe = Path(__file__).resolve()
    rows = []
    for method in ["whole","stream","stream","whole"]:
        output = subprocess.check_output([sys.executable,"-EsB",probe,"--worker",method,"--codex",path],
                                         timeout=30,stdin=subprocess.DEVNULL)
        rows.append(json.loads(output))
    require(len({r["sha256"] for r in rows})==1,"The compared bytes differ")
    report = dict(schema="bolt.driver-buffers/1",script=sha(probe),python=platform.python_version(),
                  linux=platform.release(),file_bytes=size,runs=rows)
    with args.out.open("x",encoding="utf-8") as f:
        f.write(json.dumps(report,indent=2,sort_keys=True)+"\n")
    for r in rows:
        print(r["method"],r["peak_python_bytes"],"traced bytes",r["peak_rss_kib"],"KiB maximum RSS")


if __name__=="__main__":
    main()
