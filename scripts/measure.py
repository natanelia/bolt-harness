#!/usr/bin/env python3
"""Local, randomized, paired measurements for the bundled, offline workload.

A sample includes spawning the CLI, VM setup, checks, durable receipt, printing,
and process exit. Image construction and building the binary are separate.
No live credentials or model calls. Keep failures and late deliveries.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import random
import shutil
import subprocess
import tempfile
import time


def read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def hardware():
    info = read("/proc/cpuinfo") or ""
    cpu = next((s.split(":", 1)[1].strip() for s in info.splitlines()
                if s.startswith("model name") and ":" in s), platform.processor())
    mem = read("/proc/meminfo") or ""
    return dict(machine=platform.machine(), kernel=platform.release(), os=platform.system(),
                cpu=cpu, cpus=os.cpu_count(), cpu_quota=read("/sys/fs/cgroup/cpu.max"),
                ram=next((l for l in mem.splitlines() if l.startswith("MemTotal:")), None),
                cgroup_limit=read("/sys/fs/cgroup/memory.max"),
                python=platform.python_version())


def pressure():
    stats = read("/sys/fs/cgroup/cpu.stat") or ""
    return dict(memory_current=read("/sys/fs/cgroup/memory.current"),
                cpu_pressure=read("/sys/fs/cgroup/cpu.pressure"),
                memory_pressure=read("/sys/fs/cgroup/memory.pressure"),
                cpu_throttled=next((s for s in stats.splitlines() if s.startswith("throttled_usec")), None),
                load=os.getloadavg() if hasattr(os, "getloadavg") else None)


def parse_lines(raw):
    events = [json.loads(line) for line in raw.splitlines()]
    if not events or [e.get("seq") for e in events] != list(range(1, len(events)+1)):
        raise ValueError("event sequence mismatch")
    if sum(e.get("event") == "terminal" for e in events) != 1 or events[-1].get("event") != "terminal":
        raise ValueError("no unique terminal event")
    return events[-1]


def trial(binary, scenario, state, lang, budget):
    with tempfile.TemporaryDirectory(dir=state) as session:
        args = [binary, "--state", str(Path(session)/"private"), "--json", "--timeout", str(budget)]
        if scenario == "demo":
            args.extend(["demo", "--via", "agent", "--language", lang])
        elif scenario == "preview":
            args.extend(["preview", "--example", "both-removed", "--language", lang])
        elif scenario == "ask":
            args.extend(["ask", "--base", str(Path(__file__).resolve().parents[1]/"examples"/lang),
                         "--path", {"python": "graph.py", "javascript": "graph.js",
                                    "typescript": "graph.ts"}[lang], "--query", "return"])
        else:
            args.append("doctor")
        sample = dict(pressure=pressure(), started_ms=time.time_ns() // 1_000_000)
        start = time.monotonic_ns()
        # bh owns the guest deadline and teardown. Do not SIGKILL a guest manager.
        process = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        elapsed = (time.monotonic_ns()-start)//1000
        sample.update(elapsed_us=elapsed, exit=process.returncode,
                      stdout_bytes=len(process.stdout), stderr_bytes=len(process.stderr))
        try:
            terminal = parse_lines(process.stdout)
            sample.update(status=terminal["status"], qualified=False)
            if scenario == "demo":
                r = terminal["receipt"]
                b, a = r.get("before"), r.get("after")
                sample.update(receipt_us=r["elapsed_us"], delivery_us=terminal["delivery_us"],
                              first_eligible_us=r["trace"]["first_valid_candidate_us"],
                              command_hash=r["contract"]["digest"], base=r["base"]["revision"],
                              candidate=(r.get("candidate") or {}).get("revision"),
                              memory=r["trace"]["memory"], ledger=r["usage"],
                              before=(b or {}).get("digest"), after=(a or {}).get("digest"),
                              longest=r["longest_operation"], review=r["review"],
                              spans=[{k: v for k, v in s.items() if k not in ("task", "revision")}
                                     for s in r["trace"]["spans"]])
                if (r["status"] == terminal["status"] == "verified" and process.returncode == 0
                    and r["usage"]["metered_calls"] == 0 and r["usage"]["model_calls"] == 1
                    and b["reproduced"] and b["witness"]["output"] == [["A", "B"], ["A", "C"]]
                    and a["passed"] == 44 and a["skips"] == 0 and a["previous_unchanged"]
                    and a["witness"]["output"] == [["A", "C"]]
                    and not r["unresolved_effects"] and not r["host_changes"]
                    and len(r["obligations"]) == 5 and all(x["state"] == "supported" for x in r["obligations"])):
                    sample["qualified"] = True
            else:
                sample["qualified"] = bool(process.returncode == 0 and sample["status"] == "answered"
                                           and (scenario != "ask" or terminal["result"]["matches"] == 1))
                if scenario == "preview":
                    v = terminal["result"]
                    sample["qualified"] &= (v["verification"] == "not_run" and "receipt" not in terminal
                                            and not v["host_changes"] and v["after_removing_b"] == ["AC"]
                                            and v["if_nothing_removed"] == ["AB", "AC", "BA"]
                                            and v["checks_run"] == v["model_calls"] == v["metered_microusd"] == 0
                                            and [r["edge"] for r in v["rows"] if r["predicted"] != r["expected"]] == ["BB"]
                                            and not (Path(session)/"private").exists())
        except (ValueError, KeyError, TypeError):
            sample.update(status="unknown", qualified=False)
        sample["qualified"] &= elapsed <= budget*1_000_000
        sample["time_loss_us"] = elapsed if sample["qualified"] else budget*1_000_000
        return sample


def summarize(rows):
    def rank(values, q):
        return sorted(values)[math.ceil(len(values)*q)-1]

    results = {}
    for name in sorted(set(r["arm"] for r in rows)):
        arm = [r for r in rows if r["arm"] == name and not r["warmup"]]
        if not arm:
            continue
        losses = [r["time_loss_us"] for r in arm]
        observed = [r["elapsed_us"] for r in arm]
        results[name] = dict(n=len(arm), qualified=sum(r["qualified"] for r in arm),
                             elapsed_p50_us=rank(observed, .50), elapsed_p95_us=rank(observed, .95),
                             loss_p50_us=rank(losses, .5), loss_p95_us=rank(losses, .95),
                             mean_loss_us=sum(losses)/len(losses))
    return results


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--binary", action="append", required=True, help="NAME=PATH, repeat for paired trials")
    p.add_argument("--scenario", choices=("demo", "ask", "doctor", "preview"), default="demo")
    p.add_argument("--language", choices=("python", "javascript", "typescript"), default="python")
    p.add_argument("--rounds", required=True, type=int)
    p.add_argument("--seed", type=int, default=20261220)
    p.add_argument("--warmups", type=int, default=1)
    p.add_argument("--timeout", type=int, default=120)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    binaries = {k: Path(v).resolve(strict=True) for k, v in (item.split("=", 1) for item in args.binary)}
    if not 1 <= args.rounds <= 500 or not 0 <= args.warmups <= 5 or len(binaries) != len(args.binary):
        p.error("Choose 1–500 rounds, 0–5 warmups and unique names.")
    meta = dict(schema="bolt.measure/1", hardware=hardware(), scenario=args.scenario, language=args.language,
                seed=args.seed, rounds=args.rounds, warmups=args.warmups, deadline_s=args.timeout,
                state="new CLI process, host caches uncontrolled, fresh private state and guests for demo only",
                timing="external monotonic wall time including process launch and exit, excluding build and human review",
                binaries={})
    for name, path in binaries.items():
        info = parse_lines(subprocess.check_output([path, "doctor", "--json"]))["result"]
        meta["binaries"][name] = dict(sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                                      runner=info["runner"], version=info["version"])
    rng = random.Random(args.seed)
    rows = []
    with args.out.open("x", encoding="utf-8") as log, tempfile.TemporaryDirectory(prefix="bh-trial-") as state:
        def emit(d):
            log.write(json.dumps(d, separators=(",", ":"), sort_keys=True) + "\n")
            log.flush()
        for index, (name, binary) in enumerate(binaries.items()):
            saved = Path(state)/(f"bh-{index}" + binary.suffix)
            shutil.copyfile(binary, saved)
            saved.chmod(0o500)
            if hashlib.sha256(saved.read_bytes()).hexdigest() != meta["binaries"][name]["sha256"]:
                raise SystemExit("The selected CLI changed during capture.")
            binaries[name] = saved
        emit(meta)
        for i in range(-args.warmups, args.rounds):
            order = list(binaries)
            rng.shuffle(order)
            for arm in order:
                row = trial(binaries[arm], args.scenario, state, args.language, args.timeout)
                row.update(arm=arm, pair=i, warmup=i < 0)
                emit(row)
                rows.append(row)
                if args.scenario == "demo":
                    print(i, arm, row["status"], f"{row['elapsed_us']/1e6:.3f}s", flush=True)
                if row["status"] in ("unresolved", "unknown"):
                    raise SystemExit("Trial stopped on an unknown outcome. Inspect local runner state.")
        summary = summarize(rows)
        emit(dict(summary=summary))
        print(json.dumps(summary, indent=2))
        if args.scenario == "demo":
            keys = {(r["base"], r["candidate"], r["before"], r["after"]) for r in rows if r["qualified"]}
            if len(keys) != 1:
                raise SystemExit("Accepted runs disagree on inputs or evidence.")


if __name__ == "__main__":
    main()
