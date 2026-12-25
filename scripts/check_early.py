#!/usr/bin/env python3
"""Measure a stale baseline, repair and two independent regrades in the offline guest.

The optional control is the last full-inventory checker. Both arms have the
same files, proposed edits, budgets and launcher. The audit only reads JSONL.
"""
import argparse
import copy
import json
import os
from pathlib import Path
import random
import tempfile
import time

from check_equivalence import fixture, LANGUAGES
from check_regrade import invoke
from compare import environment, require, sha, tree
from compare_task_launchers import check_trace
from search_fixtures import record


SEED = 540503
TASKS = ("stale", "repair", "repeat", "extend")
EXPECTED = {
    "stale": ("partial", 5, 1, 0),
    "repair": ("verified", 0, 3, 2),
    "repeat": ("failed", 1, 2, 1),
    "extend": ("failed", 1, 2, 2),
}


def inputs(language):
    plan, before, bad = fixture(language, "unchanged-source")
    _, _, good = fixture(language, "equivalent")
    stale = copy.deepcopy(plan)
    stale["structure"][0]["before"] = 2
    # A fourth call shifts every prior host row down by one. A new
    # condition deliberately contradicts only the previously passing fix.
    more = copy.deepcopy(plan)
    more["cases"].append(dict(name="more", args=[4], before=8, after=8))
    more["structure"].append(dict(name="no star", path=plan["entry"],
                                  literal="*", before=0, after=0))
    script = [
        dict(op="inspect", path=plan["entry"], start=1, end=len(before.splitlines())),
        dict(op="change", base="r0", edits=[dict(span="s1", replace=bad)]),
        dict(op="change", base="r1", edits=[dict(span="s2", replace=good)]),
    ]
    return dict(before=before, script=script, stale=stale, repair=plan, extended=more)


def exercise(binary, root, work, language, arm, tasks):
    source = inputs(language)
    entry = source["repair"]["entry"]
    scope = ["--base", root, "--file", entry, "--timeout", "240", "--task-launcher"]
    work.mkdir(mode=0o700)
    for name in ("repair", "stale", "extended"):
        (work / name).write_text(json.dumps(source[name]))
    args = ["fix", "Use multiplication in double and preserve all calls", "--provider", "session",
            "--max-decisions", "3", "--max-edits", "2", *scope, "--contract"]
    original = tree(root)
    task = None
    for name in tasks:
        script = b""
        if name in ("stale", "repair"):
            argv = [*args, work / name]
            if name == "repair":
                script = b"".join(json.dumps(a).encode() + b"\n" for a in source["script"])
        else:
            revision = history[0 if name == "repeat" else 1]["revision"]
            argv = ["check", "--candidate", task, "--expected-revision", revision, *scope,
                    "--contract", work / "extended"]
        begin = time.perf_counter_ns()
        rows = invoke(binary, work, name, argv, script)
        elapsed = (time.perf_counter_ns()-begin)//1000
        r = rows[-1].get("receipt")
        require(r, f"Missing {name} receipt, {str(rows[-1])[:360]}")
        print(language, arm, name, r["status"], r["usage"]["guest_attempts"], "starts",
              elapsed/1e6, "seconds", flush=True)
        trace = invoke(binary, work, name+"-trace", ["explain", r["task"]])
        recovery = invoke(binary, work, name+"-replay", ["recover", r["task"]])
        if name == "repair":
            task = r["task"]
            journal = work / "private" / (task+".bolt")
            digest = sha(journal)
            history = invoke(binary, work, name+"-history", ["revisions", task])[-1]["result"]["revisions"]
        if task:
            require(sha(journal) == digest, "Regrade changed the repair journal")
        require(tree(root) == original, "Changed the original checkout")
        result = dict(language=language, arm=arm, case=name, wall_us=elapsed, receipt=r,
                      grades=[e["data"] for e in rows if e.get("operation") == "evidence"],
                      trace=trace, replay=recovery, unchanged=True)
        if name == "repair":
            result["history"] = history
        validate(result)
        yield result


