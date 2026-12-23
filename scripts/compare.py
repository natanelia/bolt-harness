#!/usr/bin/env python3
"""Paired local experiments on bundled fixtures. No provider or host project execution."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import sys
import tempfile
import time

from measure_cli import fixture, pressure, require, trial

ROOT = Path(__file__).resolve().parents[1]
CASES = {
    # project, selection, suite, exported patch, independently recorded behavior
    "python": ("checkout", "shop", "tests/test_checkout.py", "release/python-patch", "python-fix"),
    "javascript": ("web", "src", "tests/routes.test.mjs", "release/web-patch", "js-check"),
    "typescript": ("catalog", "src", "src/search.test.ts", "mcp-session/catalog-patch", "ts-check"),
}
CASES["agent"] = CASES["python"]
LOCAL = ("small", "context")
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


def guest(binary, project, state, name):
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
        valid = [x for x in rows if x["status"] == "verified"]
        result = dict(attempts=len(rows), verified=len(valid),
                      all_elapsed_us=distribution(x["process_us"] for x in rows),
                      charged_us=sum(x["process_us"] if x["status"] == "verified" else
                                     TIMEOUT*1_000_000 for x in rows))
        for field in ("process_us", "controller_us", "to_eligible_us", "pss_sample_kib",
                      "hwm_kib", "qemu_peak_kib", "worker_peak_kib"):
            result[field] = distribution(x.get(field) for x in valid)
        results[arm] = result
    return results


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("control",type=Path)
    p.add_argument("candidate",type=Path)
    p.add_argument("--case", choices=LOCAL+tuple(CASES), required=True)
    p.add_argument("--pairs",type=int, required=True)
    p.add_argument("--seed",type=int, default=5164)
    p.add_argument("--out",type=Path,required=True)
    args = p.parse_args()
    require(1 <= args.pairs <= 1000, "Choose 1 to 1000 pairs")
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
        if args.case in LOCAL:
            project = root/"code"
            fixture(project,context=args.case=="context")
        else:
            project = ROOT/"examples"/CASES[args.case][0]
        original = tree(project)
        meta["project"] = hashlib.sha256(json.dumps(original,sort_keys=True).encode()).hexdigest()
        meta["ts_bytes"] = sum(f.stat().st_size for f in project.rglob("*.ts"))
        emit(meta)
        for i,first in enumerate([0]+order):
            completed = []
            for pos,arm in enumerate(ARMS[::-1] if first else ARMS):
                row = dict(pair=i,warmup=i==0,position=pos,arm=arm)
                binary = binaries[arm]
                state = root/f"state-{i}-{pos}"
                try:
                    require(sha(binary)==meta["binaries"][arm], "Benchmark executable changed")
                    if args.case in LOCAL:
                        row.update(trial(binary,project,state,"fresh_handle",context=args.case=="context"))
                        row.update(status="verified")
                    else:
                        row.update(guest(binary, project, state, args.case))
                    require(tree(project) == original, "Source changed during benchmarking")
                except BaseException:
                    if args.case in CASES and state.exists():
                        hold = Path(tempfile.mkdtemp(prefix="bh-interrupted-",dir=root.parent))/"state"
                        state.rename(hold)
                        print(f"Stopped. Private state preserved in {hold}",file=sys.stderr)
                    emit({**row,"interrupted":True})
                    raise
                emit(row)
                if row["status"]=="verified":
                    completed.append(tuple(row[k] for k in ("base","patch","revision","observable")))
                if i:
                    samples.append(row)
            if len(completed)==2:
                require(completed[0]==completed[1], "Arms did not produce the same delivery")
        totals = summary(samples)
        emit(dict(summary=totals,end=environment()))
        print(json.dumps(totals,sort_keys=True))


if __name__ == "__main__":
    main()
