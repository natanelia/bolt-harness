#!/usr/bin/env python3
"""Pair α8 scripted stale-link repairs. Run from a trusted Bolt source root.
Only --run starts a CLI. --audit DIR and --self-test are offline.
"""
import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import platform
import re
from statistics import median
import subprocess
import sys
import time

# Work with exactly the supplied source tree, independent of this file's location.
sys.path.insert(0, str(Path.cwd() / "scripts"))
import analyze_carrier
import audit_lanes as audit
import check_lanes as lanes
import compare_task_launchers as pairs
from compare import ROOT, environment, require, sha, terminal, tree

ARCHIVE = ROOT / "evidence/alpha8/lanes"
ARMS = ("per_check", "per_task")
BINARY = analyze_carrier.BINARY
STREAMS = ("run", "explain", "recover")


def context(binary=None):
    if binary:
        require(sha(binary) == BINARY, "Expected the exact alpha.8 Linux x86-64 release")
    tasks, checker, image = audit.context(ARCHIVE, binary)
    require(image == analyze_carrier.IMAGE and json.loads(audit.read(ARCHIVE/"report.json"))["binary"] == BINARY,
            "Wrong archived executable or engine")
    mode = format((lanes.FIXTURE/"graph.py").stat().st_mode & 0o777, "04o")
    cases, proof = audit.oracle(checker, mode)
    return (checker, image, cases, proof)


def outcome(rows, arm, ctx):
    """Check the one allowed flag difference first, then replay the unmodified behavior oracle."""
    limits = dict(audit.LIMITS)
    if arm == "per_task":
        limits["task_launcher"] = True
    require(arm in ARMS and audit.same(rows[0]["limits"], limits)
            and audit.same(rows[-1]["receipt"]["limits"], limits), "Unexpected arm or modified limits")
    projected = deepcopy(rows)
    for fields in (projected[0], projected[-1]["receipt"]):
        fields["limits"].pop("task_launcher", None)
    audit.outcome(projected, "scripted", *ctx)
    result = rows[-1]["receipt"]
    require(re.fullmatch("[0-9a-f]{32}", result["task"]), "Invalid task ID")
    return result


