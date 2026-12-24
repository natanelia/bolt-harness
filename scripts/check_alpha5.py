#!/usr/bin/env python3
"""Audit the alpha.5 development measurements offline, without executing any client or project."""
import gzip
import hashlib
import json
from pathlib import Path
import re
import tempfile

from check_evidence import digest, events, require
from check_lanes import CONTRACT, FIXTURE, inspect_outcome
from check_performance import DIR, ROOT, audit_support, read
from check_search import reference
from compare import distribution, sha
from compare_codex import PROGRAMS, plan
import measure_attached
import measure_transports
from package import TARGETS, check_fingerprint
from package_ir import check_manifest
from search_fixtures import N, NAMES, SEED, identity, inputs

LAB = ROOT/"evidence/alpha5"
PLATFORMS = LAB/"platforms"


def revision(sources, writable=()):
    """Rebuild a base including original private fixture modes and grants."""
    manifest = []
    for path,data in sorted(sources.items()):
        content = digest("bolt.file/1",data)
        mode = 0o600
        rev = digest("bolt.working/1",path.encode(),b"file",mode.to_bytes(4,"big"),content.encode())
        manifest.append([dict(present=True,path=path,bytes=len(data),mode=mode,
                              content=content,revision=rev),path in writable])
    return digest("bolt.project/1",json.dumps(manifest,separators=(",",":")).encode())


def context():
    older = audit_support()
    raw = (LAB/"inputs.json.gz").read_bytes()
    require(hashlib.sha256(raw).hexdigest() == "2737e21f3ca538c28d10e1793c3d3c1f29875abdf36e69ff34b1347ce7e9e05d",
            "Changed alpha.5 checker inputs")
    source = {k:v.encode() for k,v in json.loads(gzip.decompress(raw)).items()}
    guest, = re.findall(rb'const CHECKPOINT_IMAGE: &str =\s*"(sha256:[a-f0-9]{64})";',source["src/guest.rs"])
    build_id, current = check_fingerprint(source,guest.decode(),True)
    h = json.loads((PLATFORMS/"native-linux.json").read_bytes())
    require(h["bh_version"] == "5.0.0-alpha.5" and h["bh_target"] == "linux-x86_64" and len(h["passed"]) == 11
            and not h["inference"] and not h["guest"],"Missing host exercise")
    if (ROOT/"BUILD.json").exists():
        meta = json.loads((ROOT/"BUILD.json").read_bytes())
        if meta["version"] == "5.0.0-alpha.5":
            require(meta["checker"] == current and meta["checker_source"] == build_id and meta["checkpoint"]
                    and h["binary_sha256"] == meta["executables"]["linux-x86_64"]["sha256"],
                    "Different distribution and measurement")
    old_tools = read(DIR/"search/files.jsonl")[0]["executables"]
    exes = dict(bolt=dict(version="bh 5.0.0-alpha.5",sha256=h["binary_sha256"]),
                previous=dict(version="bh 5.0.0-alpha.4",sha256=older["binaries"]["candidate"]),
                codex=old_tools["codex"],rg=old_tools["rg"])
    with tempfile.TemporaryDirectory(prefix="bolt-audit-") as temp:
        fixtures = {case:inputs(Path(temp),case) for case in NAMES}
    return dict(fixtures=fixtures,exes=exes,checkers=dict(bolt=current,previous=older["checkers"]["candidate"]))


