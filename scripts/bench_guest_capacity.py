#!/usr/bin/env python3
"""Run two independent offline patch checks serially and concurrently under one shared allowance."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import time

from compare import CASES, ROOT, environment, require, sha, terminal, tree

LIMIT = 1408
TASK = 768


def reference(name):
    return json.loads((ROOT / "evidence/release" / (CASES[name][4] + ".jsonl"))
                      .read_bytes().splitlines()[-1])["receipt"]


def check(binary, state, base, name, index, started):
    project = base / str(index)
    _, scope, test, patch, _ = CASES[name]
    command = [binary, "--json", "--bare", "--state", state, "--memory-mib", str(TASK),
               "--pool-mib", str(LIMIT), "--timeout", "150", "check", "--base", project,
               "--test", test, "--scope", scope, "--patch", ROOT / "evidence" / patch / "change.patch"]
    begin = time.monotonic_ns() - started
    result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=240, cwd=base)
    end = time.monotonic_ns() - started
    events = terminal(result.stdout)
    receipt = events[-1].get("receipt")
    if receipt is None:
        require(len(events) == 1 and events[0]["exit"] == result.returncode != 0,
                "Unexpected receipt-free stream")
        # Only the bounded outcome and known scheduling categories belong in
        # the report. A command failure cannot substitute for a check result.
        reason = events[-1].get("reason", "")
        cause = "busy" if reason.startswith("Another task is reserving shared memory.") else (
            "capacity" if reason.startswith("Shared admission declined.") else "other")
        return dict(index=index, begin_ns=begin, end_ns=end,
                    unavailable=events[-1]["status"], exit=result.returncode, cause=cause)
    require(receipt and events[-1]["exit"] == receipt["exit"] == result.returncode
            and events[-1]["status"] == receipt["status"], "Missing or contradictory terminal receipt")
    return dict(index=index, begin_ns=begin, end_ns=end, receipt=receipt)


def inspect(binary, state, row):
    receipt = row["receipt"]
    result = subprocess.run([binary, "--json", "--state", state, "explain", receipt["task"]],
                            stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    trace = terminal(result.stdout, receipt["task"])
    require(trace[-1]["receipt"] == receipt and result.returncode == receipt["exit"],
            "Durable result changed")
    row["spans"] = [e["data"] for e in trace if e.get("operation") == "timing"
                    and e["data"]["operation"] in ("baseline", "candidate")]


def run(binary, root, name, parallel, order):
    before = environment()
    before["working_disk_free_bytes"] = shutil.disk_usage(root).free
    original = tree(root / "0"), tree(root / "1")
    state = root / ("parallel" if parallel else "serial")
    state.mkdir(mode=0o700)
    with ThreadPoolExecutor(max_workers=2 if parallel else 1) as pool:
        start = time.monotonic_ns()
        work = [pool.submit(check, binary, state, root, name, n, start) for n in order]
        rows = [future.result() for future in work]
    after = environment()
    after["working_disk_free_bytes"] = shutil.disk_usage(root).free
    for row in rows:
        if "receipt" in row:
            inspect(binary, state, row)
    require(original == (tree(root / "0"), tree(root / "1")), "Source changed")
    return dict(name=name, parallel=parallel, tasks=rows, before=before, after=after)


def audit_run(entry):
    expected = reference(entry["name"])
    tasks = entry["tasks"]
    require(len(tasks) == 2 and {row["index"] for row in tasks} == {0, 1}, "Task count")
    require(all("receipt" in row and "unavailable" not in row for row in tasks), "Incomplete trial")
    overlap = min(t["end_ns"] for t in tasks) - max(t["begin_ns"] for t in tasks)
    require(isinstance(entry["parallel"], bool) and (overlap > 0) == entry["parallel"], "Expected controller overlap did not match")
    members = []
    effects = set()
    for row in tasks:
        r = row["receipt"]
        require(isinstance(row["begin_ns"], int) and isinstance(row["end_ns"], int)
                and 0 <= row["begin_ns"] < row["end_ns"]
                and 0 < r["elapsed_us"] * 1000 <= row["end_ns"] - row["begin_ns"],
                "Inconsistent interval")
        require(r["status"] == "verified" and r["exit"] == 0 and r["provider"] == "none"
                and r["patch_digest"] == expected["patch_digest"] and r["base"] != r["candidate"]
                and not r["host_changes"] and not r["reasons"] and not r["unresolved_effects"]
                and r["usage"]["guest_attempts"] == r["usage"]["checks"] == len(row["spans"]) == 2
                and r["usage"]["decisions"] == r["usage"]["api_key_calls"] == 0
                and r["usage"]["codex_invocations"] == 0 and r["limits"]["bare"],
                "Missing result or unexpected work")
        a = r["memory"]["pool"]
        members.append(a["participants_before"])
        require(a["effective_limit_mib"] == LIMIT and a["safety_margin_mib"] == 128
                and a["reserved_mib"] == 640 and a["committed_before_mib"] == 640*members[-1]
                and r["limits"]["memory_mib"] == TASK and r["limits"]["pool_mib"] == LIMIT,
                "Wrong budget")
        for span, when, rev, op in zip(row["spans"], ["before", "after"],
                                       ["base", "candidate"], ["baseline", "candidate"]):
            g = r[when]
            effect = span["metrics"].get("effect_id")
            require(effect and effect not in effects, "Missing or duplicate guest identity")
            effects.add(effect)
            require(0 <= span["start_us"] < span["finish_us"] <= r["elapsed_us"]
                    and span["metrics"]["guest"]["attach_us"] > 0, "Missing guest interval")
            require(g["passed"] == g["total"] == expected[when]["total"] and not g["skips"]
                    and not g["failures"] and g["example"] == expected[when]["example"]
                    and g["observed_digest"] == expected[when]["observed_digest"]
                    and g["contract"] == r["contract"] and g["revision"] == r[rev] == span["revision"]
                    and span["task"] == r["task"] and span["outcome"] == "complete"
                    and span["operation"] == op and not span["metrics"]["truncated"]
                    and span["metrics"]["command_exit"] == span["metrics"]["driver_exit"] == 0,
                    "Missing or different guest evidence")
    require(sorted(members) == [0, int(entry["parallel"])], "Unexpected pool participation")
    return max(row["end_ns"] for row in tasks)


def audit(file):
    head, *entries = map(json.loads, file.read_text().splitlines())
    require(isinstance(head["parallel_first"], bool) and head["schema"] == "bolt.guest-capacity/1" and len(entries) == 2
            and head["name"] in ("python", "javascript", "typescript")
            and [e["parallel"] for e in entries] == [head["parallel_first"], not head["parallel_first"]]
            and all(e["name"] == head["name"] for e in entries), "Missing or wrong pair")
    timings = {e["parallel"]: audit_run(e) for e in entries}
    values, ids = {}, set()
    for entry in entries:
        for row in entry["tasks"]:
            r = row["receipt"]
            require(r["task"] not in ids, "Repeated task")
            ids.add(r["task"])
            projection = {key: r[key] for key in ("base", "candidate", "patch_digest",
                          "checker", "contract", "policy", "runner", "guest_profile", "before", "after")}
            require(projection == values.setdefault(row["index"], projection), "Different task across arms")
    print(head["name"], "serial and concurrent seconds", *(round(timings[k]/1e9, 3) for k in (False, True)),
          "concurrent/serial", round(timings[True]/timings[False], 3))
    return timings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?")
    parser.add_argument("--case", choices=["python", "javascript", "typescript"], default="python")
    parser.add_argument("--parallel-first", action="store_true")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--audit", type=Path)
    args = parser.parse_args()
    if args.audit:
        if args.binary or args.out:
            parser.error("--audit uses only a saved file")
        audit(args.audit)
        return
    if not args.binary or not args.out:
        parser.error("Provide a binary and --out or use --audit")
    binary = args.binary.resolve(strict=True)
    # This floor protects the trial's own working volume. The Docker storage
    # driver can use a different filesystem and must have its own headroom.
    if shutil.disk_usage(tempfile.gettempdir()).free < 2 * 1024**3:
        parser.error("The two-guest diagnostic requires 2 GiB free on the temporary filesystem")
    meta = dict(schema="bolt.guest-capacity/1", binary=sha(binary), driver=sha(Path(__file__)),
                host=platform.system(), arch=platform.machine(), kernel=platform.release(),
                name=args.case, parallel_first=args.parallel_first)
    with args.out.open("x") as output:
        root = Path(tempfile.mkdtemp(prefix="bolt-independent-"))
        print(json.dumps(meta), file=output, flush=True)
        try:
            for n in range(2):
                shutil.copytree(ROOT / "examples" / CASES[args.case][0], root / str(n))
            for parallel in (args.parallel_first, not args.parallel_first):
                print(args.case, "concurrent" if parallel else "serial", flush=True)
                entry = run(binary, root, args.case, parallel, (0, 1))
                print(json.dumps(entry, separators=(",", ":")), file=output, flush=True)
                failed = [row.get("receipt", {}).get("status", row.get("unavailable", "unknown"))
                          for row in entry["tasks"] if row.get("receipt", {}).get("status") != "verified"]
                require(not failed, f"Trial incomplete ({', '.join(failed)}). No retry.")
                print("Checked", round(audit_run(entry)/1e9, 3), "s", flush=True)
            require(sha(binary) == meta["binary"], "Binary changed")
            audit(args.out)
        except BaseException:
            print("Incomplete trial. State retained at", root, flush=True)
            raise
        shutil.rmtree(root)


if __name__ == "__main__":
    main()
