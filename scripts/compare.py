#!/usr/bin/env python3
"""Paired local experiments on bundled fixtures. No provider or host project execution."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import shutil
import subprocess
import sys
import tempfile
import time

from measure_cli import fixture, pressure, require, trial
from check_codex import probe

ROOT = Path(__file__).resolve().parents[1]
CASES = {
    # project, selection, suite, exported patch, independently recorded behavior
    "python": ("checkout", "shop", "tests/test_checkout.py", "release/python-patch", "python-fix"),
    "javascript": ("web", "src", "tests/routes.test.mjs", "release/web-patch", "js-check"),
    "typescript": ("catalog", "src", "src/search.test.ts", "mcp-session/catalog-patch", "ts-check"),
}
CASES["agent"] = CASES["python"]
LOCAL = ("small", "context", "text", "ask", "review", "doctor", "codex", "reads")
SUCCESS = ("verified", "answered")
ARMS = ("control", "candidate")
TIMEOUT = 180


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tree(project):
    return {path.relative_to(project).as_posix(): (sha(path), path.stat().st_mode)
            for path in sorted(project.rglob("*")) if path.is_file()}


def environment():
    def read(name):
        p = Path(name)
        return p.read_text().strip() if p.exists() else None
    return dict(pressure=pressure(), cpu=read("/sys/fs/cgroup/cpu.stat"),
                memory_events=read("/sys/fs/cgroup/memory.events"),
                memory_limit=read("/sys/fs/cgroup/memory.max"), io=read("/sys/fs/cgroup/io.stat"),
                load=os.getloadavg() if hasattr(os, "getloadavg") else None,
                time_ns=time.time_ns())


def terminal(stdout, task=None):
    events = list(map(json.loads, stdout.splitlines()))
    require(events and all(e.get("schema") == "bolt.event/1" and e["seq"] == i+1 and
                           e["task"] == (task or events[0]["task"]) and
                           (e["event"] == "terminal") == (i+1 == len(events))
                           for i,e in enumerate(events)), "Incomplete or inconsistent stream")
    return events


def scripted_fix():
    # Replay the three public operations on the Python repair. No client waits.
    actions = [
        dict(op="inspect", path="shop/pricing.py"),
        dict(op="inspect", path="shop/shipping.py"),
        dict(op="change", base="r0", edits=[dict(
            span="s1", old="max(0, merchandise + delivery_fee(merchandise) - voucher_cents)",
            new="max(0, merchandise - voucher_cents) + delivery_fee(merchandise)")]),
    ]
    return b"".join(json.dumps(action).encode("utf-8")+b"\n" for action in actions)


def guest(binary, project, state, name, capture=None):
    _, scope, test, patch, reference = CASES[name]
    patch_file = ROOT/"evidence"/patch/"change.patch"
    expected = json.loads((ROOT/"evidence/release"/f"{reference}.jsonl")
                          .read_bytes().splitlines()[-1])["receipt"]
    base = [binary, "--state", state, "--json"]
    selection = ["--base", project, "--test", test, "--timeout", str(TIMEOUT)]
    if name == "agent":
        cmd = base + ["fix", "Restrict vouchers to merchandise", "--provider", "session",
                      "--file", "shop/pricing.py", "--read", "shop/shipping.py"] + selection
        client = scripted_fix()
    else:
        cmd = base + ["check", "--scope", scope, "--patch", patch_file] + selection
        client = b""
    start = time.monotonic_ns()
    p = subprocess.run(cmd, input=client, capture_output=True, timeout=TIMEOUT+60)
    elapsed = (time.monotonic_ns()-start)//1000
    events = terminal(p.stdout)
    last = events[-1]
    r = last["receipt"]
    require(last["exit"] == r["exit"] == p.returncode and r["status"] == last["status"] and
            not r["host_changes"] and not r["unresolved_effects"] and
            r["provider"] == ("session" if client else "none") and
            r["usage"]["decisions"] == sum(e["event"] == "decision_required" for e in events) and
            r["usage"]["decisions"] <= (3 if client else 0) and
            r["usage"]["api_key_calls"] == r["usage"]["codex_invocations"] == 0,
            f"Unsafe or unknown outcome. Inspect task {r['task']} before another dispatch.")
    # Reading the completed trace is outside the timed interval. No tool is replayed.
    explained = subprocess.run(base+["explain",r["task"]], stdin=subprocess.DEVNULL,
                               capture_output=True, timeout=30)
    trace = terminal(explained.stdout, r["task"])
    require(trace[-1].get("receipt") == r and explained.returncode == p.returncode,
            "The durable receipt changed during readback")
    if capture is not None:
        # Public fixtures only. Save the first result even when it is unverified.
        with capture.with_suffix(".jsonl").open("xb") as dst:
            dst.write(p.stdout)
        with capture.with_suffix(".trace.jsonl").open("xb") as dst:
            dst.write(explained.stdout)
    spans = [x["data"] for x in trace if x.get("operation") == "timing"]
    vm = [s for s in spans if s["operation"] in ("baseline", "candidate")]
    checks = [x["data"] for x in events if x.get("operation") == "evidence"]
    good = p.returncode == 0
    if good:
        require(r["status"] == "verified" and r["usage"]["guest_attempts"] ==
                r["usage"]["checks"] == len(vm) == 2 and r["usage"]["edits"] == 1 and
                r["usage"]["decisions"] == (3 if client else 0) and
                [s["operation"] for s in vm] == ["baseline", "candidate"] and
                checks == [r["before"], r["after"]] and r["base"] != r["candidate"] and
                not r["reasons"] and r["patch_digest"] == expected["patch_digest"],
                "Missing required checks or changed patch")
        for key,rev,s in zip(("before","after"),("base","candidate"),vm):
            observed = r[key]
            require(observed["revision"] == r[rev] == s["revision"] and
                    observed["contract"] == r["contract"] and
                    observed["passed"] == observed["total"] == expected[key]["total"] and
                    not observed["skips"] and not observed["failures"] and
                    observed["example"] == expected[key]["example"] and
                    observed["observed_digest"] == expected[key]["observed_digest"] and
                    s["outcome"] == "complete" and not s["metrics"]["truncated"] and
                    s["metrics"]["command_exit"] == s["metrics"]["driver_exit"] == 0,
                    "Evidence differs from the frozen release observations")
    return dict(process_us=elapsed, controller_us=r["elapsed_us"],
                to_eligible_us=r["first_eligible_us"], revision=r["candidate"], base=r["base"],
                patch=r["patch_digest"], checks=r["usage"]["checks"], status=r["status"],
                task=r["task"], runner=r["runner"], checker=r["checker"], reasons=r["reasons"],
                contract=r["contract"], inventory=[g["example"].get("inventory") if g["example"]
                                                  else None for g in checks],
                status_code=p.returncode, check_count=[g["total"] for g in checks],
                skips=[g["skips"] for g in checks], failures=[g["failures"] for g in checks],
                guest_profile=r.get("guest_profile"), started_ms=r["started_ms"],
                host_available_mib=r["memory"]["host_available_start_mib"],
                guest_attempts=r["usage"]["guest_attempts"], decisions=r["usage"]["decisions"],
                observable=[check["observed_digest"] for check in checks],
                pss_sample_kib=r["memory"]["controller_pss_peak_sample_kib"],
                hwm_kib=r["memory"]["controller_vmhwm_estimate_kib"],
                qemu_peak_kib=r["memory"]["qemu_peak_rss_kib"],
                worker_peak_kib=r["memory"]["guest_worker_peak_rss_kib"],
                spans=[dict(operation=s["operation"], duration_us=s["finish_us"]-s["start_us"],
                            controller_cpu_us=s["controller_cpu_us"], metrics=s["metrics"])
                       for s in vm])


def client_run(exe, binary):
    sample = {}
    report = probe(exe,binary,sample)
    r = sample["receipt"]
    require(report["task_status"] == "verified" and not report["inference_requested"] and
            not report["credentials_supplied"] and not report["checkout_changed"]
            and r["usage"]["guest_attempts"] == 0, "Unexpected client action")
    # Version lookup and setup of the test files are outside the timer. Retain
    # the entire client lifetime and its segments, including clean shutdown.
    def span(start, end):
        return (sample[end+"_ns"]-sample[start+"_ns"])//1000
    return dict(process_us=span("start","exit"), discovery_us=span("start","discovered"),
                thread_us=span("discovered","ready"), tools_us=span("ready","finish"),
                shutdown_us=span("finish","exit"), roundtrips_us=sample["roundtrips_us"],
                to_terminal_us=span("start","finish"), codex_version=report["codex"],
                client_hwm_kib=sample["client_hwm_kib"],
                controller_us=r["elapsed_us"], to_eligible_us=r["first_eligible_us"],
                pss_sample_kib=r["memory"]["controller_pss_peak_sample_kib"],
                hwm_kib=r["memory"]["controller_vmhwm_estimate_kib"], task=r["task"],
                base=r["base"], revision=r["candidate"], patch=r["patch_digest"],
                checker=r["checker"], checks=report["checks"], decisions=report["decisions"],
                status=r["status"], observable=sample["observable"])


def reading_fixture(project):
    project.mkdir()
    for file in range(9):
        (project/f"input{file}.ts").write_bytes(b"".join(
            f"export const value{k:03} = (x: number) => x + {k:03} + {10+file}.5;\n".encode()
            for k in range(200)))


def portable(binary, project, state, name):
    base = [binary, "--state", state, "--json"]
    expected = None
    client = b""
    setup = None
    if name == "doctor":
        command = ["doctor"]
    elif name == "ask":
        command = ["ask", "Where is the specific offset added?", "--provider", "session",
                   "--read", "label.ts", "--context", "support"]
        actions = [dict(op="inspect", path="", query="x + 111 + 69.5"),
                   dict(op="inspect", path="support/module59.ts", start=112, end=112),
                   dict(op="finish", answer="In the last module.", refs=["s1"])]
        client = b"".join(json.dumps(a).encode()+b"\n" for a in actions)
    elif name == "reads":
        command = ["ask", "Locate all nine offset tables", "--provider", "session", "--context", "."]
        actions = [dict(op="inspect", path=f"input{i}.ts", start=1, end=200) for i in range(9)]
        actions.append(dict(op="finish", answer="Each module exports its own table.",
                            refs=[f"s{i+1}" for i in range(9)]))
        client = b"".join(json.dumps(a).encode()+b"\n" for a in actions)
    elif name == "text":
        patch = state.with_suffix(".patch")
        patch.write_bytes(b'--- a/label.ts\n+++ b/label.ts\n@@ -1,2 +1,2 @@\n'
                          b'-export const ink = "Grey";\n+export const ink = "Gray";\n'
                          b' export const mark = 42;\n')
        command = ["check", "--file", "label.ts", "--contract", "checks.json", "--patch", patch]
    elif name == "review":
        # The previous private fix has its own timing and memory observations.
        # Do not attribute its receipt counters to this fresh review process.
        setup = trial(binary,project,state,"fresh_handle",context=True)
        item, = state.glob("*.bolt")
        command = ["review", item.stem]
        expected = item.stem
    else:
        raise ValueError("Unknown local workload")
    start = time.monotonic_ns()
    p = subprocess.run(base+command, cwd=project, input=client, capture_output=True, timeout=30)
    elapsed = (time.monotonic_ns()-start)//1000
    if name == "doctor":
        info = json.loads(p.stdout)
        require(info["schema"] == "bolt.event/1" and info["seq"] == 1 and
                info["event"] == "terminal" and "task" not in info, "Unexpected readiness response")
        events = [info]
    else:
        events = terminal(p.stdout, expected)
    last = events[-1]
    status = "answered" if name in ("doctor","ask","reads") else "verified"
    require(p.returncode == last["exit"] == 0 and last["status"] == status, "Unexpected exit")
    row = dict(process_us=elapsed, task=last.get("task"), status=status, input_bytes=len(client),
               events_bytes=len(p.stdout), decisions=0, checks=0, base=None, revision=None, patch=None)
    if name == "doctor":
        got = last["result"]
        require(not got["inference"] and not got["host_apply"] and not got["api_key_route"]
                and got["text_checks"] and got["session"], "Unexpected capability")
        return dict(row,observable=[got[k] for k in ("host","session","text_checks")])
    r = last["receipt"]
    require(r["task"] == last["task"] and r["status"] == status and r["exit"] == 0
            and not r["unresolved_effects"] and not r["host_changes"] and not r["reasons"]
            and r["usage"]["codex_invocations"] == r["usage"]["api_key_calls"] ==
            r["usage"]["guest_attempts"] == 0, "Unsettled result")
    row.update(base=r["base"], revision=r["candidate"], patch=r["patch_digest"], checker=r["checker"])
    if setup:
        require(all(row[key] == setup[key] for key in ("base","revision","patch")) and
                [r[k]["observed_digest"] for k in ("before","after")] ==
                [setup["observable"][i] for i in (0,2)], "Stale or incomplete review")
        return dict(row, setup_us=setup["process_us"], observable=setup["observable"][::2])
    row.update(controller_us=r["elapsed_us"], to_eligible_us=r["first_eligible_us"],
               pss_sample_kib=r["memory"]["controller_pss_peak_sample_kib"],
               hwm_kib=r["memory"]["controller_vmhwm_estimate_kib"],
               decisions=r["usage"]["decisions"], checks=r["usage"]["checks"])
    if name == "reads":
        selected = [e["result"] for e in events if e["event"] == "observation"]
        require(len(selected) == len(r["references"]) == len(r["scope"]) == 9 and
                row["decisions"] == 10 and row["checks"] == r["usage"]["edits"] == 0 and
                r["candidate"] is None, "Wrong read count")
        for i,(seen,ref) in enumerate(zip(selected,r["references"])):
            path = f"input{i}.ts"
            body = (project/path).read_bytes()
            require(ref["path"] == seen["path"] == path and not seen["editable"] and
                    seen["text"].encode() == body and not seen["more"] and
                    ref["from"] == 0 and ref["to"] == len(body) and ref["revision"] == row["base"],
                    "Unexpected excerpt or reference")
        return dict(row,observable=[ref["content"] for ref in r["references"]])
    if name == "ask":
        search, inspected = [e["result"] for e in events if e["event"] == "observation"]
        ref, = r["references"]
        source = (project/"support/module59.ts").read_bytes()
        body = source.splitlines(keepends=True)[111]
        require(search["matches"] == 1 and not search["truncated"] and
                search["hits"][0]["path"] == inspected["path"] == ref["path"] == "support/module59.ts"
                and search["hits"][0]["line"] == ref["line"] == 112
                and source[ref["from"]:ref["to"]] == inspected["text"].encode() == body
                and not inspected["editable"] and ref["revision"] == r["base"] and
                len(r["scope"]) == 61 and r["usage"]["decisions"] == 3 and
                r["usage"]["edits"] == r["usage"]["checks"] == 0 and r["candidate"] is None,
                "Unexpected reference or operation")
        return dict(row,observable=[ref["path"],ref["line"],ref["content"]])
    checks = [e["data"] for e in events if e.get("operation") == "evidence"]
    require(checks == [r["before"],r["after"]] and r["base"] != r["candidate"] and
            r["usage"]["decisions"] == 0 and r["usage"]["edits"] == 1 and r["usage"]["checks"] == 2
            and all(v["passed"] == v["total"] == 3 and not v["failures"] and not v["skips"]
                    for v in checks), "Missing literal evidence")
    return dict(row,observable=[v["observed_digest"] for v in checks])


def distribution(values):
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    def rank(p):
        return values[(len(values)*p+99)//100-1]
    return dict(n=len(values), p50=rank(50), p95=rank(95))


def summary(samples):
    results = {}
    for arm in ARMS:
        rows = [x for x in samples if x["arm"] == arm]
        valid = [x for x in rows if x["status"] in SUCCESS]
        result = dict(attempts=len(rows), verified=sum(x["status"] == "verified" for x in valid),
                      all_elapsed_us=distribution(x["process_us"] for x in rows),
                      charged_us=sum(x["process_us"] if x["status"] in SUCCESS else
                                     TIMEOUT*1_000_000 for x in rows))
        if any(x["status"] == "answered" for x in valid):
            result["answered"] = sum(x["status"] == "answered" for x in valid)
        for field in ("process_us", "controller_us", "to_eligible_us", "pss_sample_kib",
                      "hwm_kib", "qemu_peak_kib", "worker_peak_kib"):
            result[field] = distribution(x.get(field) for x in valid)
        if any("tools_us" in x for x in valid):
            for key in ("discovery_us","thread_us","tools_us","shutdown_us","to_terminal_us","client_hwm_kib"):
                result[key] = distribution(x[key] for x in valid)
        results[arm] = result
    return results


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("control",type=Path)
    p.add_argument("candidate",type=Path)
    p.add_argument("--case", choices=LOCAL+tuple(CASES), required=True)
    p.add_argument("--codex", type=Path, help="Official native CLI for the offline client benchmark")
    p.add_argument("--pairs",type=int, required=True)
    p.add_argument("--seed",type=int, default=5164)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--keep-warmup", type=Path,
                   help="New folder for the first event stream and timing trace for each guest build")
    args = p.parse_args()
    require(1 <= args.pairs <= 1000, "Choose 1 to 1000 pairs")
    if args.keep_warmup:
        require(args.case in CASES, "Warm-up captures are for the guest fixtures")
        args.keep_warmup.mkdir(mode=0o700, exist_ok=False)
    binaries = {key:getattr(args,key).resolve(strict=True) for key in ARMS}
    cpu = Path("/proc/cpuinfo")
    model = next((s.partition(":")[2].strip() for s in cpu.read_text().splitlines()
                  if s.startswith("model name")), None) if cpu.exists() else None
    quota = Path("/sys/fs/cgroup/cpu.max")
    meta = dict(schema="bolt.paired/1", case=args.case, seed=args.seed, pairs=args.pairs,
                binaries={k:sha(v) for k,v in binaries.items()}, os=platform.system(),
                kernel=platform.release(), arch=platform.machine(), model=model,
                quota=quota.read_text().strip() if quota.exists() else None,
                cpus=os.cpu_count(), python=platform.python_version(), start=environment(),
                timeout_s=TIMEOUT if args.case in CASES else 600,
                workload="Serial fresh processes and state. One warm-up pair. Host filesystem caches shared. "
                         "No inference or human review. Each VM check starts two private guests.")
    if args.case == "codex":
        selected = args.codex or shutil.which("codex")
        require(selected, "A trusted Codex CLI is required")
        exe = Path(selected).resolve(strict=True)
        meta.update(codex_sha256=sha(exe), client_sha256=sha(Path(__file__).with_name("check_codex.py")),
                    workload="Official app-server start to exit. New empty home, ephemeral thread, MCP fix. "
                             "No inference, credentials, guest or human review. One warm-up pair.")
    rng = random.Random(args.seed)
    order = [i % 2 for i in range(args.pairs)]
    rng.shuffle(order)
    samples = []
    # A lost guest acknowledgement must remain available for reconciliation.
    with tempfile.TemporaryDirectory(prefix="bh-pair-") as tmp, args.out.open("x", encoding="utf-8") as dst:
        def emit(row):
            dst.write(json.dumps(row,sort_keys=True,separators=(",",":"))+"\n")
            dst.flush()
        root = Path(tmp)
        if args.case == "codex":
            # probe() creates and validates its own disposable checkout.
            project = root/"empty"
            project.mkdir()
        elif args.case == "reads":
            project = root/"code"
            reading_fixture(project)
        elif args.case in LOCAL:
            project = root/"code"
            fixture(project,context=args.case in ("context", "ask", "review"))
        else:
            project = ROOT/"examples"/CASES[args.case][0]
        original = tree(project)
        meta["project"] = hashlib.sha256(json.dumps(original,sort_keys=True).encode()).hexdigest()
        meta["ts_bytes"] = sum(f.stat().st_size for f in project.rglob("*.ts"))
        meta["benchmark_sha256"] = sha(Path(__file__))
        meta["fixture_sha256"] = sha(Path(__file__).with_name("measure_cli.py"))
        if args.case in CASES:
            meta["patch_sha256"] = sha(ROOT/"evidence"/CASES[args.case][3]/"change.patch")
        emit(meta)
        for i,first in enumerate([0]+order):
            completed = []
            for pos,arm in enumerate(ARMS[::-1] if first else ARMS):
                row = dict(pair=i,warmup=i==0,position=pos,arm=arm)
                binary = binaries[arm]
                state = root/f"state-{i}-{pos}"
                try:
                    require(sha(binary)==meta["binaries"][arm], "Benchmark executable changed")
                    if args.case in ("small", "context"):
                        row.update(trial(binary,project,state,"fresh_handle",context=args.case=="context"))
                        row.update(status="verified")
                    elif args.case == "codex":
                        row.update(client_run(exe,binary))
                    elif args.case in LOCAL:
                        row.update(portable(binary,project,state,args.case))
                    else:
                        capture = args.keep_warmup/arm if args.keep_warmup and not i else None
                        row.update(guest(binary,project,state,args.case,capture))
                    require(tree(project) == original, "Source changed during benchmarking")
                except BaseException:
                    if args.case in CASES and state.exists():
                        hold = Path(tempfile.mkdtemp(prefix="bh-interrupted-",dir=root.parent))/"state"
                        state.rename(hold)
                        print(f"Stopped. Private state preserved in {hold}",file=sys.stderr)
                    emit({**row,"interrupted":True})
                    raise
                emit(row)
                if row["status"] in SUCCESS:
                    completed.append(tuple(row[k] for k in ("base","patch","revision","observable")))
                if i:
                    samples.append(row)
            if len(completed)==2:
                require(completed[0]==completed[1], "Arms did not produce the same delivery")
        if args.case == "codex":
            require(sha(exe) == meta["codex_sha256"], "Client executable changed")
        totals = summary(samples)
        emit(dict(summary=totals,end=environment()))
        print(json.dumps(totals,sort_keys=True))


if __name__ == "__main__":
    main()
