#!/usr/bin/env python3
"""Short Linux file benchmark using only the Bolt executable and Python."""
import argparse
import os
from pathlib import Path
import signal
import tempfile
import time

from bench_queries import bolt, oracle
from compare import distribution
from compare_codex import LABEL, PROGRAMS, expected, run_arm
from search_fixtures import NAMES, environment, header, inputs, record, require, sha, tree


def alarm(_signum, _frame):
    raise TimeoutError("Bolt stopped responding on the local fixture.")


def run(exe, root, log, count):
    started = time.monotonic()
    work = {name:inputs(root,name) for name in NAMES}
    single = expected(work["search"][1],"single")
    group = oracle(work["search"][1])
    before = tree(root)
    meta = header("local-tools",work,[*PROGRAMS,Path(__file__),Path(__file__).with_name("bench_queries.py")])
    meta.update(trials=count,executable=sha(exe),inference=False,guest=False,clients=[])
    record(log,meta)
    print("Bolt only · synthetic files · no external client or model",flush=True)
    print(f"{'Operation':31}  {'Tool p50':>11}  {'Process p50':>13}  {'Sampled PSS':>13}",flush=True)
    for name in ("search","grouped","reads","large"):
        tool,process,pss=[],[],[]
        for i in range(count+1):
            signal.alarm(12)
            try:
                if name=="grouped":
                    with tempfile.TemporaryDirectory(dir=root) as folder:
                        row=bolt(exe,Path(folder),work["search"][0],True,group)
                else:
                    row=run_arm(None,dict(bolt=exe,codex=None),root,name,"bolt",work[name],single)
            finally:
                signal.alarm(0)
            require(row["match"] and row["decisions"]==2 and row["requests"]==1,
                    "Local check failed or required another decision")
            record(log,dict(case=name,trial=i,**row))
            if i:
                tool.append(row["wall_ns"])
                process.append(row["process_ns"])
                pss.append(row["pss_kib"])
        label=LABEL.get(name,"Four queries with citations")
        ram=distribution(pss)
        memory=f"{ram['p50']/1024:.2f} MiB" if ram else "unavailable"
        print(f"{label:31}  {distribution(tool)['p50']/1e6:8.3f} ms  "
              f"{distribution(process)['p50']/1e6:10.3f} ms  {memory:>13}",flush=True)
    require(tree(root)==before and sha(exe)==meta["executable"],"Fixture or executable changed")
    record(log,dict(end=environment()))
    print(f"Completed {count} cycles in {time.monotonic()-started:.2f} s. One warm-up per workload excluded.")
    print("Tool times start after source selection. Process times include startup and delivery.")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary",type=Path)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--cycles",type=int,default=3)
    args=parser.parse_args()
    require(1<=args.cycles<=1000,"Choose 1 to 1000 cycles")
    os.umask(0o077)
    signal.signal(signal.SIGALRM,alarm)
    with tempfile.TemporaryDirectory(prefix="bolt-local-") as root,args.out.open("x",encoding="utf-8") as log:
        run(args.binary.resolve(strict=True),Path(root),log,args.cycles)


if __name__=="__main__":
    main()
