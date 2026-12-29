#!/usr/bin/env python3
"""Check Bolt's bounded TLA+ models offline. Fail on vacuity, drift or tool errors."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TS = HERE / "node_modules/tla-ts"
TLC_SHA256 = "b6cd3c359d6b9f5ee8af6699fb8e0e87606cbbff644954fbe79fd8f4b68da6f7"
SUCCESS = "Model checking completed. No error has been found."

# Pin coverage as well as the verdict. An accidentally empty transition system
# must not let us claim the safety properties held.
COVERAGE = {
    "BoltRepair": (15047, 5287, 13),
    "BoltJournal": (115, 81, 16),
    "BoltOutput": (68, 37, 8),
    "filter.tla.ts": (65, 16, 5),
}

# A negative control must violate this exact invariant. Parse errors, timeouts,
# deadlocks, and unchecked properties are failures of this harness.
MUTATIONS = {
    "admit-untrusted-input": ("BoltRepair", "Admitted(s) == s.route \\in Routes",
                              "Admitted(s) == TRUE", "Authorized"),
    "ignore-stop": ("BoltRepair", "CanWork(s) == s.stops = {}", "CanWork(s) == TRUE", "NoPostStopWork"),
    "accept-clear-all": ("BoltRepair", 'PreservesLinks(s) == s.change = "correct"',
                         'PreservesLinks(s) == s.change # "bothRemoved"', "NoFalseGreen"),
    "accept-stale-result": ("BoltRepair", 'BoundResult(s) == s.observation = "complete"',
                            'BoundResult(s) == s.observation = "complete" \\/ '
                            '(s.observation = "oldRevision" /\\ s.change = "correct")', "NoFalseGreen"),
    "hide-stale-result": ("BoltRepair", 'THEN (IF s.observation = "oldRevision" THEN "stale" ELSE "partial")',
                          'THEN "partial"', "OldRevisionIsStale"),
    "trust-saved-status": ("BoltRepair", "AtDelivery(s) == Decision(s)", "AtDelivery(s) == s.verdict", "FreshDelivery"),
    "skip-export-recheck": ("BoltRepair", "CanExport(s) == s.stops = {} /\\", "CanExport(s) ==", "FreshExport"),
    "drop-unknown-effect": ("BoltRepair", 's.pending -> "unresolved"', 's.pending -> "partial"', "UnknownBlocks"),
    "send-before-intent": ("BoltJournal", "s.sends = 0 /\\ s.disk = 2", "s.sends = 0 /\\ s.disk >= 1",
                           "IntentBeforeDispatch"),
    "accept-prepared-on-restart": ("BoltJournal", "Readable(s) == CanRelease(s)", "Readable(s) == s.disk >= 7",
                                   "CommittedDelivery"),
    "discard-late-stop": ("BoltJournal", "s.stop /\\ s.disk = 8", "FALSE", "StopSurvives"),
    "forget-torn-frame": ("BoltJournal", "CanRelease(s) /\\ ~s.damaged", "CanRelease(s)", "CommittedDelivery"),
    "reissue-on-restart": ("BoltJournal", '!.pc = "recovered",', '!.pc = "recovered", !.sends = IF j.disk = 2 THEN 1 ELSE @,', "NoAutomaticRetry"),
    "skip-plan-flush": ("BoltOutput", "CanStart(s) == ~s.plan /\\ ~s.failed", "CanStart(s) == TRUE",
                        "PlanDelivered"),
    "borrow-control-bytes": ("BoltOutput", "AdmitProgress(n) == n <= 160", "AdmitProgress(n) == n <= 256",
                             "ControlReserved"),
    "forget-queued-output": ("BoltOutput", "Pending(s) + n <= 256", "n <= 256", "BoundedBytes"),
    "reject-exact-fit": ("BoltOutput", "Pending(s) + n <= 256", "Pending(s) + n < 256", "RoomForControl"),
    "succeed-without-output": ("BoltOutput", 'THEN "blocked" ELSE "partial"', 'THEN "blocked" ELSE "success"',
                               "NoEarlySuccess"),
    "join-stalled-output": ("BoltOutput", "CanJoin(s) == Pending(s) = 0", "CanJoin(s) == TRUE", "NoBlockedJoin"),
    "detach-complete-output": ("BoltOutput", "CanJoin(s) == Pending(s) = 0", "CanJoin(s) == FALSE", "JoinedOnSuccess"),
    "report-only": ("filter.tla.ts", "return report && selfLink", "return report", "sound"),
    "duplicate-baseline": (
        "BoltReplay", 'Steps1 == <<"dispatchBase",', 'Steps1 == <<"dispatchBase", "dispatchBase",', "ValidStep"),
    "misgrade-filter": (
        "BoltMatrix", "row.rule = {0} THEN", "row.rule = {0,3} THEN", "RuntimeAgrees"),
    "forget-pending-id": (
        "BoltRecovery", "THEN j.disk ELSE 0", "THEN 0 ELSE 0", "EffectIdentity"),
    "permit-premature-export": (
        "BoltRecovery", "trial.export = ReportedExit", "trial.export = (IF j.disk = 7 THEN 0 ELSE ReportedExit)",
        "MatchesRecovery"),
}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def coverage(output):
    match = re.search(r"([\d,]+) states generated, ([\d,]+) distinct states found, 0 states left on queue\.", output)
    depth = re.search(r"depth of the complete state graph search is (\d+)", output)
    require(match and depth, "Checker omitted coverage or did not drain the queue.")
    return tuple(int(n.replace(",", "")) for n in [*match.groups(), depth[1]])


def counterexample(output):
    # Save only public model states. Avoid host paths, process IDs and CLI logs.
    states = re.split(r"(?m)^State \d+: ", output)[1:]
    if not states and "violated by the initial state:" in output:
        states = [output.split("violated by the initial state:", 1)[1]]
    trace = []
    for body in states:
        step = {}
        for key, value in re.findall(r'(\w+)\s*\|->\s*("[a-zA-Z]+"|\d+|TRUE|FALSE|\{[^{}]*\})', body):
            if value.startswith("{"):
                step[key] = sorted(json.loads(token) for token in re.findall(r'"\w+"|\d+', value))
            else:
                step[key] = json.loads(value.lower() if value in ("TRUE", "FALSE") else value)
        if not step:
            for key, value in re.findall(r"\b(ac|ab|ba|bb) = (TRUE|FALSE)\b", body):
                step[key] = value == "TRUE"
        if step:
            trace.append(step)
    return trace


def run(cmd, cwd, timeout=150):
    return subprocess.run(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", timeout=timeout)


def exercise(engine, command, directory, model, expected=None, mutation=None):
    name = model if model.endswith(".ts") else model + ".tla"
    path = directory / ("Recorded.tla" if mutation == "duplicate-baseline" else name)
    if mutation:
        _, old, new, invariant = MUTATIONS[mutation]
        original = path.read_text(encoding="utf-8")
        require(original.count(old) == 1, f"Mutation no longer selects one site in {name}")
        path.write_text(original.replace(old, new), encoding="utf-8")
    try:
        p = run([*command, name], directory)
    finally:
        if mutation:
            path.write_text(original, encoding="utf-8")
    output = p.stdout
    if not mutation:
        require(p.returncode == 0 and SUCCESS in output and "Error:" not in output,
                f"{engine} failed on {name}\n{output[-1800:]}")
        if not model.endswith(".ts") and "PROPERTY " in (directory/(model+".cfg")).read_text():
            require("Finished checking temporal properties" in output, f"Skipped liveness of {name}")
        counts = coverage(output)
        require(expected is None or counts == expected, f"Coverage changed in {name}. Got {counts}, expected {expected}")
        print(f"{engine:7}  {name:22} {counts[1]:,} distinct states, depth {counts[2]}", flush=True)
        return dict(generated=counts[0], distinct=counts[1], depth=counts[2])
    require(p.returncode == 12 and SUCCESS not in output and f"Invariant {invariant} is violated" in output,
            f"{engine} did not catch {mutation} as {invariant}, exit {p.returncode}\n{output[-2000:]}")
    trace = counterexample(output)
    require(trace, f"Missing counterexample for {mutation}")
    if mutation == "report-only":
        require(trace[-1] == {"ac": True, "ab": False, "ba": False, "bb": True},
                "The missing self-link check escaped detection")
    print(f"{engine:7}  caught {mutation} ({invariant})", flush=True)
    result = dict(invariant=invariant, model=model)
    if trace and engine == "tla-ts":
        result["states"] = trace
    return result


def engines(jar):
    path = TS / "dist/cli.js"
    require(path.is_file(), "Run npm ci --ignore-scripts --no-audit --no-fund in formal first.")
    version = json.loads((TS/"package.json").read_bytes())["version"]
    require(version == "0.0.24", "Unexpected tla-ts version")
    yield "tla-ts", ["node", "--max-old-space-size=768", str(path), "-workers", "1", "-noGenerateSpecTE"], version
    if jar:
        jar = jar.resolve(strict=True)
        require(jar.is_file() and digest(jar) == TLC_SHA256, "Use the pinned TLC 1.8.0 jar described in formal/README.md.")
        yield "tlc", ["java", "-XX:ActiveProcessorCount=1", "-XX:+UseParallelGC", "-Xmx512m",
                      "-cp", str(jar), "tlc2.TLC", "-workers", "1", "-noGenerateSpecTE"], "1.8.0"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tlc-jar", type=Path, help="Also run pinned, independently implemented TLC")
    parser.add_argument("--out", type=Path, help="Fresh file for a machine-readable report")
    parser.add_argument("--quick", action="store_true", help="Only run raw TLA+ models and their controls")
    parser.add_argument("--traces", type=Path, help="Check a recorded Gate A event directory")
    parser.add_argument("--matrix", type=Path, help="Check all 48 recorded language and filter outcomes")
    parser.add_argument("--recovery", type=Path, help="Check observed review and export decisions at crash boundaries")
    args = parser.parse_args()
    if args.out and args.out.exists():
        parser.error("Select a fresh output file.")
    report = dict(schema="bolt.formal/1", tools={}, models={}, mutations={}, files={})
    with tempfile.TemporaryDirectory(prefix="bolt-spec-") as td:
        work = Path(td)
        for src in sorted(HERE.iterdir()):
            if src.suffix in (".tla", ".cfg", ".ts", ".py") or src.name in ("package.json", "package-lock.json"):
                report["files"][src.name] = digest(src)
            if src.suffix in (".tla", ".cfg", ".ts") or src.name == "package.json":
                shutil.copyfile(src, work/src.name)
        specs = dict(COVERAGE)
        if args.quick:
            del specs["filter.tla.ts"]
        if args.traces:
            from replay import project
            report["traces"] = project(args.traces, work)
            paths = report["traces"]["cases"]
            size = sum(len(case["steps"]) + 1 for case in paths)
            specs["BoltReplay"] = (size + len(paths), size, max(len(case["steps"]) for case in paths) + 1)
        if args.matrix:
            from replay import matrix
            report["matrix"] = matrix(args.matrix, work)
            specs["BoltMatrix"] = (96, 48, 1)
            if args.traces:
                require(report["matrix"]["binary_sha256"] == report["traces"]["binary_sha256"],
                        "The recordings came from different releases.")
        if args.recovery:
            from replay import recovery
            report["recovery"] = recovery(args.recovery, work)
            specs["BoltRecovery"] = (96, 64, 2)
        for engine, command, version in engines(args.tlc_jar):
            report["tools"][engine] = version
            for spec, expected in specs.items():
                if spec.endswith(".ts") and engine == "tlc":
                    continue
                stats = exercise(engine, command, work, spec, expected)
                prior = report["models"].setdefault(spec, {**stats, "engines": []})
                require(all(prior[k] == value for k, value in stats.items()), f"State counts disagree on {spec}")
                prior["engines"].append(engine)
            for mutation, (model, *_) in MUTATIONS.items():
                if model not in specs or (model.endswith(".ts") and engine == "tlc"):
                    continue
                finding = exercise(engine, command, work, model, mutation=mutation)
                m = report["mutations"].setdefault(mutation, {**finding, "engines": []})
                m["engines"].append(engine)
    if args.tlc_jar:
        report["tlc_sha256"] = TLC_SHA256
    if args.out:
        with args.out.open("x", encoding="utf-8") as f:
            json.dump(report, f, indent=2, sort_keys=True)
            f.write("\n")


if __name__ == "__main__":
    main()