def check_row(r, case, arm, index, expected, bases, ref, checkers, tasks):
    require(r and (r["name"],r["arm"],r["trial"]) == (case,arm,index) and r["match"] is True
            and type(r["wall_ns"]) is int and r["wall_ns"] > 0 and r["sha256"] == expected["expected"]
            and r["bytes"] == expected["output_bytes"], "Missing, reordered or incorrect measurement")
    if arm.startswith("codex"):
        require(r["requests"] == (9 if case == "reads" else 1), "Changed Codex request count")
        return
    require(re.fullmatch("[a-f0-9]{32}",r["task"]) and r["task"] not in tasks and
            r["base"] == bases[case] and r["checker"] == checkers[arm], "Wrong base, checker or task ID")
    tasks.add(r["task"])
    fields = [r[key+"_ns"] for key in ("open","wall","finish","exit")]
    require(all(type(x) is int and x > 0 for x in [*fields,r["pss_kib"]]) and
            r["process_ns"] == sum(fields), "Wrong process time or memory observation")
    grouped = arm == "bolt"
    requests = 1 if grouped else dict(search=2,reads=9,large=11)[case]
    refs = dict(search=1,reads=9,large=1 if grouped else 11)[case]
    require(r["requests"] == requests and r["decisions"] == requests+1 and r["references"] == refs,
            "Wrong request, decision or citation count")
    if case == "search":
        calls = r["calls_ns"]
        require(r["inline"] is grouped and r["matches"] == 1 and r["initialize_ns"] == 0
                and r["ref"] == ref and len(calls) == requests+1 and min(calls) > 0
                and sum(calls[:-1]) <= r["wall_ns"] and calls[-1] <= r["finish_ns"],
                "Wrong line, timing or search shortcut")
    elif grouped:
        require(r["pages"] == (3 if case=="reads" else 4), "Missing source pages")
    else:
        require(len(r["calls_ns"]) == requests and min(r["calls_ns"]) > 0 and
                sum(r["calls_ns"]) <= r["wall_ns"], "Incomplete preview observations")


def audit(rows, ctx, *, previous=True):
    h,*samples,end = rows
    work = ctx["fixtures"]
    expected = {name:identity(b,t) for name,(_,b,t) in work.items()}
    require(h["schema"] == "bolt.search/1" and h["group"] == "codex-pipeline" and h["seed"] == SEED
            and h["trials"] == N == 100 and h["identity"] == "sha256" and h["app_open_ns"] > 0
            and h["source"] == {p.name:sha(p) for p in [ROOT/"scripts/search_fixtures.py",*PROGRAMS]}
            and h["executables"] == ctx["exes"] and h["inputs"] == expected
            and h["start"]["time_ns"] < end["end"]["time_ns"] and end["reaped"] >= 0,
            "Wrong program, comparator, fixtures, environment or iteration count")
    bases = {k:revision(b) for k,(_,b,_) in work.items()}
    ref = reference(work["search"][1],"single",bases["search"])
    it, tasks = iter(samples), set()
    report = {}
    for case in NAMES:
        arms = {}
        for i,arm in plan(case,N,previous):
            row = next(it,None)
            check_row(row,case,arm,i,expected[case],bases,ref,ctx["checkers"],tasks)
            if i:
                arms.setdefault(arm,[]).append(row)
        metrics = {}
        for arm,group in arms.items():
            require(len(group) == N,"Unbalanced file trials")
            metrics[arm] = {key:distribution([r[key] for r in group]) for key in
                            ("wall_ns","open_ns","process_ns","pss_kib") if key in group[0]}
        for arm in (("codex","previous") if previous else ("codex",)):
            metrics[arm]["p50_ratio_to_bolt"] = metrics[arm]["wall_ns"]["p50"]/metrics["bolt"]["wall_ns"]["p50"]
            metrics[arm]["bolt_wins"] = sum(b["wall_ns"] < c["wall_ns"] for b,c in zip(arms["bolt"],arms[arm]))
        report[case] = metrics
    require(next(it,None) is None and len(tasks)==(6 if previous else 3)*(N+1),"Unaccounted records")
    return report


def check_quick(ctx, lab=LAB):
    h,*rows,end = read(lab/"quick.jsonl")
    work = ctx["fixtures"]
    targets = {name:identity(files,target) for name,(_,files,target) in work.items()}
    bases = {name:revision(files) for name,(_,files,_) in work.items()}
    ref = reference(work["search"][1],"single",bases["search"])
    require(h["identity"]=="metadata-only" and h["trials"]==3 and h["inputs"]==targets
            and h["source"]=={p.name:sha(p) for p in [ROOT/"scripts/search_fixtures.py",*PROGRAMS]}
            and set(h["executables"])=={"bolt","codex","rg"} and
            all(meta["version"]==ctx["exes"][name]["version"] and meta["bytes"]>0
                for name,meta in h["executables"].items()),"Unexpected quick diagnostic")
    tasks,it = set(),iter(rows)
    for name in NAMES:
        for i,arm in plan(name,3,False):
            check_row(next(it,None),name,arm,i,targets[name],bases,ref,ctx["checkers"],tasks)
    reported, = re.findall(r"Completed 3 cycles in ([0-9.]+) s",(lab/"quick.log").read_text())
    require(next(it,None) is None and 0<(end["end"]["time_ns"]-h["start"]["time_ns"])/1e9<=float(reported)+0.01,
            "Incomplete quick diagnostic")


