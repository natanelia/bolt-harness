#!/usr/bin/env python3
"""Paired whole-command bulk page and literal scans with independent expected bytes."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import tempfile
import time

try:
    import resource
except ImportError:
    resource = None

from compare import distribution, environment, require, sha
from search_fixtures import clean_env

SEED = 58031
PAGE = 12288
MIB = 1024*1024


def setup(root, mib):
    lines = {
        "python": "    total = price + delivery - voucher  # keep shipping\n",
        "typescript": "export const total = (x: number) => x + 12.5; // quote\n",
        "mixed": "    label_that_crosses_a_word_boundary = '徒歩 café 📦' # abc\n",
        "identifier": "a"*613+" \n",
    }
    cases = {}
    for key,line in lines.items():
        path = root/(key + (".ts" if key=="typescript" else ".py"))
        chunk = line.encode()
        data = chunk * (mib*MIB//len(chunk)) + b"# target_quote\n"
        path.write_bytes(data)
        if key=="typescript":
            n = len(data)-len(b"# target_quote\n")+2
            expected = [dict(query="target_quote",matches=1,truncated=False,
                             hits=[dict(path=path.name,byte=n,line=data[:n].count(b"\n")+1,excerpt="target_quote")]),
                        dict(query="no_such_rate",matches=0,hits=[],truncated=False)]
            args = ["search","target_quote","no_such_rate","--read",path.name]
        else:
            expected = data[:PAGE].decode("utf-8","ignore")
            args = ["read",path.name,"--bytes",str(PAGE)]
        cases[key] = (args,expected,path,len(data))
    return cases


def add_mixed_inputs(cases, root, mib):
    # Include an actual code mix and a deliberate worst case for the
    # required-character prefilter. Fixtures contain no real project data.
    folder = Path(__file__).resolve().parent
    sources = ["bench_history.py", "compare.py", "check_groups.py",
               "pilot/analysis.py", "pilot/plan.py", "pilot/outcomes.py"]
    scripts = b"\n".join((folder / path).read_bytes() for path in sources)
    for key, unit in [
        ("python_tools", scripts),
        ("punctuation", b'    "test_result": [{"x-y": "foo", "name": "A = B : C"}],\n'),
        ("dense", b"const join_key: string = prefix + zipped_width - context; // xk\n"),
    ]:
        path = root / (key + (".ts" if key == "dense" else ".py"))
        data = unit * max(1, mib*MIB // len(unit))
        path.write_bytes(data)
        cases[key] = (["read", path.name, "--bytes", str(PAGE)],
                      data[:PAGE].decode("utf-8", "ignore"), path, len(data))


UNICODE = {
    "cjk": "    label = '注文金額と従来の配送料を表示します。'  # 購入者情報\n",
    "arabic": "    message = 'تكلفة الشحن قبل تطبيق القسيمة'  # حساب القيمة\n",
    "symbols": "    # € + £ + © · x ≤ y ≠ z … 43 °C — délai moyen\n",
    "sparse": "    # — " + "ordinary ASCII context " * 120 + "\n",
}


# These accepted examples resemble sensitive markers. Include exceptional
# and dense text so the fallback is costed whenever the default changes.
NEAR_MARKERS = {
    "fragments": "    return _tokenize(name) + _seconds_ago + _patch_set\n",
    "repeated": "sswo" * 32 + "\n",
    "lookalikes": "    # key = api_keycode + config.pi_key * client_seconder\n",
    "prefixes": "    # -----BEGIN PUBLIC DATA-----    api_keys    set-color\n",
}


def add_lines(cases, root, mib, lines):
    for name, line in lines.items():
        unit = line.encode()
        path = root/(name+".py")
        data = unit * (mib*MIB//len(unit))
        path.write_bytes(data)
        cases[name] = (["read", path.name, "--bytes", str(PAGE)],
                       data[:PAGE].decode("utf-8", "ignore"), path, len(data))


def child_counters():
    # No concurrent children in this driver. Only counters that accumulate
    # across waited-for children can be attributed by subtraction. In
    # particular, the inherited high-water mark is not a process RSS sample.
    if resource is None:
        return {}
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return dict(cpu_us=round((usage.ru_utime + usage.ru_stime) * 1_000_000),
                voluntary=usage.ru_nvcsw, preemptions=usage.ru_nivcsw,
                minor_faults=usage.ru_minflt, major_faults=usage.ru_majflt)


def run(exe, home, task):
    args,expected,path,length=task
    cmd=[exe,"--no-history","--json","--state",home/"unused",*args]
    env=clean_env(home)
    before=child_counters()
    start=time.monotonic_ns()
    res=subprocess.run(cmd,cwd=path.parent,env=env,capture_output=True,timeout=40)
    elapsed=time.monotonic_ns()-start
    counters={k:v-before[k] for k,v in child_counters().items()}
    rows=list(map(json.loads,res.stdout.splitlines()))
    require(res.returncode==0 and not res.stderr and rows[-1]["event"]=="terminal" and
            sum(r["event"]=="terminal" for r in rows)==1 and rows[-1]["status"]=="answered",
            "Incomplete investigation")
    data=rows[-1]["result"]
    require(data["files"]==1 and data["bytes"]==length and data["view"]=="live, rechecked" and
            not data["host_changes"] and data["model_calls"]==0 and not data["omitted"],"Different scope")
    if isinstance(expected,list):
        require(data["results"]==expected,"Different match, byte offset or line")
    else:
        require(data["page"]==dict(path=path.name,offset=0,line=1,next_offset=len(expected.encode()),
                                   more=True,text=expected),"Different page")
    row=dict(wall_ns=elapsed,observed_us=data.pop("observed_us"),recheck_us=data.pop("recheck_us"))
    if counters:
        row["child"]=counters
    return row,hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("control",type=Path)
    parser.add_argument("candidate",type=Path)
    parser.add_argument("--mib",type=int,default=4)
    parser.add_argument("--cycles",type=int,default=100)
    parser.add_argument("--mixed-inputs",action="store_true", help="Include local study code and punctuation-rich controls")
    parser.add_argument("--unicode-inputs",action="store_true",help="Add CJK, Arabic, symbol-heavy and sparse UTF-8 pages")
    parser.add_argument("--marker-inputs",action="store_true",help="Add frequent near matches of protected literals")
    parser.add_argument("--case",action="append",choices=("python","typescript","mixed","identifier",
                        "python_tools","punctuation","dense",*UNICODE,*NEAR_MARKERS),help="Time one case. Repeat to select several.")
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    require(1<=args.mib<=32 and 1<=args.cycles<=1000,"Choose 1–32 MiB and 1–1000 cycles")
    os.umask(0o077)
    arms={label:path.resolve(strict=True) for label,path in (("control",args.control),("candidate",args.candidate))}
    rng=random.Random(SEED)
    with tempfile.TemporaryDirectory(prefix="bolt-pages-") as d,args.out.open("x") as log:
        home=Path(d)
        root=home/"work"
        root.mkdir()
        cases=setup(root,args.mib)
        if args.unicode_inputs or (args.case and set(args.case).intersection(UNICODE)):
            add_lines(cases,root,args.mib,UNICODE)
        if args.marker_inputs or (args.case and set(args.case).intersection(NEAR_MARKERS)):
            add_lines(cases,root,args.mib,NEAR_MARKERS)
        if args.mixed_inputs or (args.case and set(args.case) - cases.keys()):
            add_mixed_inputs(cases,root,args.mib)
        if args.case:
            cases = {k: cases[k] for k in args.case}
        def record(**data):
            print(json.dumps(data,separators=(",",":")),file=log,flush=True)
        def inputs():
            return {k:dict(file=t[2].name,bytes=t[3],sha256=sha(t[2]),args=t[0]) for k,t in cases.items()}
        inventory=inputs()
        record(schema="bolt.bulk/1",start=environment(),architecture=platform.machine(),kernel=platform.release(),
               inputs=inventory,seed=SEED,cycles=args.cycles,script=sha(Path(__file__)),
               affinity=sorted(os.sched_getaffinity(0)) if hasattr(os,"sched_getaffinity") else None,
               counters="waited child deltas" if resource else "unavailable",
               binaries={k:sha(p) for k,p in arms.items()},
               scope="Warm OS cache, one warmup per arm. Generated or repeated local fixture files, fresh process to exit. "
                     "Time includes both complete source passes, rendering and pipe reads.")
        identity={}
        results={k:{a:[] for a in arms} for k in cases}
        for i in range(args.cycles+1):
            names=list(cases)
            rng.shuffle(names)
            for key in names:
                order=list(arms)
                rng.shuffle(order)
                for arm in order:
                    row,signature=run(arms[arm],home,cases[key])
                    require(signature==identity.setdefault(key,signature),"Results or revisions differ")
                    record(trial=i,case=key,arm=arm,**row)
                    if i:
                        results[key][arm].append(row["wall_ns"])
            if i and i%25==0:
                print("Completed",i,"paired cycles",flush=True)
        require(inventory==inputs() and not (home/"unused").exists(),"Source or persistent state changed")
        summary={}
        for key,armsamples in results.items():
            counts={a:distribution(nums) for a,nums in armsamples.items()}
            counts["candidate_faster"]=sum(v<u for v,u in zip(armsamples["candidate"],armsamples["control"],strict=True))
            summary[key]=counts
            print(key,counts,flush=True)
        record(summary=summary,results=identity,end=environment())


if __name__=="__main__":
    main()
