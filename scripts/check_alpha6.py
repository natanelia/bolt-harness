#!/usr/bin/env python3
"""Reconstruct and audit the alpha.6 samples offline, without running Bolt or Codex."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re

import bench_client
import bench_connection
import bench_queries
import bench_login
import bench_residency
import check_alpha5 as prior
import compare_releases
from check_evidence import bundle, digest, events, require, verified
from check_lanes import FIXTURE
from check_performance import ROOT, audit_support, read
from check_search import reference
from compare import distribution, sha
from package import TARGETS, check_fingerprint, package_version
from package_ir import check_manifest
from search_fixtures import N, NAMES, identity

LAB = ROOT/"evidence/alpha6"
PLATFORMS = LAB/"platforms"
CODE = "7e7893ca3a0dfac1b4a05c26e59c2bd87fe58e01"


def historical_inputs():
    # Read the reviewed blobs as data only. New controller and protocol
    # changes must never acquire credit for an old binary's measurements.
    raw = (LAB/"inputs.json.gz").read_bytes()
    require(hashlib.sha256(raw).hexdigest() == "c92d2b77aaef19767a1ddc1bb3ffc65da0369b45eb381dbd5f3a930649df6e12",
            "Changed alpha.6 checker or synthetic protocol inputs")
    saved = json.loads(gzip.decompress(raw))
    require(saved["controller"] == CODE and saved["lab"] == "dec68b8a3f4639ccab0d78600ce86c99d6346672",
            "Unexpected historical revisions")
    return ({k: v.encode() for k,v in saved["source"].items()},
            {k: hashlib.sha256(v.encode()).hexdigest() for k,v in saved["scripts"].items()})


def check_package(root, host, build, current):
    meta = json.loads((root/"BUILD.json").read_bytes())
    version = package_version({k: (root/k).read_bytes() for k in ("Cargo.toml", "Cargo.lock")})
    require(meta["version"] == version, "Version mismatch between package and source")
    # Later bundles carry this historical lab too. Only an alpha.6
    # distribution must ship the binary that produced these measurements.
    if version == host["bh_version"]:
        require(meta["checker"] == current and meta["checker_source"] == build
                and meta["checkpoint"] and host["binary_sha256"] == meta["executables"]["linux-x86_64"]["sha256"],
                "Unexpected packaged checker or executable")


def context():
    previous = prior.context()
    source, archived = historical_inputs()
    image, = re.findall(rb'const CHECKPOINT_IMAGE: &str =\s*"(sha256:[a-f0-9]{64})";',source["src/guest.rs"])
    build, current = check_fingerprint(source,image.decode(),True)
    host = json.loads((PLATFORMS/"native-linux.json").read_bytes())
    require(host["bh_version"]=="5.0.0-alpha.6" and host["bh_target"]=="linux-x86_64"
            and host["passed"]==["doctor","deny_redirected_browser","deny_redirected_manual","ask",
               "grouped_search","reject_wrong_edit","continue","focused_repair","review","export",
               "independent_check","deny_traversal","checkout_unchanged","stale_review","stale_export"]
            and not host["inference"] and not host["guest"],
            "Unexpected native validation")
    exe = dict(version="bh 5.0.0-alpha.6",sha256=host["binary_sha256"])
    if (ROOT/"BUILD.json").exists():
        check_package(ROOT, host, build, current)
    work = previous["fixtures"]
    exes = {k:previous["exes"][k] for k in ("codex","rg")}
    exes["bolt"] = exe
    old = previous["exes"]["bolt"]["sha256"]
    require(old!=exe["sha256"] and previous["checkers"]["bolt"]!=current,"Identical controls")
    bases = {name:prior.revision(b) for name,(_,b,_) in work.items()}
    bodies = work["search"][1]
    labelled = {"label.ts":bodies["label.ts"]}
    repairs = {}
    for name,tree in (("repair",labelled),("repair-wide",bodies)):
        after = dict(tree)
        after["label.ts"] = after["label.ts"].replace(b"Grey",b"Gray")
        repairs[name] = (prior.revision(tree,labelled),prior.revision(after,labelled))
    support = audit_support()
    return dict(archived=archived,fixtures=work,exes=exes,previous=old,previous_checker=previous["checkers"]["bolt"],
                bases=bases,checkers={"bolt":current},repairs=repairs,observed=support["observed"],
                patch=support["syncs"]["candidate"]["patch"],image=image.decode(),
                ref=reference(bodies,"single",bases["search"]),
                inputs={name:identity(b,t) for name,(_,b,t) in work.items()})


def hashes(ctx,*names):
    return {k:ctx["exes"][k]["sha256"] for k in names}


def header(meta,end,ctx,module,group,work):
    require(meta["schema"]=="bolt.search/1" and meta["group"]==group and meta["seed"]==module.SEED
            and meta["trials"]==N==100 and meta["inputs"]=={k:ctx["inputs"][k] for k in work}
            and meta["source"]=={p.name:sha(p) for p in [ROOT/"scripts/search_fixtures.py",*module.SCRIPTS]}
            and meta["start"]["time_ns"]<end["end"]["time_ns"]
            and meta["host"]["os"]=="Linux" and meta["host"]["arch"]=="x86_64","Trial provenance mismatch")


def unique(r,tasks,checker):
    require(re.fullmatch(r"[a-f0-9]{32}",r["task"]) and r["task"] not in tasks
            and r["checker"]==checker and r["pss_kib"]>0, "Reused task, changed checker or missing PSS")
    tasks.add(r["task"])


def tables(r,ctx,native=False):
    combined = {}
    for name in ("reads","large"):
        _,files,target = ctx["fixtures"][name]
        combined.update({name+"/"+k:v for k,v in files.items()})
        m = r["measurements"][name]
        require(m["bytes"]==len(target) and m["spans"]==len(files) and
                m["pages"]==(4 if name=="large" else 3) and m["wall_ns"]>0,"Incomplete source pages")
        if native:
            c = r["native"][name]
            require(m["sha256"]==c["sha256"]==hashlib.sha256(target).hexdigest() and
                    c["bytes"]==len(target) and c["requests"]==len(files) and c["wall_ns"]>0,
                    "Different native and MCP bytes")
    base = prior.revision(combined)
    refs = [{"path":k,"from":0,"to":len(v),"line":1,"revision":base,"content":digest("bolt.span/1",v)}
            for k,v in combined.items()]
    require(r["base"]==base and r["status"]=="answered" and r["decisions"]==3 and
            r["references"]==refs and set(r["measurements"])=={"reads","large"},"Invalid citation")


def repair(r,name,ctx):
    require(r["condition"]=="fresh" and r["decisions"]==r["checks"]==3 and r["input_bytes"]==212
            and (r["base"],r["revision"])==ctx["repairs"][name] and r["patch"]==ctx["patch"]
            and r["observable"]==ctx["observed"] and 0<r["to_eligible_us"]<=r["controller_us"]<=r["process_us"]
            and min(r["events_bytes"],r["pss_sample_kib"],r["hwm_kib"])>0,"Changed repair or incomplete trace")


def metrics(rows, *fields):
    return {k:distribution([r[k] for r in rows]) for k in fields}


def local_quick(rows,ctx):
    h,*samples,end=rows
    scripts=[ROOT/"scripts"/s for s in ("search_fixtures.py","bench_local.py","bench_queries.py")]
    require(h["group"]=="local-tools" and h["trials"]==3 and h["clients"]==[]
            and not h["guest"] and not h["inference"] and h["inputs"]==ctx["inputs"]
            and h["executable"]==ctx["exes"]["bolt"]["sha256"]
            and h["source"]=={p.name:sha(p) for p in [*scripts,*prior.PROGRAMS]},"Unexpected local benchmark")
    tasks=set()
    _,refs,_,expected=bench_queries.oracle(ctx["fixtures"]["search"][1])
    order=[(case,i) for case in ("search","grouped","reads","large") for i in range(4)]
    for r,(name,i) in zip(samples,order,strict=True):
        require((r["case"],r["trial"])==(name,i),"Missing local trial")
        if name=="grouped":
            unique(r,tasks,ctx["checkers"]["bolt"])
            parts=[r[k+"_ns"] for k in ("open","wall","finish","exit")]
            require(r["match"] and r["requests"]==1 and r["decisions"]==2
                    and r["base"]==ctx["bases"]["search"] and r["sha256"]==expected
                    and r["references"]==[dict(ref,revision=r["base"]) for ref in refs]
                    and min(parts)>0 and r["process_ns"]==sum(parts),"Different local citations or timing")
        else:
            prior.check_row(dict(r,name=name,arm="bolt"),name,"bolt",i,ctx["inputs"][name],
                            ctx["bases"],ctx["ref"],ctx["checkers"],tasks)
    reported,=re.findall(r"Completed 3 cycles in ([0-9.]+) s",(LAB/"quick-local.log").read_text())
    require(len(tasks)==16 and 0<(end["end"]["time_ns"]-h["start"]["time_ns"])/1e9<=float(reported)+0.01,
            "Incomplete local diagnostic")


def paired(rows,ctx):
    meta,*samples,end = rows
    header(meta,end,ctx,compare_releases,"paired-releases",NAMES)
    require(meta["cases"]==list(compare_releases.CASES) and meta["executables"]==
            dict(control=ctx["previous"],candidate=ctx["exes"]["bolt"]["sha256"]),"Wrong release comparison")
    tasks,it,report = set(),iter(samples),{}
    for name in compare_releases.CASES:
        groups = {"control":[],"candidate":[]}
        for i,arm in compare_releases.plan(name,N):
            r = next(it,None)
            require(r and (r["name"],r["trial"],r["arm"])==(name,i,arm),"Broken paired schedule")
            checker = ctx["previous_checker"] if arm=="control" else ctx["checkers"]["bolt"]
            if name in NAMES:
                prior.check_row(dict(r,arm="bolt"),name,"bolt",i,ctx["inputs"][name],ctx["bases"],ctx["ref"],
                                {"bolt":checker},tasks)
            elif name.startswith("repair"):
                repair(r,name,ctx)
            else:
                unique(r,tasks,checker)
                tables(r,ctx)
                parts = [r["open_ns"],r["exit_ns"],*(v["wall_ns"] for v in r["measurements"].values())]
                require(min(parts)>0 and sum(parts)<r["process_ns"],"Invalid transport timing")
            if i:
                groups[arm].append(r)
        for a,b in zip(*groups.values(),strict=True):
            compare_releases.compare_rows(name,a,b)
        summary = {}
        for arm,group in groups.items():
            require(len(group)==N,"Missing release measurement")
            summary[arm] = metrics(group,*(k for k in ("wall_ns","open_ns","process_ns","pss_kib","process_us",
                "to_eligible_us","controller_us","pss_sample_kib","hwm_kib") if k in group[0]))
            if name in ("session","mcp"):
                for case in ("reads","large"):
                    summary[arm][case+"_ns"] = distribution([r["measurements"][case]["wall_ns"] for r in group])
        summary["candidate_wins"] = sum(compare_releases.metric(b)<compare_releases.metric(a)
                                        for a,b in zip(*groups.values(),strict=True))
        report[name] = summary
    require(next(it,None) is None and len(tasks)==10*(N+1),"Unaccounted release samples")
    return report


def queries(rows,ctx):
    h,*samples,end = rows
    header(h,end,ctx,bench_queries,"grouped-literals",["search"])
    _,refs,_,target = bench_queries.oracle(ctx["fixtures"]["search"][1])
    refs = [dict(ref,revision=ctx["bases"]["search"]) for ref in refs]
    require(h["queries"]==list(bench_queries.WORDS) and h["ready_ns"]>0 and h["expected"]==target
            and h["executables"]==hashes(ctx,"codex","bolt","rg") and end["reaped"]>=0,
            "Changed search inputs")
    groups = {k:[] for k in ("single","group","codex")}
    tasks = set()
    for (i,arm),r in zip(bench_queries.plan(N),samples,strict=True):
        require((r["trial"],r["arm"])==(i,arm) and r["match"] is True and r["sha256"]==target
                and r["requests"]==(4 if arm=="single" else 1) and r["wall_ns"]>0,"Different query outcome")
        if arm!="codex":
            unique(r,tasks,ctx["checkers"]["bolt"])
            parts = [r[k+"_ns"] for k in ("open","wall","finish","exit")]
            require(r["base"]==ctx["bases"]["search"] and r["references"]==refs and min(parts)>0
                    and r["process_ns"]==sum(parts) and r["decisions"]==r["requests"]+1,"Invalid query scope")
        if i:
            groups[arm].append(r)
    result = {arm:metrics(group,*(("wall_ns",) if arm=="codex" else ("wall_ns","process_ns","pss_kib")))
              for arm,group in groups.items()}
    for arm in ("single","codex"):
        result[arm]["group_wins"] = sum(b["wall_ns"]<a["wall_ns"] for a,b in
                                         zip(groups[arm],groups["group"],strict=True))
    return result


def warm(rows,ctx,case):
    h,opened,*samples,end = rows
    programs = hashes(ctx,"bolt","codex","rg") if case=="search" else hashes(ctx,"bolt","codex")
    if case=="search":
        _,refs,_,target = bench_queries.oracle(ctx["fixtures"]["search"][1])
        refs = [dict(item,revision=ctx["bases"]["search"]) for item in refs]
    require(h["schema"]=="bolt.warm-client/1" and h["trials"]==N and h["case"]==case
            and h["executables"]==programs and h["inference"] is False
            and h["source"]=={p.name:sha(p) for p in bench_client.SCRIPTS}
            and h["start"]["time_ns"]<end["end"]["time_ns"] and opened["connect_ns"]>0,"Different client trial")
    total = opened["connect_ns"]
    tasks = set()
    for (i,arg),r in zip(bench_client.sequence(case,N),samples,strict=True):
        unique(r,tasks,ctx["checkers"]["bolt"])
        parts = [r[k+"_ns"] for k in ("thread","task","review","unsubscribe")]
        durations = [c["ns"] for c in r["calls"]]
        names = [c["name"] for c in r["calls"]]
        require(r["trial"]==i and min(*durations,*parts)>0 and sum(durations)<r["task_ns"],
                "Wrong call sequence or time")
        total += sum(parts)
        if case=="read":
            tables(r,ctx,native=True)
            require(names==["start","inspect","inspect","finish"] and r["checks"]==0 and r["native_first"]==arg
                    and set(r["native"])==set(arg) and r["bolt_pss_kib"]==r["pss_kib"]
                    and min(r["app_pss_open_kib"],r["app_pss_end_kib"])>0 and all(
                        r["measurements"][k]["wall_ns"]>=durations[j+1] for j,k in enumerate(("reads","large")))
                    and sum(durations)+sum(m["wall_ns"] for m in r["native"].values())<r["task_ns"],
                    "Changed client order, call count or memory")
        elif case=="search":
            a,b = r["native"],r["measurements"]
            require(r["native_first"] is arg and names==["start","inspect","finish"]
                    and r["base"]==ctx["bases"]["search"] and r["references"]==refs
                    and r["status"]=="answered" and r["decisions"]==2 and r["checks"]==0
                    and a["sha256"]==b["sha256"]==target and a["match"] is b["match"] is True
                    and a["requests"]==b["requests"]==1 and a["wall_ns"]>0 and b["wall_ns"]>=durations[1]
                    and a["wall_ns"]+sum(durations)<r["task_ns"],"Different same-client search evidence")
        else:
            body = ctx["fixtures"]["search"][1]["label.ts"]
            require(r["focus"] is arg and names==(["start","change"] if arg else ["start","inspect","change"])
                    and r["status"]=="verified" and r["checks"]==2 and r["decisions"]==len(names)-1
                    and r["observation"]==hashlib.sha256(body).hexdigest()
                    and (r["base"],r["candidate"])==ctx["repairs"]["repair"] and r["patch"]==ctx["patch"]
                    and r["evidence"]==ctx["observed"][::2] and 0<r["first_valid_us"]*1000<r["task_ns"],
                    "Changed first observation, scope or repair")
    require(total<end["process_ns"],"Missing client time")
    measured = [r for r in samples if r["trial"]]
    result = dict(client_ns=end["process_ns"],helper_failures=[item for item in end["helpers"] if item["exit"]],
                  **metrics(measured,"thread_ns","review_ns","unsubscribe_ns","pss_kib"))
    if case=="focus":
        direct,focus = [[r for r in measured if r["focus"]==v] for v in [False,True]]
        for label,group in (("explicit",direct),("focus",focus)):
            result[label] = metrics(group,"task_ns","first_valid_us","pss_kib")
            result[label]["calls_ns"] = distribution([sum(c["ns"] for c in r["calls"]) for r in group])
        result["focus_wins"] = sum(b["task_ns"]<a["task_ns"] for a,b in zip(direct,focus,strict=True))
    elif case=="search":
        require(len(measured)==N and sum(r["native_first"] for r in measured)==N//2,
                "Missing or unbalanced search order")
        a,b = [[r[arm]["wall_ns"] for r in measured] for arm in ("native","measurements")]
        result.update(native=distribution(a),mcp=distribution(b),
                      mcp_wins=sum(y<x for x,y in zip(a,b,strict=True)))
    else:
        result.update(metrics(measured,"app_pss_open_kib","app_pss_end_kib","bolt_pss_kib"))
        for k in ("reads","large"):
            a,b = [[r[arm][k]["wall_ns"] for r in measured] for arm in ("native","measurements")]
            result[k] = dict(native=distribution(a),mcp=distribution(b),
                             mcp_wins=sum(y<x for x,y in zip(a,b,strict=True)))
    return result


def residency(rows,ctx):
    meta,*samples,end=rows
    header(meta,end,ctx,bench_residency,"residency",["search"])
    require(meta["executables"]==dict(control=ctx["previous"],candidate=ctx["exes"]["bolt"]["sha256"])
            and meta["unit"]=="KiB","Wrong memory controls")
    tasks=set()
    groups={"candidate":[],"control":[]}
    for (i,arm),r in zip(compare_releases.plan("search",N),samples,strict=True):
        unique(r,tasks,ctx["previous_checker"] if arm=="control" else ctx["checkers"]["bolt"])
        require((r["trial"],r["arm"])==(i,arm) and r["base"]==ctx["bases"]["search"]
                and r["matches"]==1 and r["decisions"]==2 and r["ref"]==ctx["ref"],"Unexpected memory workload")
        for point in ("ready","cited"):
            s=r[point]
            require(set(s)==set(bench_residency.FIELDS) and min(s.values())>=0 and s["Rss"]>=s["Pss"]>0
                    and 0<=s["Pss"]-s["Pss_Anon"]-s["Pss_File"]-s["Pss_Shmem"]<=2,
                    "Missing or inconsistent memory categories")
        if i:
            groups[arm].append(r)
    return {arm:{k:metrics([item[k] for item in group],*bench_residency.FIELDS)
                 for k in ("ready","cited")} for arm,group in groups.items()}


def connections(rows,ctx):
    meta,*samples,end=rows
    require(meta["schema"]=="bolt.connection/1" and meta["trials"]==N
            and meta["seed"]==bench_connection.SEED and meta["model_calls"]==0
            and meta["executables"]==hashes(ctx,"bolt","codex")
            and meta["source"]=={p.name:sha(p) for p in bench_connection.SCRIPTS}
            and meta["start"]["time_ns"]<end["end"]["time_ns"],"Incorrect client discovery setup")
    exits={key:[] for key in ("global","scoped")}
    measurements={key:[] for key in exits}
    tasks=set()
    for (i,arm,first),s in zip(bench_connection.schedule(N),samples,strict=True):
        a=s["attached"]
        prior.check_attached(a,ctx)
        require((s["trial"],s["method"],s["native_first"])==(i,arm,first) and a["task"] not in tasks
                and set(s["native"])==set(a["measurements"])==set(first) and a["unsubscribe_ns"]>0
                and all(s[k]>0 for k in ("app_pss_open_kib","app_pss_end_kib","bolt_pss_kib")),
                "Missing or repeated trial, acknowledgement or measurement")
        tasks.add(a["task"])
        observed=a["connect_ns"]+a["open_ns"]+a["unsubscribe_ns"]
        for case,native in s["native"].items():
            expected=ctx["inputs"][case]
            require(native["sha256"]==expected["expected"] and native["bytes"]==expected["output_bytes"]
                    and native["requests"]==expected["files"] and native["wall_ns"]>0,"Changed native result")
            observed+=native["wall_ns"]+a["measurements"][case]["wall_ns"]
        require(observed<a["process_ns"],"Missing client time")
        if any(h["exit"] for h in s["helpers"]):
            exits[arm].append(i)
        if i:
            measurements[arm].append(a)
    require(len(tasks)==2*(N+1) and exits==end["abnormal_exit_trials"],"Unreported lifecycle incident")
    result={k:metrics(v,"connect_ns","process_ns","unsubscribe_ns") for k,v in measurements.items()}
    result["scoped_wins"]=sum(b["connect_ns"]<a["connect_ns"] for a,b in zip(*measurements.values(),strict=True))
    result["abnormal_exit_trials"]=exits
    return result


def barriers(data,ctx):
    require(data["schema"]=="bolt.barriers/1" and data["script"]==sha(ROOT/"scripts/check_barriers.py")
            and data["control"]==ctx["previous"] and data["candidate"]==ctx["exes"]["bolt"]["sha256"],
            "Unrecognized barrier controls")
    old = data["previous"]
    require(old["base"]==ctx["bases"]["search"] and old["syncs"]==4 and old["opens"]==20
            and old["live"]==old["review"]==[0,"answered"],"Wrong previous barrier counts")
    remaining = iter(data["runs"])
    for intent,base,count,opens,verdict in (("ask",old["base"],2,6,"answered"),
            ("fix",ctx["repairs"]["repair"][0],5,0,"verified")):
        ok = next(remaining)
        require(ok["intent"]==intent and ok["base"]==base and ok["syncs"]==count and ok["opens"]==opens
                and ok["seeks"]==1 and ok["truncated"]==0 and ok["live"]==ok["review"]==[0,verdict]
                and ok["fault"] is None,"Wrong durability counts")
        for call,n in [*(("fsync",i) for i in range(1,count+1)),("lseek",1)]:
            r = next(remaining)
            failure = [2,"blocked"] if (intent,call,n)==("fix","fsync",2) else [6,"unresolved"]
            rollback = intent=="ask" or call=="lseek" or n in [3,5]
            require(r["intent"]==intent and r["fault"]==[call,n] and r["live"]==failure
                    and r["review"]==[6,"unresolved"] and r["truncated"]==int(rollback),
                    "An injection is missing or a failed delivery survived")
    require(next(remaining,None) is None,"Unexpected extra injection")


def check_models(data):
    ts,tlc = data["tla-ts"],data["tlc"]
    require(ts["version"]=="0.0.24" and tlc["version"]=="1.8.0" and
            ts["models"]==tlc["models"] and ts["replay"]==tlc["replay"],"Independent model checks differ")
    models = ts["models"]
    require(set(models)=={"BoltAgent","PrivateFork","CleanBoot","Flush","Citation","GroupRead","ReadBarrier","SignIn","Direct"}
            and sum(len(r["counterexamples"]) for r in models.values())==74
            and sum(len(r["witnesses"]) for r in models.values())==46
            and sum(r["states"] for r in models.values())==8023 and len(ts["replay"]["files"])==20,
            "Incomplete model coverage")
    signin = models["SignIn"]
    require((signin["states"],signin["generated"],signin["depth"])==(88,144,5)
            and signin["counterexamples"]["trust_first_probe"]["violated"]=="AfterGuest"
            and signin["counterexamples"]["accept_exit"]["violated"]=="NoFalseSignIn"
            and set(signin["witnesses"])=={"Browser","Manual","Reuse","NoPlanConsent","Unconfirmed",
                                          "FailFast","Revoked","Continue"}, "Missing login coverage")
    direct = models["Direct"]
    require((direct["states"],direct["generated"],direct["depth"])==(111,196,9)
            and direct["counterexamples"]["accept_bad_nonce"]["violated"]=="VerifiedIdentity"
            and direct["counterexamples"]["identity_as_grant"]["violated"]=="PlanConsent"
            and direct["counterexamples"]["discard_lost_renewal"]["violated"]=="NoReplay"
            and direct["counterexamples"]["stale_second"]["violated"]=="SecondHolder"
            and set(direct["witnesses"])=={"Initial","Returning","NoConsent","Mismatch","SharedRenewal",
                                           "Unknown","Switched","LostGrant"},"Missing direct profile coverage")
    guards = models["ReadBarrier"]
    require((guards["states"],guards["generated"],guards["depth"])==(185,333,10)
            and guards["counterexamples"]["cached_delivery"]["violated"]=="Withdrawal"
            and all(guards["witnesses"][k]["violated"]=="Unreachable"+k for k in
                    ("FailedFile","FailedName","FailedReplay","CurrentReceipt","OrdinaryDispatch")),
            "Failure cases are missing")
    for name,model in models.items():
        require(model["model"]==sha(ROOT/"formal"/(name+".tla")) and
                model["config"]==sha(ROOT/"formal"/(name+".cfg")), "Model input mismatch")


def platforms(ctx):
    h,*rows = read(PLATFORMS/"builds.jsonl")
    require(h["schema"]=="bolt.build/1" and h["checkpoint"] is True and h["revision"]==CODE
            and [r["label"] for r in rows]==list(TARGETS) and rows[0]["sha256"]==ctx["exes"]["bolt"]["sha256"],
            "Incomplete platform matrix or unexpected controller")
    total = 0
    for r in rows:
        label = r["label"]
        require(r["exit"]==0 and r["image_override"] is None and r["elapsed_us"]>0,"Release build failed")
        total += len(check_manifest(h,r,(LAB/"ir"/(label+".json")).read_bytes()))
        if not label.startswith("macos"):
            log = (PLATFORMS/(label+".txt")).read_text()
            require(all(text in log for text in (r["sha256"],"ChatGPT sign-in help and noninteractive denial passed",
                    "Four independent literal searches passed",
                    "Focused first decision and two checks passed","Grouped 128 KiB read and two citations passed",
                    "Private continuation under fresh grants and checks passed","BOLT-PORTABLE-PASS")),
                    "Incomplete platform exercise")
    for profile in ("default","checkpoint"):
        text = (LAB/f"test-{profile}.txt").read_text()
        results = re.findall(r"test result: ok\. (\d+) passed; 0 failed; (\d+) ignored;",text)
        require(len(results)==6 and sum(int(a) for a,_ in results)==104 and sum(int(b) for _,b in results)==2
                and all("test "+name+" ... ok" in text for name in (
                    "concurrent_review_cannot_accept_a_delivery_before_the_writer_releases_it",
                    "missing_login_stops_new_standalone_repairs_before_guest_setup",
                    "sign_in_status_is_local_and_never_contacts_a_cli",
                    "direct_login_rejects_project_storage_and_untrusted_account_names")),
                "Missing Rust tests")
    return total


def self_search(ctx):
    live = events("alpha6/self.jsonl","answered",0)
    trace = events("alpha6/self.trace.jsonl","answered",0)
    r = live[-1]["receipt"]
    paths = ["src/edit.rs","src/agent.rs","src/source.rs","src/store.rs"]
    names = ["validate_literal","note_search","guard_siblings","local_read"]
    source, _ = historical_inputs()
    files = {p:source[p] for p in paths}
    base = prior.revision(files)
    require(r==trace[-1]["receipt"] and r["checker"]==ctx["checkers"]["bolt"] and r["base"]==base
            and r["usage"]["decisions"]==2 and not r["host_changes"] and not r["unresolved_effects"]
            and all(r["usage"][k]==0 for k in ("guest_attempts","codex_invocations","checks","edits","api_key_calls")),
            "Wrong source investigation")
    obs, = [e["result"]["results"] for e in live if e.get("op")=="inspect"]
    for i,(p,name,hit,ref) in enumerate(zip(paths,names,obs,r["references"],strict=True),1):
        q = "fn "+name+"("
        data = files[p]
        require(sum(v.count(q.encode()) for v in files.values())==1,"Expected one definition in this selection")
        pos = data.index(q.encode())
        start = data.rfind(b"\n",0,pos)+1
        end = data.index(b"\n",pos)+1
        line = data[:start].count(b"\n")+1
        body = data[start:end]
        require(hit["matches"]==1 and hit["query"]==q and not hit["truncated"]
                and hit["citation"]["span"]==f"s{i}" and hit["citation"]["text"].encode()==body
                and hit["hits"][0]["byte"]==pos and hit["hits"][0]["path"]==p
                and ref=={"path":p,"from":start,"to":end,"content":digest("bolt.span/1",body),
                          "line":line,"revision":base} and f"{p} line {line}" in r["answer"],
                "Changed source or mismatched self-citation")


LOCAL_STATUS = dict(login="signed_out",account="default",credential_owner="bolt",inference=False,
                    mcp=False,codex_cli=False,direct=True,protection=None,plan_grant=False,
                    api_key_route=False,entitlement="unknown",manage_usage="https://chatgpt.com/settings/usage")


def login(data,ctx):
    require(data["schema"]=="bolt.direct-login/1" and not data["real_inference"]
            and not data["live_login"] and not data["external_network"] and data["empty_path"]
            and data["binary"]==ctx["exes"]["bolt"]["sha256"]
            and re.fullmatch(r"[a-f0-9]{64}",data["unit"]) and data["unit"]!=data["binary"]
            and data["script"]==ctx["archived"]["scripts/check_login.py"]
            and data["peer"]==ctx["archived"]["tests/fixtures/chatgpt_server.py"]
            and data["local_status"]==LOCAL_STATUS,"Unexpected sign-in, controller or account")
    token="/api/accounts/oauth/token"
    auth=[token,"/.well-known/jwks.json"]
    models="/v1/models"
    responses="/v1/responses"
    revoke="/api/accounts/oauth/revoke"
    expected={}
    def rows(names,code,calls=(),browser=0,release=False,status=None,**fields):
        for name in names.split():
            row=dict(exit=code,calls=list(calls),browser=browser,release=release,**fields)
            if status:
                row["status"]=status
            expected[name]=row
    rows("reuse",0)
    rows("stored",0,status="answered",release=True)
    rows("review",0,status="verified",release=True)
    rows("catalog",0,[models],status="answered")
    rows("fix done",0,[responses],status="verified")
    rows("ask grouped single",0,[responses]*2,status="answered")
    rows("logout",0,[revoke],status="answered")
    rows("enable first return short short_again short_concurrent short_pending",0,auth,browser=1)
    rows("rotate",0,[token,models],status="answered")
    rows("concurrent",0,[token,models,models],status="answered",processes=2)
    rows("moved tamper unlock_logout vault_locked",2,status="blocked")
    rows("prompt_timeout",3,release=True)
    rows("timeout",3,browser=1,release=True)
    rows("no_plan no_refresh_retry other retired",4,status="provider")
    rows("after_denial after_disconnect after_logout local_logout never_retry_revoke status",
         4,release=True,status="provider")
    rows("wrong_client wrong_issuer",4,browser=1)
    rows("denied no_client",4,browser=1,release=True)
    rows("disconnected",4,[models],status="provider")
    rows("ambiguous_401 busy limit redirect refusal unauthorized",4,[responses],status="provider")
    rows("refresh_busy reused",4,[token],status="provider")
    rows("bad_issuer expired_identity identity_only other_audience wrong_account wrong_nonce wrong_signature",
         4,auth,browser=1)
    rows("stale",5,[responses],status="stale")
    rows("manual_retire repeat_retire",6,status="unresolved")
    rows("bad_final_id bad_usage changed_final different_text duplicate lost missing_end premature_done "
         "repeated_item sequence_gap tool wrong_id",6,[responses],status="unresolved")
    rows("uncertain_revoke",6,[revoke],status="unresolved")
    rows("uncertain_refresh",6,[token],status="unresolved")
    rows("prompt_cancel",130,release=True)
    rows("cancel",130,browser=1,release=True)
    require(data["cases"]==expected,"Unexpected sign-in request, result or dispatch")


def preflight(rows,ctx):
    meta,*samples,end = rows
    header(meta,end,ctx,bench_login,"local-status",[])
    require(end["kind"]=="end" and len(samples)==N+5 and not meta["live_login"] and not meta["inference"]
            and meta["executables"]==dict(current=ctx["exes"]["bolt"]["sha256"],previous=ctx["previous"])
            and meta["source_fixture"]==sha(FIXTURE/"graph.py") and meta["contract"]==sha(FIXTURE/"acceptance.json")
            and meta["direct"] and meta["empty_path"]
            and meta["comparison"]==ctx["exes"]["codex"]["sha256"],"Wrong sign-in comparison")
    order=bench_login.order(N)
    for i,s in enumerate(samples[:N+1]):
        require(s["kind"]=="status" and s["trial"]==i and s["wall_ns"]>0 and s["exit"]==4
                and s["result"]==LOCAL_STATUS and s["first"]==order[i]
                and s["codex"]["wall_ns"]>0 and s["codex"]["exit"]==1
                and s["codex"]["login"]=="signed_out" and not s["codex"]["temporary_dir_warning"],"Invalid status probe")
    tasks=set()
    for i,(s,arm) in enumerate(zip(samples[N+1:],("previous","current","current","previous"),strict=True),1):
        r=s["receipt"]
        is_old=arm=="previous"
        correct = ctx["previous_checker"] if is_old else ctx["checkers"]["bolt"]
        require(s["kind"]=="ordering" and s["trial"]==i and s["arm"]==arm
                and s["calls"]==(["version","status"] if is_old else []) and s["wall_ns"]>=r["elapsed_us"]*1000>0
                and r["task"] not in tasks and r["checker"]==correct and r["provider"]==("codex" if is_old else "chatgpt")
                and r["status"]=="provider" and r["exit"]==4 and r["candidate"] is None
                and r["usage"]["guest_attempts"]==r["usage"]["checks"]==int(is_old)
                and ((r["before"] is None)==(not is_old)) and r["after"] is None
                and all(r["usage"][k]==0 for k in ("api_key_calls","codex_invocations","edits","decisions"))
                and not r["unresolved_effects"] and not r["host_changes"],"Wrong signed-out repair order")
        tasks.add(r["task"])
    trials=samples[1:N+1]
    return dict(distribution([s["wall_ns"] for s in trials]),
                codex=distribution([s["codex"]["wall_ns"] for s in trials]),
                wins=sum(s["wall_ns"]<s["codex"]["wall_ns"] for s in trials))


def witness(ctx):
    name = "alpha6/witness"
    r = verified(name+".jsonl",1,6)
    live = events(name+".jsonl","verified",0)
    observation, = [row["result"] for row in live if row["event"]=="observation"]
    require(r["checker"]==ctx["checkers"]["bolt"] and r["provider"]=="session"
            and live[0]["focus"]==dict(path="graph.py",start=1,lines=100,max_bytes=12288)
            and live[3]["event"]=="observation" and live[4]["event"]=="decision_required"
            and observation["span"]=="s1" and observation["base"]=="r0" and observation["editable"]
            and observation["path"]=="graph.py" and observation["text"].encode()==(FIXTURE/"graph.py").read_bytes(),
            "Missing starting observation on the focused repair")
    reference = events("alpha6/lanes/correct.jsonl","verified",0)[-1]["receipt"]
    require(all(r[k]==reference[k] for k in ("base","checker","contract","candidate","after","before","patch_digest"))
            and 0<r["first_eligible_us"]<=r["elapsed_us"],"Focused repair differs from independent check")
    for suffix in (".trace",".review"):
        require(events(name+suffix+".jsonl","verified",0)[-1]["receipt"]==r,"Different live and reviewed patch")
    bundle(name+"-export",r)
    exported, = events(name+".export.jsonl","answered",0)
    require(exported["task"]==r["task"] and exported["result"]==dict(exported=True,host_changes=False,
            patch_bytes=r["patch_bytes"],revision=r["candidate"],verified=True) and
            (LAB/"witness-export/change.patch").read_bytes()==(FIXTURE/"correct.patch").read_bytes(),
            "Wrong export or changed checkout")


def standalone(data,ctx):
    paths=("doctor","status","login","logout","models","ask","fix","run","ci")
    codes=(0,4,2,0,4,4,4,4,2)
    require(data==dict(schema="bolt.standalone/1",binary=ctx["exes"]["bolt"]["sha256"],
            # check_standalone.py at the original lab revision dec68b8.
            script="994405701e87b27bae0620449b2ce074b65ff2ea3c034b9b6aed3bd5ade8359f",
            empty_path=True,live_account=False,
            cases=[dict(case=k,exit=c,observed=["execve"]) for k,c in zip(paths,codes)]),
            "Missing launch, unexpected subprocess or socket on a signed-out command")


def signed_out(group):
    row,=read(LAB/group/"logout.jsonl")
    require(row==dict(schema="bolt.event/1",event="terminal",seq=1,exit=0,status="answered",
                result=dict(login="signed_out",account="default",revocation="confirmed")),
            "The test peer did not confirm sign-out")


def direct_reads(ctx,report):
    auth=json.loads((LAB/"login.json").read_bytes())
    src=(FIXTURE/"graph.py").read_bytes()
    base=prior.revision({"graph.py":src})
    def cite(line):
        lines=src.splitlines(keepends=True)
        start=sum(map(len,lines[:line-1]))
        selected=lines[line-1] if line>1 else src
        return dict(path="graph.py",revision=base,line=line,content=digest("bolt.span/1",selected),
                    **{"from":start,"to":start+len(selected)})
    trials={}
    results={}
    for mode,n in (("single",5),("group",2),("focus",1),("read",2)):
        live=events("alpha6/decisions/"+mode+".jsonl","answered",0)
        r=results[mode]=live[-1]["receipt"]
        refs=[cite(k) for k in ([4,6,7] if mode in ("single","group") else [1])]
        sizes=[e["data"]["bytes"] for e in live if e.get("operation")=="decision"]
        require(len(sizes)==n and min(sizes)>0 and r["checker"]==ctx["checkers"]["bolt"]
                and r["base"]==base and r["provider"]=="chatgpt" and r["answer"]
                and r["references"]==refs and r["chatgpt"]==dict(profile="default",model="test-bolt-model")
                and not (r["host_changes"] or r["unresolved_effects"] or r["reasons"] or r["candidate"])
                and r["usage"]==dict(chatgpt_requests=n,decisions=n,reported_turns=n,input_tokens=n*84,
                        output_tokens=n*12,cached_input_tokens=n*5,checks=0,edits=0,codex_invocations=0,
                        guest_attempts=0,invalid_actions=0,api_key_calls=0,repeated_reads=0,billed_microusd=None)
                and ("focus" in live[0])==(mode=="focus"),"Different direct investigation, citations or requests")
        trials[mode]=dict(task=r["task"],bodies=sizes)
    for a,b in (("group","single"),("focus","read")):
        require(all(results[a][k]==results[b][k] for k in ("answer","references","limits","scope","inventory")),
                "Unequal paired conditions")
    require(len({t["task"] for t in trials.values()})==4 and report==dict(schema="bolt.direct-read/1",
            binary=ctx["exes"]["bolt"]["sha256"],unit=auth["unit"],script=sha(ROOT/"scripts/check_direct_repair.py"),
            peer=ctx["archived"]["tests/fixtures/chatgpt_server.py"],source=sha(FIXTURE/"graph.py"),
            trials=trials,model="synthetic",external_network=False,live_login=False,checkout_changed=False,
            release_replay=True),"Changed request sizes or peer identity")
    signed_out("decisions")
    return {k:dict(requests=len(t["bodies"]),body_bytes=sum(t["bodies"])) for k,t in trials.items()}


def direct_repair(ctx,report,live):
    """Tie each synthetic provider decision to an independently graded private revision."""
    name="alpha6/direct/"
    signed_out("direct")
    r=live[-1]["receipt"]
    auth=json.loads((LAB/"login.json").read_bytes())
    require(report==dict(schema="bolt.direct-repair/1",binary=ctx["exes"]["bolt"]["sha256"],
            unit=auth["unit"],script=sha(ROOT/"scripts/check_direct_repair.py"),
            peer=ctx["archived"]["tests/fixtures/chatgpt_server.py"],source=sha(FIXTURE/"graph.py"),
            patch=sha(FIXTURE/"correct.patch"),contract=sha(FIXTURE/"acceptance.json"),task=r["task"],
            calls=["/api/accounts/oauth/token","/.well-known/jwks.json","/v1/responses",
                   "/v1/responses","/api/accounts/oauth/revoke"],
            model="synthetic",external_network=False,live_login=False,checkout_changed=False,
            matching_export=True,guest_attempts=3),"Wrong direct provider, issuer, inputs or export")
    other=events("alpha6/lanes/scripted.jsonl","verified",0)
    comparison=events("alpha6/lanes/correct.jsonl","verified",0)[-1]["receipt"]
    grades=[e["data"] for e in live if e.get("operation")=="evidence"]
    order=[e["operation"] for e in live if e.get("operation") in ("decision","evidence")]
    require(order==["evidence","decision","evidence","decision","evidence"]
            and grades==[e["data"] for e in other if e.get("operation")=="evidence"]
            and [g["passed"] for g in grades]==[6,2,6] and len({g["revision"] for g in grades})==3,
            "Lost or changed protected evidence")
    require(all(comparison[k]==r[k] for k in ("checker","contract","before","after","base",
                    "candidate","status","exit","patch_bytes","patch_digest","runner","guest_profile"))
            and r["provider"]=="chatgpt" and r["chatgpt"]==dict(profile="default",model="test-bolt-model")
            and r["checker"]==ctx["checkers"]["bolt"] and r["runner"]==ctx["image"]
            and not (r["reasons"] or r["unresolved_effects"] or r["host_changes"])
            and 0<r["first_eligible_us"]<=r["elapsed_us"]
            and r["usage"]==dict(decisions=2,codex_invocations=0,chatgpt_requests=2,reported_turns=2,
                        input_tokens=168,cached_input_tokens=10,output_tokens=24,guest_attempts=3,
                        checks=3,edits=2,invalid_actions=0,repeated_reads=0,api_key_calls=0,billed_microusd=None),
            "Unsettled direct repair or incorrect usage")
    for step in ("review","explain"):
        require(events(name+step+".jsonl","verified",0)[-1]["receipt"]==r,
                "Release replay differs from direct repair")
    delivery,=events(name+"export.jsonl","answered",0)
    require(delivery["task"]==r["task"] and delivery["result"]==dict(exported=True,host_changes=False,
            patch_bytes=r["patch_bytes"],revision=r["candidate"],verified=True),"Unreviewed delivery")


def guest_probes(data,ctx):
    archive = (LAB/"archive.txt").read_text().splitlines()
    require(archive[1:]==[sha(ROOT/name)+"  "+name for name in ("tests/archive.c","guest/archive.h")]+
            ["newc subset passed valid, truncated, oversized, metadata, path and write-failure checks"],
            "Wrong guest archive decoder fixtures")
    trials=data["trials"]
    require(data["schema"]=="bolt.guest-probes/1" and data["binary"]==ctx["exes"]["bolt"]["sha256"]
            and data["script"]==sha(ROOT/"scripts/check_checkpoint.py") and data["distinct_random_samples"]==2
            and data["boundaries"]==["limits","uid","no_new_privs","interfaces","read_only_source",
                                    "wall_clock","private_tmp","unchanged_host","adjacent_behavior"]
            and len({t["task"] for t in trials})==4
            and [r["guest_attempts"] for r in trials]==[2,2,1,1]
            and [r["status"] for r in trials]==["verified","failed","partial","partial"]
            and all(r["checker"]==ctx["checkers"]["bolt"] and r["runner"]==ctx["image"]
                    and r["elapsed_us"]>0 for r in trials),"Guest boundary observation changed")


def checks(ctx):
    cli = json.loads((LAB/"codex.json").read_bytes())
    require(cli["binary_sha256"]==ctx["exes"]["bolt"]["sha256"] and cli["checker"]==ctx["checkers"]["bolt"]
            and cli["codex"]==ctx["exes"]["codex"]["version"] and cli["task_status"]=="verified"
            and cli["decisions"]==cli["checks"]==3 and cli["edits"]==2 and cli["first_failure"]==["unit"]
            and cli["sequence"]==["bolt_start","bolt_inspect","bolt_change","bolt_change"]
            and not any(cli[k] for k in ("inference_requested","credentials_supplied","checkout_changed")),
            "Invalid Codex interoperability check")
    self_search(ctx)
    prior.check_lanes(ctx,LAB)
    witness(ctx)
    guest_probes(json.loads((LAB/"guest-probes.json").read_bytes()),ctx)
    login(json.loads((LAB/"login.json").read_bytes()),ctx)
    standalone(json.loads((LAB/"standalone.json").read_bytes()),ctx)
    direct_repair(ctx,json.loads((LAB/"direct/report.json").read_bytes()),
                  events("alpha6/direct/fix.jsonl","verified",0))
    early = (LAB/"pilot/guest-imports-during-build.txt").read_text()
    require("Starting ts" in early and "No result was certified" in early and "test result: FAILED." in early,
            "Missing interrupted TypeScript observation")
    driver = json.loads((LAB/"driver-buffers.json").read_bytes())
    runs = driver["runs"]
    require(driver["schema"]=="bolt.driver-buffers/1" and driver["script"]==sha(ROOT/"scripts/check_driver_buffers.py")
            and [s["method"] for s in runs]==["whole","stream","stream","whole"]
            and all(s["sha256"]==ctx["exes"]["codex"]["sha256"] and s["peak_rss_kib"]>0 and
                    s["peak_python_bytes"]>0 and
                    (s["peak_python_bytes"]>=driver["file_bytes"])==(s["method"]=="whole") for s in runs),
            "Missing benchmark-driver buffer comparison")
    barriers(json.loads((LAB/"barriers.json").read_bytes()),ctx)
    check_models(json.loads((LAB/"formal.json").read_bytes()))
    return platforms(ctx)


def audit():
    ctx = context()
    count = checks(ctx)
    prior.check_quick(ctx,LAB)
    local_quick(read(LAB/"quick-local.jsonl"),ctx)
    report = dict(connection=connections(read(LAB/"connection.jsonl"),ctx),
                  residency=residency(read(LAB/"residency.jsonl"),ctx),
                  decisions=direct_reads(ctx,json.loads((LAB/"decisions/report.json").read_bytes())),
                  login_ns=preflight(read(LAB/"login-timing.jsonl"),ctx),
                  files=prior.audit(read(LAB/"files.jsonl"),ctx,previous=False),
                  paired=paired(read(LAB/"paired.jsonl"),ctx),queries=queries(read(LAB/"queries.jsonl"),ctx),
                  fresh=prior.check_pairs(read(LAB/"attached-pairs.jsonl"),ctx))
    for case in ("read","focus","search"):
        report[case] = warm(read(LAB/("client-"+case+".jsonl")),ctx,case)
    return count, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json",action="store_true",help="Print all audited distributions")
    args = parser.parse_args()
    count,report = audit()
    if args.json:
        print(json.dumps(report,sort_keys=True,indent=2))
        return
    print(f"Audited six builds, {count} LLVM modules, 100 trials per condition and nine fault injections.")
    print("Retained an incomplete TypeScript run under concurrent build load.")
    for name,row in report["paired"].items():
        key = "process_us" if name.startswith("repair") else "process_ns"
        divisor = 1000 if key=="process_us" else 1_000_000
        a,b = (row[arm][key]["p50"]/divisor for arm in ("control","candidate"))
        print(f"{name:12}  full process p50 {a:.3f} -> {b:.3f} ms   {row['candidate_wins']}/100 faster")
    print("Abnormal fresh client trial exits",report["fresh"]["abnormal_exit_trials"])
    print("Separate discovery comparison",report["connection"]["abnormal_exit_trials"])
    print("Other client helper failures", [item for k in ("read","search","focus") for item in report[k]["helper_failures"]])


if __name__=="__main__":
    main()