def check_direct(ctx,expected):
    header,*samples,end = read(LAB/"transports.jsonl")
    require(header["schema"]=="bolt.transports/1" and header["seed"]==measure_transports.SEED
            and header["trials"]==N and len(samples)==2*(N+1)
            and header["executable"]==ctx["exes"]["bolt"]["sha256"]
            and header["source"]=={p.name:sha(p) for p in measure_transports.PROGRAMS}
            and header["start"]["time_ns"]<end["end"]["time_ns"],"Incomplete direct transport trial")
    ids = set()
    for r,(i,arm) in zip(samples,measure_transports.plan(N),strict=True):
        require((r["trial"],r["arm"])==(i,arm) and r["task"] not in ids and r["pss_kib"]>0
                and all(r[k]==expected[k] for k in ("status","decisions","base","checker","references")),
                "Different evidence in direct client")
        ids.add(r["task"])
        duration = r["open_ns"]+r["exit_ns"]
        for k,m in expected["measurements"].items():
            observed = r["measurements"][k]
            require(observed["wall_ns"]>0 and all(m[f]==observed[f] for f in ("bytes","pages","spans")),
                    "Different response in direct client")
            duration += observed["wall_ns"]
        require(duration<r["process_ns"] and min(r["open_ns"],r["exit_ns"])>0,"Direct timing mismatch")


def check_attached(r,ctx):
    refs, combined = [], {}
    for case in ("reads","large"):
        _,files,body = ctx["fixtures"][case]
        m = r["measurements"][case]
        require(m["bytes"] == len(body) and m["pages"] == (3 if case=="reads" else 4)
                and m["spans"] == len(files) and m["wall_ns"] > 0, "Incorrect MCP response shape")
        for name,data in files.items():
            key = case+"/"+name
            combined[key] = data
            refs.append({"path":key,"line":1,"from":0,"to":len(data),"revision":r["base"],
                         "content":digest("bolt.span/1",data)})
    require(r["schema"] == "bolt.attached/1" and r["binary_sha256"] == ctx["exes"]["bolt"]["sha256"]
            and r["version"] == ctx["exes"]["codex"]["version"] and r["checker"] == ctx["checkers"]["bolt"]
            and r["status"] == "answered" and r["review"] is True and r["decisions"] == 3 and r["model_calls"] == 0
            and r["base"] == revision(combined) and r["references"] == refs and min(r["connect_ns"],r["open_ns"]) > 0
            and r["process_ns"] > r["connect_ns"]+r["open_ns"]+sum(m["wall_ns"] for m in r["measurements"].values()),
            "Invalid MCP benchmark or references")


