#!/usr/bin/env python3
"""Audit recorded pairs offline, including excluded warm-ups and unsuccessful attempts."""
import argparse
import hashlib
import json
import random
import re

from package import check_fingerprint

from check_evidence import EVIDENCE, ROOT, digest, events, require, verified
import check_examples
import finish_trial
from compare import ARMS, CASES, LOCAL, SUCCESS, TIMEOUT, sha, summary

DIR = EVIDENCE/"optimization"
# Expected accepted workflow, number of decisions, number of new checks.
LOCAL_RULES = {
    "small": ("verified",3,3), "context": ("verified",3,3), "reads": ("answered",10,0),
    "text": ("verified",0,2), "ask": ("answered",3,0),
    "review": ("verified",0,0), "doctor": ("answered",0,0), "codex": ("verified",3,3),
}
GUEST_CODES = {"verified":0,"failed":1,"blocked":2,"exhausted":3,"partial":5,"stale":5}
ORDER = ("doctor","ask","reads","text","small","context","review","codex","agent","javascript","typescript")
TS_LIMIT = 40


def read(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def project_hash(name):
    """Reconstruct the recorded input tree independently of the benchmark generator.

    Files were regular owner-only files on the lab machine. Archive extraction
    can change those modes. Recreate the experimental mode for this comparison.
    """
    files = {}
    if name in CASES:
        base = ROOT/"examples"/CASES[name][0]
        files = {p.relative_to(base).as_posix(): p.read_bytes()
                 for p in base.rglob("*") if p.is_file() and "__pycache__" not in p.parts}
    elif name != "codex":
        if name != "reads":
            cases = [dict(name=n,literal=q,path="label.ts",before=b,after=a) for n,q,b,a in
                     (("old","Grey",1,0),("new","Gray",0,1),("keep","mark = 42",1,1))]
            files["label.ts"] = b'export const ink = "Grey";\nexport const mark = 42;\n'
            files["checks.json"] = json.dumps(dict(kind="text",cases=cases)).encode()
        if name in ("context","review","ask","reads"):
            for i in range(9 if name=="reads" else 60):
                path = f"input{i}.ts" if name=="reads" else f"support/module{i:02}.ts"
                files[path] = b"".join(f"export const value{k:03} = (x: number) => x + {k:03} + {10+i}.5;\n".encode()
                                       for k in range(200 if name=="reads" else 112))
    # For the Codex probe the outer project is empty. check_codex.py makes a
    # separate fixture in the temporary client home on each call.
    tree = {k:(hashlib.sha256(body).hexdigest(),0o100600) for k,body in files.items()}
    return hashlib.sha256(json.dumps(tree,sort_keys=True).encode()).hexdigest()


def suite_id(name, checker):
    project, _, test, _, _ = CASES[name]
    identity = digest("bolt.test-file/1",test.encode(),(ROOT/"examples"/project/test).read_bytes())
    plan = [identity,checker,dict(kind="suite",entry=test)]
    return digest("bolt.contract/1",json.dumps(plan,separators=(",",":")).encode())


def is_hash(value):
    return isinstance(value,str) and re.fullmatch("[a-f0-9]{64}",value)


def audit_support():
    old = read(EVIDENCE/"platforms/builds.jsonl")
    new = read(DIR/"platforms/builds.jsonl")
    require(new[0]["checkpoint"] and new[0]["tools"] == old[0]["tools"], "Changed toolchain or profile")
    builds = {row["label"]:row for row in new[1:]}
    require(len(builds)==len(new)-1==6 and set(builds) == {r["label"] for r in old[1:]}, "Missing platform")
    for label,row in builds.items():
        require(is_hash(row["sha256"]) and row["exit"] == 0 and row["image_override"] is None,
                "Build error or guest override")
        if not label.startswith("macos-"):
            log = (DIR/"platforms"/(label+".txt")).read_text()
            require(row["sha256"] in log and "BOLT-PORTABLE-PASS" in log and
                    "Private continuation under fresh grants and checks passed" in log, "Missing smoke report")
    binaries = dict(zip(ARMS,[next(r["sha256"] for r in rows[1:] if r["label"] == "linux-x86_64")
                               for rows in (old,new)]))
    require(binaries["control"] != binaries["candidate"], "Identical binaries")
    host = json.loads((DIR/"platforms/native-linux.json").read_bytes())
    client = json.loads((DIR/"codex-client.json").read_bytes())
    require(host["binary_sha256"] == binaries["candidate"] == client["binary_sha256"]
            and host["bh_version"] == "5.0.0-alpha.4" and len(host["passed"]) == 11
            and client["first_failure"] == ["unit"] and client["task_status"] == "verified"
            and client["sequence"] == ["bolt_start","bolt_inspect","bolt_change","bolt_change"]
            and client["decisions"] == client["checks"] == 3 and client["edits"] == 2
            and not client["inference_requested"] and not client["credentials_supplied"]
            and not client["checkout_changed"], "Client or host check mismatch")
    for profile in ("default","checkpoint"):
        tests = (DIR/f"rust-{profile}.txt").read_text()
        counts = re.findall(r"test result: ok\. (\d+) passed; 0 failed; (\d+) ignored;", tests)
        require(sum(int(n) for n,_ in counts)==62 and sum(int(i) for _,i in counts)==1,
                "Incomplete Rust results")
    require("test guest::profile::multi_file_profiles ... ok" in (DIR/"guest-imports.txt").read_text(),
            "Missing guest smoke test")
    sanitizer = (DIR/"archive-test.txt").read_text()
    require("newc subset passed" in sanitizer and sha(ROOT/"tests/archive.c") in sanitizer and
            sha(ROOT/"guest/archive.h") in sanitizer, "Archive fixture or decoder changed")
    probes = json.loads((DIR/"guest-probes.json").read_bytes())
    require(probes["binary"] == binaries["candidate"] and probes["distinct_random_samples"] == 2
            and probes["script"] == sha(ROOT/"scripts/check_checkpoint.py") and
            [(t["status"],t["guest_attempts"]) for t in probes["trials"]] ==
            [("verified",2),("failed",2),("partial",1),("partial",1)], "Missing guest boundary checks")
    syncs = json.loads((DIR/"syncs/report.json").read_bytes())
    require(syncs["script"] == sha(ROOT/"scripts/check_syncs.py"), "Sync trial changed")
    checkers, witnesses, runners = {}, {}, {}
    for arm,pin,total in zip(ARMS, ("COLD_IMAGE","CHECKPOINT_IMAGE"), (10,8)):
        source = (ROOT/"src/guest.rs").read_text()
        runners[arm], = re.findall(r'const '+pin+r': &str =\s*"(sha256:[a-f0-9]{64})";',source)
        trace = events("optimization/syncs/"+arm+".jsonl","verified",0)
        outcome = trace[-1]["receipt"]
        proof = syncs[arm]
        checkers[arm] = outcome["checker"]
        grades = [e["data"] for e in trace if e.get("operation") == "evidence"]
        require(proof["binary"] == binaries[arm] and proof["calls"] == ["fsync"]*total and
                outcome["task"] == proof["task"] and outcome["candidate"] == proof["revision"] and
                outcome["patch_digest"] == proof["patch"] and outcome["base"] == proof["base"] and
                [x["failures"] for x in grades] == [[],["new"],[]] and
                not outcome["host_changes"] and not outcome["unresolved_effects"], "Sync measurement mismatch")
        witnesses[arm] = [x["observed_digest"] for x in grades]
    require(checkers["candidate"] == client["checker"] != checkers["control"] and
            all(t["checker"] == checkers["candidate"] and t["runner"] == runners["candidate"]
                for t in probes["trials"]) and witnesses["control"] == witnesses["candidate"] and
            all(syncs["control"][k] == syncs["candidate"][k] for k in ("base","patch","revision")),
            "Mismatched proof or checker")
    names = ["Cargo.toml","Cargo.lock","build.rs","guest/suite.py","guest/suite.mjs"]
    names += [p.relative_to(ROOT).as_posix() for p in (ROOT/"src").rglob("*") if p.is_file()]
    source = {name:(ROOT/name).read_bytes() for name in names}
    identity, expected = check_fingerprint(source,runners["candidate"],True)
    require(checkers["candidate"] == expected, "Checker does not belong to these sources")
    if (ROOT/"BUILD.json").is_file():
        manifest = json.loads((ROOT/"BUILD.json").read_bytes())
        if manifest.get("checkpoint"):
            require(manifest["checker"] == expected and manifest["checker_source"] == identity
                    and manifest["executables"]["linux-x86_64"]["sha256"] == binaries["candidate"],
                    "Unmatched distribution metadata")
    suites = {name:{arm:suite_id(name,checkers[arm]) for arm in ARMS} for name in CASES}
    return dict(binaries=binaries, checkers=checkers, runners=runners, syncs=syncs, suites=suites,
                observed=witnesses["candidate"], codex_version=client["codex"])


def local_result(name, row, support):
    arm = row["arm"]
    require((row["status"],row["decisions"],row["checks"]) == LOCAL_RULES[name], "Unexpected local flow")
    if name == "doctor":
        require(row["observable"] == ["linux-x86_64",True,True] and row["task"] is None,
                "Unexpected capabilities")
        return
    if name not in ("small","context"):
        require(row["checker"] == support["checkers"][arm], "Mismatched local checker")
    if name == "ask":
        literal = b"export const value111 = (x: number) => x + 111 + 69.5;\n"
        require(row["observable"] == ["support/module59.ts",112,digest("bolt.span/1",literal)]
                and row["revision"] is None and row["to_eligible_us"] is None, "Stale reference")
    elif name == "reads":
        expected = [digest("bolt.span/1",b"".join(
            f"export const value{k:03} = (x: number) => x + {k:03} + {10+i}.5;\n".encode()
            for k in range(200))) for i in range(9)]
        require(row["observable"] == expected and row["revision"] is None, "Stale repeated reading")
    elif name == "codex":
        times = [row[k] for k in ("discovery_us","thread_us","tools_us","shutdown_us")]
        require(row["codex_version"] == support["codex_version"] and len(row["roundtrips_us"])==4
                and 0 <= row["process_us"]-sum(times) <= 3 and min(times)>0
                and 0 <= row["to_terminal_us"]-sum(times[:3]) <= 2
                and all(t>0 for t in row["roundtrips_us"]) and sum(row["roundtrips_us"]) <= row["tools_us"],
                "Invalid client timing")
        # The client fixture checks new, old, retained. The sync fixture
        # checks old, new, retained. Their three count vectors run in reverse.
        require(row["observable"] == support["observed"][::-1], "Different Codex observation")
    else:
        proof = support["syncs"][arm]
        require(row["patch"] == proof["patch"] and row["observable"] ==
                (support["observed"][::2] if name in ("review","text") else support["observed"]),
                "Different text repair")
        if name in ("small","text"):
            require(row["base"] == proof["base"] and row["revision"] == proof["revision"], "Wrong text input")
        if name == "review":
            require(row["setup_us"] > 0 and "controller_us" not in row, "Review timing mixed with repair")


def guest_result(name, row, support, ref):
    arm = row["arm"]
    require(row["status_code"] == GUEST_CODES[row["status"]] and row["runner"] == support["runners"][arm]
            and row["checker"] == support["checkers"][arm] and row["contract"] == support["suites"][name][arm]
            and row["guest_profile"] == (None if arm=="control" else "linux-amd64/qemu-checkpoint/1"),
            "Invalid or unaccounted guest result")
    require(len(row["spans"]) == row["checks"] <= 2 and row["guest_attempts"] <= 2
            and row["decisions"] <= (3 if name=="agent" else 0), "Unexpected retry or skipped attempt")
    if row["status"] != "verified":
        require(row["reasons"] and row["to_eligible_us"] is None, "Unexplained guest failure")
        if name == "typescript" and row["status"] == "blocked" and row["pair"] >= 12:
            audit_blocked(name,row,ref)
        return
    before, after = ref["before"], ref["after"]
    require(not row["reasons"] and row["checks"] == row["guest_attempts"] == 2 and
            row["decisions"] == (3 if name=="agent" else 0) and row["patch"] == ref["patch_digest"] and
            row["observable"] == [g["observed_digest"] for g in (before,after)] and
            row["inventory"] == [g["example"]["inventory"] for g in (before,after)] and
            row["check_count"] == [g["total"] for g in (before,after)] and row["skips"] == [0,0] and
            row["failures"] == [[],[]], "Missing guest assertion or patch mismatch")
    spans = row["spans"]
    require([s["operation"] for s in spans] == ["baseline","candidate"] and
            sum(s["duration_us"] for s in spans) <= row["controller_us"], "Overlapping serial checks")
    for s in spans:
        m = s["metrics"]
        require(m["command_exit"] == m["driver_exit"] == 0 and not m["truncated"]
                and 0 < m["qemu_elapsed_us"] <= s["duration_us"] and
                m["guest_driver_us"] > 0 and m["qemu_cpu_us"] > 0, "Incomplete guest measurement")
    require(row["qemu_peak_kib"] == max(s["metrics"]["qemu_rss_kib"] for s in spans) and
            row["worker_peak_kib"] == max(s["metrics"]["worker_rss_kib"] for s in spans),
            "Incorrect memory attribution")



def audit_blocked(name, row, reference):
    """Check retained negative evidence without re-running the guest or inferring a cause."""
    filename = f"optimization/blocked/{name}-{row['arm']}-{row['pair']}.jsonl"
    trace = events(filename,"blocked",2)
    r = trace[-1]["receipt"]
    require(all(r[key]==row[key] for key in
                ("task","base","started_ms","runner","checker","contract","reasons","status")) and
            r["elapsed_us"]==row["controller_us"] and r["candidate"]==row["revision"] and
            r["patch_digest"]==row["patch"] and r["exit"]==2 and r["first_eligible_us"] is None and
            not r["unresolved_effects"] and not r["host_changes"] and
            r["usage"]["api_key_calls"]==r["usage"]["codex_invocations"]==0,
            "The blocked receipt disagrees with the measured attempt")
    attempts = [e["data"] for e in trace if e.get("operation")=="timing"
                and e["data"]["operation"] in ("baseline","candidate")]
    require(0 < len(attempts)==len(row["spans"])==r["usage"]["guest_attempts"] and
            attempts[-1]["outcome"]=="Blocked" and r["after"] is None,
            "Lost or contradictory check on a blocked attempt")
    for span,attempt in zip(row["spans"],attempts):
        require(span["operation"]==attempt["operation"] and span["metrics"]==attempt["metrics"] and
                span["duration_us"]==attempt["finish_us"]-attempt["start_us"],
                "Unmatched guest trace on a blocked attempt")
    require(row["observable"]==([] if not r["before"] else [reference["before"]["observed_digest"]])
            and (not r["before"] or r["before"]["observed_digest"]==row["observable"][0]),
            "Invented candidate grade or changed baseline on a blocked attempt")


def audit_continuation(name, data):
    """Account for the one lost controller in this particular published series."""
    final = data[-1]
    if name != finish_trial.CASE:
        require("continuation" not in final, "Unexpected interruption")
        return None
    for file, expected in {
            "journal.b64": "130a491ff023242283b51685bef0d7096881bb188eca6c538471740ee5415688",
            "guest.jsonl": "2b518b27c57bf05c06cfcd5e709ab475b7aa98bd16745d27e98b766b47ae758d",
            "explain.jsonl": "f5f51daea0b5d92b4615167bc11474221c94eb7ca2c8655b3972ce9e5f196cb2",
    }.items():
        require(sha(finish_trial.LAB/file) == expected, "Different interruption record")
    prefix = finish_trial.preserved()
    require(data[:len(prefix)] == prefix, "Changed or omitted interrupted attempt")
    blocked = {f"{name}-{r['arm']}-{r['pair']}.jsonl" for r in data[1:-1]
               if r["status"]=="blocked" and r["pair"]>=12}
    require(f"{name}-control-20.jsonl" in blocked and
            blocked == {f.name for f in (DIR/"blocked").glob(f"{name}-*.jsonl")},
            "A blocked outcome was dropped or its trace is missing")
    details = final.get("continuation", {})
    require(details.get("prefix") == finish_trial.PREFIX and details.get("first_pair") == 12 and
            details.get("program") == sha(ROOT/"scripts/finish_trial.py"), "Missing continuation record")
    events = read(finish_trial.LAB/"guest.jsonl")
    raw = b"".join((json.dumps(r,sort_keys=True,separators=(",",":"))+"\n").encode() for r in data[:-1])
    require(details.get("raw_sha256")==hashlib.sha256(raw).hexdigest(), "Shortened series differs from captured prefix")
    require(details.get("completed_through") == TS_LIMIT and details.get("shortened") is True and
            data[25]["pair"] == 12 and data[0]["start"]["time_ns"] < events[0]["timeNano"]
            < events[-1]["timeNano"] < data[25]["started_ms"]*1_000_000
            < data[-2]["started_ms"]*1_000_000 < final["end"]["time_ns"], "Inconsistent continuation time")
    return prefix[-1]


def audit_pairs(name, data, support):
    header, *samples, final = data
    count = TS_LIMIT if name == "typescript" else 100
    require(header["schema"] == "bolt.paired/1" and name == header["case"] and
            header["pairs"] == 100 and len(samples) == 2*(count+1) and
            header["binaries"] == support["binaries"] and header["seed"] == 5164 and
            header["timeout_s"] == (TIMEOUT if name in CASES else 600) and
            header["arch"] == "x86_64" and header["os"] == "Linux"
            and header["start"]["time_ns"] < final["end"]["time_ns"], "Wrong workload or missing trials")
    require(header["project"] == project_hash(name), "Input tree does not match the recorded fixture")
    require(header["benchmark_sha256"] == sha(ROOT/"scripts/compare.py") and
            header["fixture_sha256"] == sha(ROOT/"scripts/measure_cli.py"), "Trial code changed")
    if name == "codex":
        require(header["client_sha256"] == sha(ROOT/"scripts/check_codex.py") and
                is_hash(header["codex_sha256"]), "Wrong client")
    if name in CASES:
        _,_,_,patch,reference = CASES[name]
        require(header["patch_sha256"] == sha(EVIDENCE/patch/"change.patch"),"Different input patch")
        ref = read(EVIDENCE/"release"/(reference+".jsonl"))[-1]["receipt"]
    elif name == "reads":
        require(header["ts_bytes"] == 99000, "Incorrect read scope")
    elif name != "codex":
        require(header["ts_bytes"] == (369651 if name in ("context","ask","review") else 51),
                "Incorrect working set")
    order = [i%2 for i in range(header["pairs"])]
    random.Random(header["seed"]).shuffle(order)
    loss = audit_continuation(name, data)
    accepted = set()
    tasks = set()
    for i,first in enumerate([0]+order[:count]):
        for pos,arm in enumerate(ARMS[::-1] if first else ARMS):
            row = samples[i*2+pos]
            require((row["arm"],row["position"],row["pair"]) == (arm,pos,i)
                    and row["warmup"] is (i==0), "Duplicate or reordered arm")
            if name not in ("small","context","doctor"):
                require(isinstance(row.get("task"),str), "Missing task ID")
            if "task" in row and row["task"] is not None:
                require(row["task"] not in tasks and re.fullmatch("[0-9a-f]{32}", row["task"]), "Duplicate task")
                tasks.add(row["task"])
            if loss is not None and row == loss:
                continue
            require("interrupted" not in row and type(row.get("process_us")) is int
                    and row["process_us"] > 0, "Unexpected interruption or missing elapsed time")
            if name in LOCAL:
                local_result(name,row,support)
            else:
                guest_result(name,row,support,ref)
            if row["status"] in SUCCESS and name not in ("doctor","review"):
                require(all(type(row.get(k)) is int and row[k]>0 for k in ("pss_sample_kib","hwm_kib")),
                        "Missing controller memory observation")
            for field in ("qemu_peak_kib","worker_peak_kib","client_hwm_kib"):
                if row.get(field) is not None:
                    require(type(row[field]) is int and row[field]>0,"Invalid memory observation")
            if "controller_us" in row:
                require(0 < row["controller_us"] <= row["process_us"] and
                        (row["to_eligible_us"] is None or 0 < row["to_eligible_us"] <= row["controller_us"]),
                        "Invalid timer bounds")
            if row["status"] in SUCCESS:
                if row["status"] == "verified":
                    require(is_hash(row["base"]) and is_hash(row["revision"]) and is_hash(row["patch"])
                            and row["base"] != row["revision"] and
                            (name == "review" or row["to_eligible_us"]), "Missing accepted revision")
                accepted.add((row["base"],row["patch"],row["revision"],tuple(row["observable"])))
    require(len(accepted) <= 1, "Different outputs across attempts")
    calculated = summary(samples[2:])
    require(calculated == final["summary"], "Summary does not match all charged attempts")
    for arm,values in calculated.items():
        rows = [r for r in samples[2:] if r["arm"] == arm]
        successful = sorted(r["process_us"] for r in rows if r["status"] in SUCCESS)
        elapsed = sum(successful)+(count-len(successful))*header["timeout_s"]*1_000_000
        require(values["charged_us"] == elapsed and values["attempts"] == len(rows) == count,
                "Wrong failure charge")
        observed = count - int(loss is not None and loss["arm"] == arm)
        require(values["all_elapsed_us"]["n"] == observed, "Unobserved time in latency distribution")
        stats = values["process_us"]
        if successful:
            n = len(successful)
            require(stats == dict(n=n,p50=successful[(n-1)//2],p95=successful[(95*n-1)//100]),
                    "Incorrect latency quantile")
        else:
            require(stats is None, "Reported latency without an accepted result")
    return calculated


def audit_capture(name, data):
    for row in data[1:3]:
        file = f"optimization/warmup/{name}/"+row["arm"]
        r = events(file+".jsonl", row["status"],row["status_code"])[-1]["receipt"]
        trace = events(file+".trace.jsonl",row["status"],row["status_code"])
        require(trace[-1]["receipt"] == r and r["task"] == row["task"]
                and not r["host_changes"] and not r["unresolved_effects"] and
                r["usage"]["codex_invocations"] == r["usage"]["api_key_calls"] == 0
                and r["runner"] == row["runner"] and r["checker"] == row["checker"] and
                r["elapsed_us"] == row["controller_us"] and r["contract"] == row["contract"] and
                r["candidate"] == row["revision"] and r["patch_digest"] == row["patch"],
                "Warm-up report mismatch")
        checks = [e["data"]["metrics"] for e in trace if e.get("operation") == "timing" and
                  e["data"]["operation"] in ("baseline","candidate")]
        require([s["metrics"] for s in row["spans"]] == checks, "Lost warm-up trace")


def audit_lanes(support):
    import check_lanes as fixture
    fixture.expectations()
    root = DIR/"lanes"
    check = root/"checks"
    meta = json.loads((check/"report.json").read_bytes())
    contract, hashes, count = check_examples.expected(fixture.CONTRACT,support["checkers"]["candidate"])
    require(meta["binary"] == support["binaries"]["candidate"] and
            meta["checker"] == support["checkers"]["candidate"] and
            meta["script"] == sha(ROOT/"scripts/check_lanes.py") and
            meta["source"] == sha(fixture.FIXTURE/"graph.py") and meta["contract"] == sha(fixture.CONTRACT),
            "Mismatched lane fixture")
    receipts = {}
    for label in ("clear","mutate","correct","scripted","stale","agent"):
        folder = root if label=="agent" else check
        path = (folder/label).relative_to(EVIDENCE).as_posix()
        rows = read(folder/(label+".jsonl"))
        r = receipts[label] = fixture.inspect_outcome(rows,label)
        events(path+".jsonl",r["status"],r["exit"])
        require(r["checker"] == meta["checker"] and r["runner"] == support["runners"]["candidate"] and
                r["contract"]==contract and count==6 and (label=="agent" or meta["tasks"][label]==r["task"]),
                "Different checker, contract or task")
        if label!="stale":
            require(r["before"]["observed_digest"]==hashes["before"], "Unexpected lane baseline")
        if label in ("correct","scripted","agent"):
            trace = events(path+".trace.jsonl","verified",0)
            require(trace[-1]["receipt"] == r and r["after"]["observed_digest"]==hashes["after"],
                    "Agent trace or observations mismatch")
    for label in ("scripted","agent"):
        require(all(receipts[label][key] == receipts["correct"][key] for key in
                    ("base","contract","candidate","before","after","patch_digest")), "Different delivered patch")
    require(all((r["base"],r["contract"]) ==
                (receipts["correct"]["base"],receipts["correct"]["contract"]) for r in receipts.values()),
            "Different acceptance contract")
    require(len({r["task"] for r in receipts.values()})==6, "Reused lane trial")
    require(len({r["candidate"] for r in receipts.values() if r["candidate"]}) == 3,
            "Expected distinct wrong candidates")
    from check_evidence import bundle
    bundle("optimization/lanes/patch",receipts["agent"])
    require((root/"patch/change.patch").read_bytes() == (fixture.FIXTURE/"correct.patch").read_bytes(),
            "Scripted patch and session export bytes differ")



def audit_exhausted_example(data,support,receipt,trace):
    """The additional TypeScript control has no candidate observation."""
    r=receipt
    base,revision,patch=check_examples.target(data)
    checker=support["checkers"]["control"]
    contract,hashes,n=check_examples.expected(ROOT/"examples/catalog/acceptance.json",checker)
    require(r["task"]=="56afd1084b43dbe528704ce0419deb49" and r["status"]=="exhausted" and
            r["exit"]==3 and r["checker"]==checker and r["runner"]==support["runners"]["control"] and
            (r["base"],r["candidate"],r["patch_digest"])==(base,revision,patch) and r["contract"]==contract and
            r["reasons"]==[dict(status="exhausted",reason="The local guest operation exceeded its wall-time limit.")] and
            not r["host_changes"] and not r["unresolved_effects"] and r["after"] is None and
            r["usage"]["guest_attempts"]==r["usage"]["checks"]==2 and r["usage"]["decisions"]==0 and
            r["usage"]["api_key_calls"]==r["usage"]["codex_invocations"]==0 and
            r["first_eligible_us"] is None and r["before"]["observed_digest"]==hashes["before"] and
            r["before"]["passed"]==r["before"]["total"]==n==7 and not r["before"]["skips"] and
            trace[-1]["receipt"]==r,"Missing timeout or unsupported claim on the TypeScript control")
    outcomes=[(e["data"]["operation"],e["data"]["outcome"]) for e in trace
              if e.get("operation")=="timing" and e["data"]["operation"] in ("baseline","candidate")]
    require(outcomes==[("baseline","complete"),("candidate","Budget exhausted")],"Missing guest timeout")


def audit_examples(name, data, support):
    tasks = set()
    for arm in ARMS:
        path=f"optimization/examples/{name}-{arm}"
        if name=="typescript" and arm=="control":
            receipt=events(path+".jsonl","exhausted",3)[-1]["receipt"]
            audit_exhausted_example(data,support,receipt,events(path+".trace.jsonl","exhausted",3))
        else:
            receipt = verified(path+".jsonl",0,check_examples.SIZES[name])
            check_examples.verify(name,arm,receipt,support,data)
        tasks.add(receipt["task"])
    require(len(tasks)==2,"Reused task from the other build")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case",choices=ORDER,action="append", help="Check a subset of paired files")
    args = parser.parse_args()
    support = audit_support()
    print("Preview platform checks, guest probes, client, sync counts and Rust reports matched")
    if not args.case:
        audit_lanes(support)
        print("Stale-link examples, negative controls, independent check and private export matched")
    for name in args.case or ORDER:
        data = read(DIR/(name+".jsonl"))
        values = audit_pairs(name,data,support)
        if name in CASES:
            audit_capture(name,data)
            if not args.case:
                audit_examples(name,data,support)
        description = []
        for arm in ARMS:
            r = values[arm]
            n = r["verified"]+r.get("answered",0)
            ms = f"{r['process_us']['p50']/1000:.3f} ms" if n else "no successes"
            description.append(f"{arm} {n}/{r['attempts']} {ms}")
        print(name, *description, sep=" · ")


if __name__ == "__main__":
    main()
