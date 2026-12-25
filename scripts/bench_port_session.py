#!/usr/bin/env python3
"""Time session repair, regrading, review and export with an independent byte oracle.

Use only synthetic TypeScript text. The client supplies complete JSON decisions
in advance. No model inference, repository code or human review is simulated.
"""
import argparse
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import platform
import random
import re
import statistics
import struct
import subprocess
import tempfile
import time

from bench_ports import ARMS, LAUNCH, MEASURES, percentile
import bench_tree as tree
from measure_cli import change, fixture, require
from search_fixtures import clean_env, describe, environment, record

DRIVER = Path(__file__).resolve()
SCHEMA = "bolt.port-session/1"
SEED = 572911
CASES = ("one", "one_reread", "context", "context_reread", "check", "review", "export")
ORIGINAL = b'export const ink = "Grey";\nexport const mark = 42;\n'
PATCH = (b'--- a/label.ts\n+++ b/label.ts\n@@ -1,2 +1,2 @@\n'
         b'-export const ink = "Grey";\n+export const ink = "Gray";\n export const mark = 42;\n')


def compact(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()


def digest(domain, *parts):
    h = hashlib.sha256()
    for part in (domain, *parts):
        h.update(struct.pack("<Q", len(part)))
        h.update(part)
    return h.hexdigest()


def file_record(name, data, writable):
    content = digest(b"bolt.file/1", data)
    revision = digest(b"bolt.working/1", name.encode(), b"file", struct.pack(">I", 0o600), content.encode())
    return [dict(present=True, path=name, bytes=len(data), mode=0o600,
                 content=content, revision=revision), writable]


def support(index):
    return b"".join(f"export const value{k:03} = (x: number) => x + {k:03} + {10+index}.5;\n".encode()
                    for k in range(112))


@lru_cache(maxsize=2)
def oracle(context):
    rows = [file_record(f"support/module{i:02}.ts", support(i), False)
            for i in range(60 if context else 0)]
    versions, observed = [], []
    for color in (b"Grey", b"Red", b"Gray"):
        data = ORIGINAL.replace(b"Grey", color)
        files = [file_record("label.ts", data, True)] + rows
        versions.append(digest(b"bolt.project/1", compact(files)))
        checks = [dict(id=i, kind="return", value=data.count(q), after=[])
                  for i, q in enumerate([b"Grey", b"Gray", b"mark = 42"])]
        observed.append(digest(b"bolt.observations/1", compact(dict(error=None, line=None, rows=checks))))
    return dict(revisions=versions, observations=observed, patch=digest(b"bolt.patch/1", compact(PATCH.decode())))


def setup(root):
    projects = root/"inputs"
    projects.mkdir()
    for context, name in ((False, "one"), (True, "context")):
        p = projects/name
        require(fixture(p, context=context)==ORIGINAL, "Unexpected fixture source")
        if context:
            for i in range(60):
                require((p/f"support/module{i:02}.ts").read_bytes() == support(i), "Unexpected context")
        for f in p.rglob("*"):
            if f.is_file():
                f.chmod(0o600)
    (projects/"candidate.patch").write_bytes(PATCH)
    return projects


def plan(name, task, projects, out):
    common = ["--file", "label.ts", "--contract", "checks.json"]
    if name == "check":
        return ["check", *common, "--patch", projects/"candidate.patch",
                "--expected-revision", oracle(False)["revisions"][-1]], b""
    if name == "review":
        return ["review", task], b""
    if name == "export":
        return ["export", task, "--out", out], b""
    if name.startswith("context"):
        common += ["--context", "support"]
    inspect = dict(op="inspect", path="label.ts")
    decisions = [inspect, change("r0", "s1", "Grey", "Red")]
    if name.endswith("reread"):
        decisions.append(inspect)
    decisions.append(change("r1", "s2", "Red", "Gray"))
    return ["fix", "Use Gray", "--provider", "session", *common], b"".join(compact(a)+b"\n" for a in decisions)


def grade(name, raw, task, out):
    events = [json.loads(line) for line in raw.splitlines()]
    require(len(events) and all(row["schema"]=="bolt.event/1" and row["seq"]==i and
            (row["event"]=="terminal") == (i==len(events)) for i,row in enumerate(events,1)),
            "event sequence")
    end = events[-1]
    expected = oracle(name.startswith("context"))
    base, failed, candidate = expected["revisions"]
    before, wrong, correct = expected["observations"]
    require(end["exit"]==0 and re.fullmatch(r"[a-f0-9]{32}",end["task"]), "task or exit")
    if name in ("review","export"):
        require(end["task"] == task, "different stored task")
    if name == "export":
        result = end["result"]
        require(end["status"]=="answered" and result["verified"] and result["host_changes"] is False and
                (out/"change.patch").read_bytes()==PATCH, "different export")
        return {"publication":"inert","task":task}
    r = end["receipt"]
    require(r["schema"]=="bolt.receipt/1" and end["status"]==r["status"]=="verified" and
            r["task"]==end["task"] and r["exit"]==0 and r["host_changes"] is False and
            not r["unresolved_effects"] and r["base"]==base and r["candidate"]==candidate and
            r["patch_digest"]==expected["patch"] and r["patch_bytes"]==len(PATCH), "receipt or patch")
    names = ["label.ts"]
    if name.startswith("context"):
        names += [f"support/module{i:02}.ts" for i in range(60)]
    require([p["path"] for p in r["scope"]]==names and
            all(p["editable"]==(p["path"]=="label.ts") for p in r["scope"]), "scope")
    usage = r["usage"]
    check = name=="check"
    decisions = 0 if check else 4 if name.endswith("reread") else 3
    require(usage["decisions"]==decisions and usage["checks"]==(2 if check else 3)
            and usage["edits"]==(1 if check else 2) and
            usage["guest_attempts"]==usage["codex_invocations"]==usage.get("provider_attempts",0)==0,
            "different work")
    def observe(row):
        require(row["skips"]==0 and row["total"]==3, "missing assertion")
        return row["revision"], row["observed_digest"], row["passed"], row["failures"]
    a,b = (base,before,3,[]),(candidate,correct,3,[])
    require(observe(r["before"])==a and observe(r["after"])==b, "final assertions")
    patch = "".join(e["part"] for e in events if e["event"]=="patch").encode()
    if patch or name=="review":
        require(patch==PATCH, "different patch bytes")
    if name!="review":
        grades = [observe(e["data"]) for e in events if e.get("operation")=="evidence"]
        require(grades == ([a,b] if check else [a,(failed,wrong,2,["new"]),b]), "intermediate evidence")
    require(0 <= r["first_eligible_us"] <= r["elapsed_us"], "controller timing")
    return dict(task=end["task"], elapsed_us=r["elapsed_us"], eligible_us=r["first_eligible_us"],
                decisions=decisions, checks=usage["checks"], edits=usage["edits"], candidate=candidate,
                patch=r["patch_digest"], evidence=[before,correct] if check else [before,wrong,correct])


def run(launcher, exe, projects, env, state, name, task=None):
    target = state/"bundle"
    args, body = plan(name,task,projects,target)
    project = projects/("context" if name.startswith("context") else "one")
    cmd = [launcher,exe,"--state",state/"store","--json",*args]
    started = time.monotonic_ns()
    try:
        p = subprocess.run(cmd,cwd=project,env=env,input=body,capture_output=True,timeout=25)
    except subprocess.TimeoutExpired:
        return dict(exit=None,counts=None,passed=False,failure="timeout")
    watch = time.monotonic_ns()-started
    counters = result = None
    failure = "missing counters"
    try:
        metrics = json.loads(p.stderr)
        require(valid(metrics),failure)
        counters = metrics
        failure = "command"
        require(p.returncode==0, failure)
        failure = "invalid output"
        result = grade(name,p.stdout,task,target)
        failure = None
    except ValueError as e:
        if type(e) is ValueError and str(e) in ERRORS:
            failure = str(e)
    except (TypeError, KeyError, IndexError, OSError):
        pass
    return dict(exit=p.returncode,counts=counters,passed=failure is None,failure=failure,
                outcome=result, watch_ns=watch,input_bytes=len(body),output_bytes=len(p.stdout))


ERRORS = {"missing counters","command","timeout","invalid output","event sequence","task or exit",
          "different stored task","different export","receipt or patch","scope","different work",
          "missing assertion","final assertions","different patch bytes","intermediate evidence","controller timing"}


def valid(m):
    return (isinstance(m,dict) and set(m)==set(MEASURES) and
            all(type(x) is int and x>=0 for x in m.values()) and min(m["wall_ns"],m["maxrss_kib"])>0)


def sequence(count):
    rng = random.Random(SEED)
    first = {case:rng.randrange(2) for case in CASES}
    for i in range(count+1):
        # Regrade and export read the successful one-file journal for this
        # exact arm and pair, so both run only after that repair.
        order = rng.sample(CASES[:-2],5) + rng.sample(CASES[-2:],2)
        for name in order:
            for arm in ARMS if (i+first[name])%2 else ARMS[::-1]:
                yield i,name,arm


def spec():
    return dict(one=oracle(False), context=oracle(True), patch_bytes=len(PATCH),
                cases=list(CASES), session=True, generation=False, review="CLI only")


def measure(args):
    tools = {a:getattr(args,a).resolve(strict=True) for a in ARMS}
    with tempfile.TemporaryDirectory(prefix="bh.session.",dir=args.work) as tmp, args.out.open("x") as out:
        root = Path(tmp).resolve()
        home, launcher = root/"home",root/"wait"
        home.mkdir()
        env = clean_env(home)
        subprocess.run(["g++","-std=c++23","-O2",LAUNCH,"-o",launcher],check=True,timeout=60)
        ids = {a:dict(describe(p,env),bytes=p.stat().st_size,revision=getattr(args,a+"_revision"))
               for a,p in tools.items()}
        projects = setup(root)
        original = tree.fingerprint(projects)
        cpu = next(x.split(":",1)[1].strip() for x in Path("/proc/cpuinfo").read_text().splitlines()
                   if x.startswith("model name"))
        meta = dict(schema=SCHEMA,seed=SEED,samples=args.samples,started_ns=time.time_ns(),
                    machine=platform.machine(),system=platform.system(),kernel=platform.release(),cpu=cpu,
                    quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
                    driver=tree.digest(DRIVER),fixture=tree.digest(DRIVER.with_name("measure_cli.py")),
                    launcher=tree.digest(LAUNCH),tools=ids,inputs=original,expected=spec(),
                    storage=args.storage,environment=environment())
        record(out,meta)
        order = iter(sequence(args.samples))
        for i in range(args.samples+1):
            tasks = {}
            with tempfile.TemporaryDirectory(prefix="pair.",dir=root) as scratch:
                for _ in range(len(CASES)*2):
                    pair,name,arm = next(order)
                    assert pair==i
                    reused = name in ("review","export")
                    state = Path(scratch)/f"{arm}-{'one' if reused else name}"
                    if not reused:
                        state.mkdir(mode=0o700)
                    if reused and not tasks.get(arm):
                        row = dict(exit=None,counts=None,passed=False,failure="missing prerequisite")
                    else:
                        row = run(launcher,tools[arm],projects,env,state,name,tasks.get(arm))
                    if name=="one" and row["passed"]:
                        tasks[arm] = row["outcome"]["task"]
                    if not i and not row["passed"]:
                        print("Warm-up failed",name,arm,row["exit"],row["failure"],flush=True)
                    record(out,dict(pair=i,workload=name,arm=arm,**row))
            if i and i%10==0:
                print("Measured",i,"pairs per condition",flush=True)
        unchanged = (tree.fingerprint(projects)==original and not any(home.iterdir()) and
                     all(tree.digest(p)==ids[a]["sha256"] for a,p in tools.items()))
        record(out,dict(unchanged=unchanged,finished_ns=time.time_ns(),environment=environment()))


def audit(path):
    h,*rows,tail = map(json.loads,path.read_bytes().splitlines())
    n = h["samples"]
    require(h["schema"]==SCHEMA and h["system"]=="Linux" and h["seed"]==SEED and
            type(n) is int and 1<=n<=1000 and h["expected"]==spec() and
            0<h["started_ns"]<tail["finished_ns"] and tail["unchanged"] is True and
            h["storage"] in ("ram","filesystem") and
            all(re.fullmatch("[a-f0-9]{64}",h[k]) for k in ("driver","fixture","launcher","inputs")) and
            set(h["tools"])==set(ARMS) and h["tools"]["rust"]["sha256"]!=h["tools"]["clever"]["sha256"] and
            all(re.fullmatch("[a-f0-9]{40}",d["revision"]) and re.fullmatch("[a-f0-9]{64}",d["sha256"])
                and d["bytes"]>0 and d["version"].startswith("bh ") for d in h["tools"].values()),
            "Inconsistent provenance, inputs, executables or trial boundary")
    require([(r["pair"],r["workload"],r["arm"]) for r in rows]==list(sequence(n)),
            "Missing or reordered session measurements")
    tasks = {}
    seen = set()
    for row in rows:
        key = (row["pair"],row["arm"])
        name = row["workload"]
        require(type(row["passed"]) is bool and row["passed"]==(row["failure"] is None) and
                row["failure"] in ERRORS | {None,"missing prerequisite"} and
                (row["counts"] is None or valid(row["counts"])),"Inconsistent sample")
        if not row["passed"]:
            continue
        require(type(row["exit"]) is int and row["exit"]==0 and valid(row["counts"]) and
                row["watch_ns"]>=row["counts"]["wall_ns"]>0 and row["output_bytes"]>0 and
                row["input_bytes"]==len(plan(name,"unused",Path("."),Path("."))[1]),"Invalid timing")
        outcome = row["outcome"]
        task = outcome["task"]
        require(re.fullmatch("[a-f0-9]{32}",task),"Missing task")
        if name in ("review","export"):
            require(tasks.get(key)==task,"Wrong reviewed or exported task")
        else:
            require(task not in seen,"Repeated task")
            seen.add(task)
            if name=="one":
                tasks[key] = task
        if name=="export":
            require(outcome["publication"]=="inert","Unexpected publication")
            continue
        expected = oracle(name.startswith("context"))
        require(outcome["candidate"]==expected["revisions"][-1] and
                outcome["patch"]==expected["patch"] and
                outcome["evidence"]==expected["observations"][::2 if name=="check" else 1] and
                outcome["decisions"]==(0 if name=="check" else 4 if name.endswith("reread") else 3) and
                outcome["checks"]==(2 if name=="check" else 3) and
                outcome["edits"]==(1 if name=="check" else 2) and
                0<=outcome["eligible_us"]<=outcome["elapsed_us"],"Wrong scope, evidence or work")
    return h,rows


def summary(rows):
    values = {}
    for name in CASES:
        group = [r for r in rows if r["workload"]==name]
        entry = dict(pairs=len(group)//2-1,failures=sum(not r["passed"] for r in group))
        values[name] = entry
        if entry["failures"]:
            continue
        for arm in ARMS:
            runs = [r for r in group if r["arm"]==arm and r["pair"]>0]
            counters = {key:[r["counts"][key] for r in runs] for key in MEASURES}
            counters["output_bytes"] = [r["output_bytes"] for r in runs]
            if name not in ("export","review"):
                counters["eligible_us"] = [r["outcome"]["eligible_us"] for r in runs]
            entry[arm] = {k:dict(median=statistics.median(v),p95=percentile(v,95)) for k,v in counters.items()}
    return values


def show(path):
    h,rows = audit(path)
    print(h["machine"],h["storage"],h["samples"],"warm pairs per condition. p50 / p95 ms, median peak KiB.")
    stats = summary(rows)
    for name,entry in stats.items():
        if entry["failures"]:
            print(name,"excluded",entry["failures"],"failures")
            continue
        print(name,*[f"{a} {entry[a]['wall_ns']['median']/1e6:.3f} / "
                     f"{entry[a]['wall_ns']['p95']/1e6:.3f} ms, {entry[a]['maxrss_kib']['median']:.0f}"
                     for a in ARMS])
    require(all(not s["failures"] for s in stats.values()),"Not all samples eligible")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for arm in ARMS:
        ap.add_argument("--"+arm,type=Path)
        ap.add_argument("--"+arm+"-revision")
    ap.add_argument("--samples",type=int,default=100)
    ap.add_argument("--storage",choices=["ram","filesystem"],default="filesystem")
    ap.add_argument("--work",type=Path)
    ap.add_argument("--out",type=Path)
    ap.add_argument("--audit",type=Path)
    args = ap.parse_args()
    if args.audit:
        show(args.audit)
        return
    if not (args.out and 1<=args.samples<=1000 and all(getattr(args,a) and
            re.fullmatch("[a-f0-9]{40}",getattr(args,a+"_revision") or "") for a in ARMS)):
        ap.error("Specify two executables, full revisions, 1–1000 pairs and a new output")
    measure(args)
    show(args.out)


if __name__=="__main__":
    main()