def validate(row):
    case, arm, r = row["case"], row["arm"], row["receipt"]
    status, code, old_count, short_count = EXPECTED[case]
    count = old_count if arm == "control" else short_count
    grades, trace, recovery = row["grades"], row["trace"], row["replay"]
    usage, time_us = r["usage"], row["wall_us"]
    require(arm in ("control", "current") and row["language"] in LANGUAGES, "Unknown arm")
    require(r["status"] == status and r["exit"] == code and row["unchanged"]
            and not r["unresolved_effects"] and not r["host_changes"] and time_us > 0,
            f"Unexpected {case} disposition")
    require(usage["guest_attempts"] == count and usage["checks"] == old_count
            and usage["decisions"] == (3 if case == "repair" else 0)
            and not any(usage.get(k) for k in ("api_key_calls", "chatgpt_requests", "local_requests",
                                              "codex_invocations", "bedrock_requests")),
            "Wrong dispatch count")
    require(len(grades) == old_count and grades[0] == r["before"]
            and (grades[-1] == r["after"] if case != "stale" else r["after"] is None),
            "Incomplete observation history")
    require(trace[-1]["receipt"] == r, "Receipt changed during replay")
    calls = ["zero", "negative", "positive"]
    if case in ("repeat", "extend"):
        calls.append("more")
    for i, g in enumerate(grades):
        failures = []
        if case == "stale":
            failures = ["old expression"]
        elif case in ("repair", "repeat") and i == 1:
            failures = ["old expression", "new expression"]
        elif case == "extend" and i == 1:
            failures = ["no star"]
        omitted = calls if (arm == "current" and failures and case != "extend") else []
        total = 5 if len(calls) == 3 else 7
        require(g["baseline"] == (i == 0) and g["total"] == total
                and g["failures"] == failures and g["skips"] == 0
                and g.get("not_run", []) == omitted
                and g["passed"] + len(failures) + len(omitted) == total,
                "Wrong witness, omissions or grade")
    if case == "repair":
        require([g["revision"] for g in grades[1:]] == [x["revision"] for x in row["history"]]
                and grades[-1]["revision"] == r["candidate"] and r["first_eligible_us"] is not None,
                "Did not retain exact private revisions")
    executed = [g for g in grades if not g.get("not_run")]
    if count:
        check_trace(r, trace, recovery, "per_task", executed)
    else:
        state = recovery[-1]["result"]
        require(state["state"] == "complete" and state["pending"] is None
                and state["launcher"] is None and not executed
                and not any(e["kind"] in ("intent","launcher") for e in state["events"]),
                "A baseline contradiction started a guest")
    for phase, g in (("baseline", r["before"]), ("candidate", r["after"])):
        if g is None:
            continue
        observed = [e["data"] for e in trace if e.get("operation") == "obligation"
                    and e["data"]["id"].startswith(phase+".")]
        missing = [e for e in observed if e["state"] == "unavailable"]
        require(len(observed) == g["total"] and all(not e["evidence_refs"] for e in missing)
                and [e["criterion"] for e in missing] == g.get("not_run", [])
                and [e["criterion"] for e in observed if e["state"] == "contradicted"] == g["failures"],
                "Obligations disagree with observations")


def pairs(languages, arms, cycles):
    rand = random.Random(SEED)
    for cycle in range(cycles):
        for lang in languages:
            order = rand.sample(arms, len(arms))
            for arm in order:
                yield cycle, lang, arm


def audit(path):
    with path.open() as data:
        h = json.loads(next(data))
        require(h["schema"] == "bolt.early/1" and h["seed"] == SEED
                and h["inputs"] == {lang:inputs(lang) for lang in h["languages"]},
                "Different inputs")
        require(h["arms"] in (["current"], ["current", "control"])
                and h["tasks"] in (list(TASKS), ["repair"]) and 1 <= h["cycles"] <= 100,
                "Unexpected order or sample size")
        held = {}
        samples = {}
        for i, lang, arm in pairs(h["languages"], h["arms"], h["cycles"]):
            for case in h["tasks"]:
                row = json.loads(next(data))
                require((row["cycle"], row["language"], row["arm"], row["case"]) ==
                        (i, lang, arm, case), "Missing or reordered work")
                validate(row)
                r = row["receipt"]
                if case == "repair":
                    attempts = [x["revision"] for x in row["history"]]
                if case in ("repeat", "extend"):
                    require(attempts[int(case == "extend")] == r["candidate"], "Regraded the wrong patch")
                if len(h["arms"]) == 2:
                    key = (i, lang, case)
                    common = [r[k] for k in ("base","candidate","patch_digest","status")]
                    if key in held:
                        require(held.pop(key) == common, "Wrong delivered revision")
                    else:
                        held[key] = common
                samples.setdefault((lang, arm, case), []).append(row["wall_us"])
        end = json.loads(next(data))
        require("final" in end and not held and not data.read(), "Incomplete run or extra events")
    for k, v in sorted(samples.items()):
        print(*k, len(v), "samples", sum(v)/1e6, "total seconds")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", type=Path)
    parser.add_argument("--control", type=Path)
    parser.add_argument("--audit", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--language", choices=LANGUAGES, action="append")
    parser.add_argument("--cycles", type=int, default=1)
    parser.add_argument("--repair-only", action="store_true")
    args = parser.parse_args()
    if args.audit:
        if args.binary or args.control or args.out:
            parser.error("Use --audit alone")
        return audit(args.audit)
    if not args.binary or not args.out or not 1 <= args.cycles <= 100:
        parser.error("Use BINARY --out FILE and 1 to 100 cycles")
    binaries = dict(current=args.binary.resolve(strict=True))
    if args.control:
        binaries["control"] = args.control.resolve(strict=True)
    langs = args.language or LANGUAGES
    tasks = ["repair"] if args.repair_only else list(TASKS)
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="bolt-structure-") as dirname, args.out.open("x") as out:
        root = Path(dirname)
        record(out, dict(schema="bolt.early/1", binaries={k:sha(v) for k,v in binaries.items()},
                         script=sha(Path(__file__)), arms=list(binaries), tasks=tasks,
                         languages=langs, inputs={lang:inputs(lang) for lang in langs}, seed=SEED,
                         cycles=args.cycles, initial=environment(), human_review_ms=None))
        for i, lang, arm in pairs(langs, list(binaries), args.cycles):
            project = root / f"project-{i}-{lang}"
            if not project.exists():
                project.mkdir(mode=0o700)
                content = inputs(lang)
                (project/content["repair"]["entry"]).write_text(content["before"])
            work = root / f"{arm}-{lang}-{i}"
            for row in exercise(binaries[arm], project, work, lang, arm, tasks):
                record(out, dict(cycle=i, **row))
        record(out, dict(final=environment()))
    audit(args.out)


if __name__ == "__main__":
    main()