def check_pairs(rows,ctx,n=N,*,early=False):
    header,*samples,end = rows
    inputs_used = {p.name:sha(p) for p in measure_attached.PROGRAMS}
    if early:
        inputs_used["check_attached.py"] = sha(LAB/"shutdown/check_attached.py.txt")
        inputs_used["measure_attached.py"] = sha(LAB/"shutdown/measure_attached.py.txt")
    require(header["schema"] == "bolt.attached-pairs/1" and header["trials"] == n
            and len(samples) == n+1 and header["seed"] == measure_attached.SEED
            and header["executables"] == {k:ctx["exes"][k]["sha256"] for k in ("bolt","codex")}
            and header["source"] == inputs_used
            and header["start"]["time_ns"] < end["end"]["time_ns"],"Wrong paired client or trial set")
    incidents = [s["trial"] for s in samples if any(item["exit"] for item in s["helpers"])]
    require(incidents == end["abnormal_exit_trials"], "Unreported child exit")
    ids = set()
    for i,first in enumerate(measure_attached.order(n)):
        item = samples[i]
        r = item["attached"]
        check_attached(r,ctx)
        require(item["trial"] == i and item["native_first"] == first and r["task"] not in ids
                and set(item["native"]) == set(r["measurements"]) == set(first)
                and min(item[k] for k in ("app_pss_open_kib","app_pss_end_kib","bolt_pss_kib")) > 0,
                "Invalid head-to-head order, duplicate task or missing sample")
        ids.add(r["task"])
        if not early:
            require(r["unsubscribe_ns"] > 0, "No unsubscribe acknowledgement")
        elapsed = r["connect_ns"]+r["open_ns"]+r.get("unsubscribe_ns",0)
        for case,control in item["native"].items():
            _,files,body = ctx["fixtures"][case]
            expected = identity(files,body)
            require(control["wall_ns"] > 0 and control["requests"] == len(files)
                    and control["bytes"] == len(body) and control["sha256"] == expected["expected"],
                    "Invalid native read control")
            elapsed += control["wall_ns"]+r["measurements"][case]["wall_ns"]
        require(elapsed < r["process_ns"],"Missing time in client lifecycle")
    result = {key:distribution([item[key] for item in samples[1:]])
              for key in ("app_pss_open_kib","app_pss_end_kib","bolt_pss_kib")}
    result["abnormal_exit_trials"] = incidents
    result["connect_ns"] = distribution([item["attached"]["connect_ns"] for item in samples[1:]])
    for case in measure_attached.CASES:
        bridge = [s["attached"]["measurements"][case]["wall_ns"] for s in samples[1:]]
        native = [s["native"][case]["wall_ns"] for s in samples[1:]]
        result[case] = dict(mcp=distribution(bridge),native=distribution(native),
                            mcp_wins=sum(b<c for b,c in zip(bridge,native)))
    return result


def check_interrupted(ctx):
    folder = LAB/"interrupted"
    header,*partial = read(folder/"attached-pairs.jsonl")
    require(header["source"]["measure_attached.py"] == sha(folder/"measure_attached.py.txt")
            and len(partial) == 31 and header["trials"] == 100 and
            "Local helper failed" in (folder/"driver.log").read_text(), "Missing interrupted trial")
    for index,row in enumerate(partial):
        require(row["trial"]==index and "end" not in row, "Incorrect incomplete trial")
        check_attached(row["attached"],ctx)


def check_platforms(ctx):
    h,*rows = read(PLATFORMS/"builds.jsonl")
    require(h["schema"] == "bolt.build/1" and h["checkpoint"] is True and
            [r["label"] for r in rows] == list(TARGETS), "Incomplete platform matrix")
    require(rows[0]["sha256"] == ctx["exes"]["bolt"]["sha256"], "Measured a different controller")
    total = 0
    for row in rows:
        name = row["label"]
        require(row["exit"] == 0 and row["image_override"] is None and row["elapsed_us"] > 0,
                "Unsuccessful release build")
        total += len(check_manifest(h,row,(LAB/"ir"/(name+".json")).read_bytes()))
        if not name.startswith("macos"):
            log = (PLATFORMS/(name+".txt")).read_text()
            require(row["sha256"] in log and "Grouped 128 KiB read and two citations passed" in log and
                    "BOLT-PORTABLE-PASS" in log, "Missing platform smoke check")
    for profile in ("default","checkpoint"):
        text = (LAB/f"test-{profile}.txt").read_text()
        results = re.findall(r"test result: ok\. (\d+) passed; 0 failed; (\d+) ignored;",text)
        require(sum(int(n) for n,_ in results)==83 and sum(int(i) for _,i in results)==1, "Missing Rust suite")
    return total


