#!/usr/bin/env python3
"""Measure complete local CLI runs using only synthetic inputs and a scripted client."""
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


def require(ok, message):
    if not ok:
        raise ValueError(message)


def change(base, handle, old, new):
    return dict(op="change", base=base, edits=[dict(span=handle, old=old, new=new)])


def trial(binary, project, state, condition, *, context=False):
    inspect = dict(op="inspect", path="label.ts")
    actions = [inspect, change("r0", "s1", "Grey", "Red")]
    if condition == "explicit_read":
        actions.append(inspect)
    actions.append(change("r1", "s2", "Red", "Gray"))
    body = b"".join(json.dumps(x).encode()+b"\n" for x in actions)
    cmd = [binary, "--state", state, "--json", "fix", "Use Gray", "--provider", "session",
           "--file", "label.ts", "--contract", "checks.json"]
    if context:
        cmd.extend(["--context", "support"])
    start = time.perf_counter_ns()
    p = subprocess.run(cmd, cwd=project, input=body, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    elapsed = (time.perf_counter_ns()-start)//1000
    events = list(map(json.loads, p.stdout.splitlines()))
    terminal = events[-1]
    r = terminal.get("receipt", {})
    require(p.returncode == 0 and terminal.get("status") == "verified" and
            sum(x["event"] == "terminal" for x in events) == 1 and
            r["usage"]["decisions"] == len(actions) and r["usage"]["edits"] == 2 and
            r["usage"]["checks"] == 3 and not r["host_changes"] and not r["unresolved_effects"] and
            r["usage"]["codex_invocations"] == r["usage"]["guest_attempts"] == 0,
            f"Unexpected result in {condition}. Exit {p.returncode}. No benchmark claim.")
    require(len(r["scope"]) == (61 if context else 1), "Incorrect selected path count")
    evidence = [x["data"] for x in events if x.get("operation") == "evidence"]
    require([g["passed"] for g in evidence] == [3, 2, 3] and
            [g["failures"] for g in evidence] == [[], ["new"], []], "Unexpected check outcome")
    return dict(condition=condition, process_us=elapsed, controller_us=r["elapsed_us"],
                to_eligible_us=r["first_eligible_us"], input_bytes=len(body), events_bytes=len(p.stdout),
                decisions=len(actions), revision=r["candidate"], checks=r["usage"]["checks"],
                pss_sample_kib=r["memory"]["controller_pss_peak_sample_kib"],
                hwm_kib=r["memory"]["controller_vmhwm_estimate_kib"],
                observable=[g["observed_digest"] for g in evidence],
                base=r["base"], patch=r["patch_digest"])


def summary(rows):
    values = sorted(sample["process_us"] for sample in rows)
    def rank(p):
        return values[(len(rows)*p+99)//100-1]
    return dict(n=len(rows), p50_us=rank(50), p95_us=rank(95), decisions=rows[0]["decisions"])


def pressure():
    fields = {}
    for path in ("/proc/pressure/cpu", "/proc/pressure/memory", "/proc/pressure/io"):
        if Path(path).exists():
            fields[Path(path).name] = Path(path).read_text().strip()
    return fields


def fixture(project, *, context=False):
    project.mkdir()
    original = b'export const ink = "Grey";\nexport const mark = 42;\n'
    (project/"label.ts").write_bytes(original)
    cases = [dict(name=n, literal=q, path="label.ts", before=b, after=a)
             for n,q,b,a in (("old","Grey",1,0), ("new","Gray",0,1), ("keep","mark = 42",1,1))]
    (project/"checks.json").write_text(json.dumps(dict(kind="text", cases=cases)), encoding="utf-8")
    if context:
        folder = project/"support"
        folder.mkdir()
        # A realistic mix of letters, spaces, punctuation, digits and line endings.
        for i in range(60):
            name = folder/f"module{i:02}.ts"
            name.write_bytes(b"".join(f"export const value{k:03} = (x: number) => x + {k:03} + {10+i}.5;\n".encode()
                                     for k in range(112)))
    return original


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--pairs", type=int, default=100)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    require(1 <= args.pairs <= 1000, "Use 1 to 1000 pairs")
    exe = args.binary.resolve(strict=True)
    meta = dict(schema="bolt.cli-trial/1", system=platform.system(), kernel=platform.release(),
                machine=platform.machine(), python=platform.python_version(), cores=os.cpu_count(),
                sha256=hashlib.sha256(exe.read_bytes()).hexdigest(), seed=914, pairs=args.pairs,
                start_pressure=pressure(), quota=None, cpu_model=None,
                workload="Warm serial local text task. Inputs prewritten. No guest, provider or human review.")
    if Path("/sys/fs/cgroup/cpu.max").exists():
        meta["quota"] = Path("/sys/fs/cgroup/cpu.max").read_text().strip()
    if Path("/proc/cpuinfo").exists():
        meta["cpu_model"] = next((line.split(":",1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                                  if line.startswith("model name")), None)
    rng = random.Random(meta["seed"])
    conditions = ["fresh_handle","explicit_read"]
    samples = []
    with tempfile.TemporaryDirectory(prefix="bolt-profile-") as tmp, args.out.open("x", encoding="utf-8") as out:
        def emit(row):
            out.write(json.dumps(row,sort_keys=True)+"\n")
            out.flush()
        emit(meta)
        project = Path(tmp)/"code"
        original = fixture(project)
        for i in range(args.pairs+1):
            rng.shuffle(conditions)
            pair = []
            for j, name in enumerate(conditions):
                try:
                    r = trial(exe, project, Path(tmp)/f"state-{i}-{j}", name)
                    require((project/"label.ts").read_bytes() == original, "Source changed")
                except Exception:
                    emit(dict(pair=i, position=j, condition=name, failed=True))
                    raise
                pair.append(r)
                emit(dict(pair=i, position=j, warmup=(i == 0), **r))
            require(pair[0]["revision"] == pair[1]["revision"], "Different delivered code")
            if i:
                samples.extend(pair)
        totals = {c:summary([r for r in samples if r["condition"] == c]) for c in conditions}
        emit(dict(summary=totals, end_pressure=pressure()))
        print(json.dumps(totals, indent=2))


if __name__ == "__main__":
    main()