def counters(trace, r, arm):
    """Bind the host intervals to distinct, ordered, fully accounted VM starts."""
    held = arm == "per_task"
    spans = [e["data"] for e in trace if e.get("operation") == "timing"]
    operations = ("snapshot plan journal_open isolation " + ("launcher_open " if held else "") +
                  "baseline grade record_check session inspect session change seal candidate grade record_check "
                  "session change seal candidate grade record_check" + (" launcher_cleanup" if held else ""))
    require([s["operation"] for s in spans] == operations.split(), "Missing or reordered timing")
    path = r["critical_path"]
    guest_ops = {"baseline", "candidate", "launcher_open", "launcher_cleanup", "isolation"}
    host = dict.fromkeys(("pack_us", "engine_check_us", "create_us", "restart_check_us", "attach_us", "cleanup_us"), 0)
    previous, attempts, starts = 0, [], []
    for i, s in enumerate(spans):
        op, m = s["operation"], s["metrics"]
        require(audit.matches(s, seq=i+1, task=r["task"], parents=[i] if i else [],
                              queue_us=previous, decision_gap_us=s["start_us"]-previous)
                and previous <= s["start_us"] <= s["finish_us"] <= r["first_eligible_us"]
                and m["truncated"] is False, "Inconsistent or incomplete timing")
        previous = s["finish_us"]
        if op == "launcher_cleanup":
            host["cleanup_us"] += audit.duration(s)
        if op not in ("baseline", "candidate"):
            continue
        g = m["guest"]
        require(0 < m["qemu_elapsed_us"] <= g["attach_us"] and m["qemu_cpu_us"] > 0
                and m["worker_rss_kib"] > 0 and m["qemu_rss_kib"] > 0 and g["engine_check_us"] >= 0
                and m["response_clock"] == "guest_stdout"
                and all(type(g.get(k) or 0) is int and (g.get(k) or 0) >= 0 for k in host)
                and sum(g.get(k) or 0 for k in host) <= audit.duration(s), "Missing VM observations")
        for k in host:
            host[k] += g.get(k) or 0
        attempts.append(dict(baseline=op == "baseline", revision=s["revision"], recorded=True,
                             grade="mismatch" if len(starts) == 1 else "matched", span_ids=[i+1, i+2, i+3],
                             dependent_us=sum(map(audit.duration, spans[i:i+3]))))
        starts.append(m)
    work, = [e["data"] for e in trace if e.get("operation") == "check_work"]
    require(audit.matches(work, attempts=attempts, dependent_us=sum(a["dependent_us"] for a in attempts),
                          rejected_us=attempts[1]["dependent_us"]), "Missing failed attempt")
    host.update(samples=3, restarts=2 if held else 0)
    require(audit.matches(path, guest_host_intervals=host, span_ids=list(range(1, len(spans)+1)),
                          dependent_work_us=sum(map(audit.duration, spans)),
                          guest_stages_us=sum(audit.duration(s) for s in spans if s["operation"] in guest_ops),
                          decision_gaps_us=sum(s["decision_gap_us"] for s in spans),
                          included_in_guest=dict(qemu_us=sum(m["qemu_elapsed_us"] for m in starts),
                                                 driver_us=sum(m["guest_driver_us"] for m in starts))),
            "Critical path does not match the raw spans")
    memory = r["memory"]
    require(memory["qemu_peak_rss_kib"] == max(m["qemu_rss_kib"] for m in starts)
            and memory["guest_worker_peak_rss_kib"] == max(m["worker_rss_kib"] for m in starts)
            and memory["controller_pss_peak_sample_kib"] > 0, "Inconsistent memory counters")
    return dict(receipt_us=r["elapsed_us"], eligible_us=r["first_eligible_us"], guest_us=path["guest_stages_us"],
                host=host, qemu_wall_us=path["included_in_guest"]["qemu_us"], rejected_us=work["rejected_us"],
                qemu_cpu_us=sum(m["qemu_cpu_us"] for m in starts), qemu_peak_rss_kib=memory["qemu_peak_rss_kib"],
                controller_pss_kib=memory["controller_pss_peak_sample_kib"])


def verify(folder, arm, ctx, seen):
    rows = audit.stream(folder, "run", None)
    r = outcome(rows, arm, ctx)
    trace, recovery = [audit.stream(folder, name, r["task"]) for name in ("explain", "recover")]
    grades = [e["data"] for e in rows if e.get("operation") == "evidence"]
    pairs.check_trace(r, trace, recovery, arm, grades)
    cases, proof = ctx[2:]
    if arm == "per_check":
        audit.trace(trace, r, cases, proof)
    require(trace[1].get("part") == proof["correct"]["patch"] and trace[1]["more"] is False
            and trace[0]["data"] == r["after"] and trace[2]["data"]["host_changes"] is False
            and trace[2]["data"]["patch_digest"] == r["patch_digest"], "Stored result mismatch")
    audit.obligations([e["data"] for e in trace if e.get("operation") == "obligation"], r, cases, proof)
    observed = [e["data"]["metrics"]["effect_id"] for e in trace if e.get("operation") == "timing"
                and e["data"]["operation"] in ("launcher_open", "baseline", "candidate")]
    for identity in [r["task"], *observed]:
        require(re.fullmatch("[0-9a-f]{32}", identity) and identity not in seen, "Repeated task or effect")
        seen.add(identity)
    return r, dict(**counters(trace, r, arm), task=r["task"],
                   streams={name: sha(folder/(name+".jsonl")) for name in STREAMS})