def check_models():
    data = json.loads((LAB/"formal.json").read_bytes())
    spec, second = data["tla-ts"],data["tlc"]
    require(spec["version"]=="0.0.24" and second["version"]=="1.8.0" and
            spec["models"]==second["models"] and spec["replay"]==second["replay"],
            "Independent model checkers disagree")
    models = spec["models"]
    require(set(models)=={"BoltAgent","PrivateFork","CleanBoot","Flush","Citation","GroupRead"}
            and models["GroupRead"]["states"]==118 and len(models["GroupRead"]["counterexamples"])==8
            and sum(len(m["counterexamples"]) for m in models.values())==45
            and sum(len(m["witnesses"]) for m in models.values())==22
            and len(spec["replay"]["files"])==20,"Incomplete model probes")
    for name,model in models.items():
        require(model["model"]==sha(ROOT/"formal"/(name+".tla"))
                and model["config"]==sha(ROOT/"formal"/(name+".cfg")), "Model inputs changed")


def check_lanes(ctx, lab=LAB):
    report = json.loads((lab/"lanes/report.json").read_bytes())
    require(report["binary"] == ctx["exes"]["bolt"]["sha256"] and report["checker"] == ctx["checkers"]["bolt"]
            and report["source"] == sha(FIXTURE/"graph.py") and report["contract"] == sha(CONTRACT)
            and report["script"] == sha(ROOT/"scripts/check_lanes.py"), "Wrong stale-link fixture")
    outcomes = {}
    for label,status,code in (("clear","failed",1),("mutate","failed",1),("scripted","verified",0),
                              ("correct","verified",0),("stale","stale",5)):
        rows = events(lab.name+"/lanes/"+label+".jsonl",status,code)
        r = outcomes[label] = inspect_outcome(rows,label)
        require(r["checker"] == report["checker"] and r["task"] == report["tasks"][label],
                "Wrong task or verifier")
        if status == "verified":
            trace = events(lab.name+"/lanes/"+label+".trace.jsonl",status,code)
            require(trace[-1]["receipt"] == r,"Different replay and live answers")
    require(all(outcomes["scripted"][k]==outcomes["correct"][k] for k in
                ("base","checker","contract","candidate","after","before","patch_digest")),
            "Different fix and independent check evidence")
    require("test guest::profile::multi_file_profiles ... ok" in (lab/"guest-imports.txt").read_text(),
            "Missing multi-file project check")


def main():
    ctx = context()
    report = audit(read(LAB/"files.jsonl"),ctx)
    check_quick(ctx)
    example = json.loads((LAB/"attached.json").read_bytes())
    check_attached(example,ctx)
    check_direct(ctx,example)
    cli = json.loads((LAB/"codex.json").read_bytes())
    require(cli["binary_sha256"] == ctx["exes"]["bolt"]["sha256"] and cli["checker"] == ctx["checkers"]["bolt"]
            and cli["codex"] == ctx["exes"]["codex"]["version"] and cli["task_status"] == "verified"
            and cli["decisions"] == cli["checks"] == 3 and cli["edits"] == 2 and cli["first_failure"] == ["unit"]
            and cli["sequence"] == ["bolt_start","bolt_inspect","bolt_change","bolt_change"]
            and not any(cli[k] for k in ("inference_requested","credentials_supplied","checkout_changed")),
            "Invalid Codex interoperability check")
    pairs = check_pairs(read(LAB/"attached-pairs.jsonl"),ctx)
    earlier = check_pairs(read(LAB/"shutdown/attached-pairs.jsonl"),ctx,early=True)
    check_interrupted(ctx)
    count = check_platforms(ctx)
    check_lanes(ctx)
    check_models()
    print(f"Audited six builds, {count} module records, guest fixtures, Codex MCP and 100 cycles per condition.")
    for method,collection in [("pipe close",earlier),("unsubscribe",pairs)]:
        if collection["abnormal_exit_trials"]:
            print("Abnormal child exits with",method,"in trials",collection["abnormal_exit_trials"])
    for case in measure_attached.CASES:
        print(f"Same client {case} median ms   MCP {pairs[case]['mcp']['p50']/1e6:.3f}   "
              f"native {pairs[case]['native']['p50']/1e6:.3f}")
    for name,row in report.items():
        print(f"{name:7}  {row['codex']['p50_ratio_to_bolt']:.2f}x median tool ratio   "
              f"Bolt faster in {row['codex']['bolt_wins']}/{N} pairs")


if __name__=="__main__":
    main()