def identity(n):
    files = [Path(__file__), *[Path(mod.__file__) for mod in (lanes, audit, pairs)]]
    return dict(schema="bolt.lanes.launcher/1", pairs=n, seed=pairs.SEED, binary=BINARY,
                scripts={p.name: sha(p) for p in files},
                fixture={p: list(t) for p,t in tree(lanes.FIXTURE).items()},
                script_sha256=hashlib.sha256(lanes.client()).hexdigest(), human_review_ms=None)


def write(stream, obj):
    stream.write(json.dumps(obj, allow_nan=False, separators=(",", ":"), sort_keys=True)+"\n")
    stream.flush()
    os.fsync(stream.fileno())


def execute(binary, folder, arm, ctx):
    folder.mkdir(mode=0o700)
    command = [binary, "--json", "--state", folder/"state"]
    env = dict(PATH=os.defpath, HOME=str(folder), LANG="C.UTF-8", NO_COLOR="1")

    def invoke(name, args, data=b""):
        with (folder/(name+".jsonl")).open("xb") as out, (folder/(name+".stderr")).open("xb") as err:
            start = time.monotonic_ns()
            process = subprocess.run(command+args, cwd=folder, input=data, stdout=out, stderr=err, env=env,
                                     timeout=260 if name == "run" else 30)
            elapsed = (time.monotonic_ns() - start)//1000
        require(process.returncode == 0 and not (folder/(name+".stderr")).stat().st_size,
                "Unconfirmed process outcome. Preserve the raw state before investigating.")
        return elapsed

    args = ["fix", lanes.GOAL, "--provider", "session", "--base", lanes.FIXTURE, "--file", "graph.py",
            "--contract", lanes.CONTRACT, "--timeout", "180"]
    if arm == "per_task":
        args.append("--task-launcher")
    wall = invoke("run", args, lanes.client())
    r = outcome(audit.stream(folder, "run", None), arm, ctx)
    for name in ("explain", "recover"):
        invoke(name, [name, r["task"]])
    return wall


def run(binary, out, n):
    require("BOLT_MANAGED_POLICY" not in os.environ, "This unmanaged fixture cannot override managed policy")
    require(not out.is_relative_to(ROOT) and not out.exists(), "Choose a new private directory outside the source")
    ctx = context(binary)
    header = identity(n)
    out.mkdir(mode=0o700)
    seen = set()
    with (out/"results.jsonl").open("x") as f:
        write(f, dict(**header, machine=platform.machine(), kernel=platform.release(),
                      cpu=next(s.partition(":")[2].strip() for s in Path("/proc/cpuinfo").read_text().splitlines()
                               if s.startswith("model name")), affinity=sorted(os.sched_getaffinity(0)),
                      quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip()))
        for cycle, _, arm in pairs.order(n, "repair"):
            folder = out/f"{cycle}-{arm}"
            print(f"Pair {cycle+1}/{n}  {arm}", flush=True)
            require(header == identity(n) and sha(binary) == BINARY, "Changed experiment input")
            before = environment()
            elapsed = execute(binary, folder, arm, ctx)
            after = environment()
            receipt, stats = verify(folder, arm, ctx, seen)
            require(header == identity(n) and sha(binary) == BINARY, "Changed source or executable")
            write(f, dict(cycle=cycle, arm=arm, wall_us=elapsed, start=before, finish=after, **stats))
            print(f"  {elapsed/1e6:.3f} s through exit   {stats['eligible_us']/1e6:.3f} s to first eligible",
                  flush=True)
        write(f, dict(complete=True, samples=2*n))


def replay(out):
    ctx = context()
    seen, matches = set(), {}
    with (out/"results.jsonl").open("rb") as f:
        def read():
            row = f.readline(65536)
            require(row.endswith(b"\n"), "Missing, oversized or torn record")
            return json.loads(row)
        h = read()
        n = h["pairs"]
        require(type(n) is int and 1 <= n <= 20 and audit.matches(h, **identity(n))
                and h["machine"] == "x86_64", "Unexpected driver or measurements")
        for cycle, _, arm in pairs.order(n, "repair"):
            folder = out/f"{cycle}-{arm}"
            r, stats = verify(folder, arm, ctx, seen)
            row = read()
            require(audit.matches(row, cycle=cycle, arm=arm, **stats)
                    and type(row["wall_us"]) is int and row["wall_us"] >= stats["receipt_us"]
                    and row["finish"]["time_ns"] > row["start"]["time_ns"], "Changed trial or measurement")
            matches.setdefault(cycle, {})[arm] = (r, row)
        require(read() == dict(complete=True, samples=2*n) and not f.read(1), "Incomplete series")
    ratios = []
    for cycle, pair in matches.items():
        (l,a),(r,b) = [pair[k] for k in ARMS]
        pairs.equivalent(l, r)
        require(all(audit.same(l[k],r[k]) for k in ("scope","policy","inventory","guest_profile","usage")),
                "Different policy, inventory or calls")
        ratio = b["wall_us"]/a["wall_us"]
        ratios.append(ratio)
        print(f"{cycle+1}: {a['wall_us']/1e6:.3f} vs {b['wall_us']/1e6:.3f} s, ratio {ratio:.4f}")
    print(f"{n} verified pairs, {n*6} complete guest observations, median task/check ratio {median(ratios):.4f}")
    print("Diagnostic only. No inference, human acceptance, charge comparison or release decision.")


def self_test():
    ctx = context()
    rows = audit.stream(ARCHIVE, "scripted", None)
    r = outcome(rows, "per_check", ctx)
    trace = audit.stream(ARCHIVE, "scripted.trace", r["task"])
    audit.trace(trace, r, *ctx[2:])
    control = counters(trace, r, "per_check")
    require(control["qemu_cpu_us"] == 15322480 and control["rejected_us"] == 11749757, "Wrong reference")
    # Separate historical fixture checks the launcher audit. It has no alpha.8 VM timing claim.
    prefix = ROOT / "evidence/development/task-launchers/repairs"
    for arm in ARMS:
        folder = prefix/f"0-repair-{arm}"
        records = [audit.stream(folder, name, None) for name in STREAMS]
        grades = [e["data"] for e in records[0] if e.get("operation")=="evidence"]
        pairs.check_trace(records[0][-1]["receipt"], *records[1:], arm, grades)
    for callback in (lambda: outcome(rows, "per_task", ctx),
                     lambda: counters(trace, r, "per_task"),
                     lambda: counters(trace, dict(r, critical_path=dict(r["critical_path"], guest_stages_us=0)),
                                      "per_check")):
        try:
            callback()
        except ValueError:
            continue
        raise ValueError("Mutation accepted")
    print("Archived alpha.8 lane observations, historical launcher traces and three rejection controls passed.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--run", type=Path, metavar="BH", help="Launch the local, pinned, offline guest trials")
    action.add_argument("--audit", type=Path, metavar="DIR", help="Check a complete run without executing Bolt")
    action.add_argument("--self-test", action="store_true", help="Check existing archives only")
    parser.add_argument("--out", type=Path, help="Fresh private directory for all streams and local state")
    parser.add_argument("--pairs", type=int, help="One to twenty pairs, six guests each, default two")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.run:
            count = args.pairs if args.pairs is not None else 2
            require(args.out and 1 <= count <= 20, "Expected --out and 1..20 pairs")
            out = args.out.resolve()
            run(args.run.resolve(strict=True), out, count)
            replay(out)
        elif args.out or args.pairs is not None:
            parser.error("Use --out and --pairs only with --run")
        elif args.audit:
            replay(args.audit.resolve(strict=True))
        else:
            self_test()
    except (OSError, ValueError, KeyError, TypeError, IndexError, StopIteration, subprocess.TimeoutExpired) as err:
        parser.exit(1, f"Trial stopped. No retry. Keep the original output directory and check the recorded state. {err}\n")


if __name__ == "__main__":
    main()

