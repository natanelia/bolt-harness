#!/usr/bin/env python3
"""Verify retained private candidates without exporting a patch or buying a decision.

The live arm requires the pinned offline guest. The audit arm loads only
portable events and the frozen public fixtures. It never replays an effect.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess

import check_dedent
from compare import ROOT, require, sha, terminal, tree
from compare_task_launchers import arguments, check_trace


JS = ROOT / "tests/fixtures/camelcase"
CASES = ("python", "javascript")


def create_case(language, folder):
    if language == "python":
        args, body = arguments("repair", "per_task")
        base = check_dedent.FIXTURE
        original = json.loads((base / "acceptance.json").read_bytes())
        # Exercise the count that moves down one row when we append a guest call.
        original["structure"] = [
            dict(name="keep public dedent function", path=check_dedent.ENTRY,
                 literal="def dedent(text):", before=1, after=1)
        ]
        (folder / "original.json").write_text(json.dumps(original, indent=2) + "\n")
        args[args.index("--contract")+1] = folder / "original.json"
        original["cases"].append(dict(name="preserve relative indentation", args=["  bolt\n  stage\n"],
                                      before="bolt\nstage\n", after="bolt\nstage\n"))
        original["structure"].append(dict(name="keep pattern dependency", path=check_dedent.ENTRY,
                                           literal="import re", before=1, after=1))
        extended = folder / "extended.json"
        extended.write_text(json.dumps(original, indent=2) + "\n")
        return base, args, body, extended
    goal = ("Fix camelcase issue 119. Preserve a lower-to-upper word boundary after a lowercase "
            "letter and its combining marks. Keep the original marks, punctuation, digits and case "
            "options. Explain the repair using a current citation.")
    args = ["fix", goal, "--base", JS, "--file", "index.js", "--contract", JS / "acceptance.json",
            "--provider", "session", "--explain-change", "--max-decisions", "6", "--max-edits", "2",
            "--timeout", "240", "--task-launcher"]
    return JS, args, (JS / "actions.jsonl").read_bytes(), JS / "extended.json"


def invoke(exe, folder, label, args, data=b""):
    p = subprocess.run([exe, "--json", "--state", folder / "private", *args],
                       cwd=folder, env=dict(PATH=os.defpath, HOME=str(folder), NO_COLOR="1"),
                       input=data, capture_output=True, timeout=320)
    with (folder / (label+".jsonl")).open("xb") as file:
        file.write(p.stdout)
    rows = terminal(p.stdout)
    require(p.returncode == rows[-1]["exit"] and not p.stderr, "Unconfirmed process outcome")
    return rows


def run(exe, folder, language):
    folder.mkdir(mode=0o700)
    base, args, body, extended = create_case(language, folder)
    start = tree(base)

    def observe(label, argv, data=b""):
        rows = invoke(exe, folder, label, argv, data)
        receipt = rows[-1]["receipt"]
        print(language, label, rows[-1]["status"], receipt["task"], receipt["elapsed_us"], flush=True)
        for op in ("explain", "recover"):
            invoke(exe, folder, label+"-"+op, [op, receipt["task"]])
        return receipt

    original = observe("fix", args, body)
    task = original["task"]
    journal = folder / "private" / (task+".bolt")
    digest = sha(journal)
    history = invoke(exe, folder, "revisions", ["revisions", task])[-1]["result"]["revisions"]
    for row in history:
        command = ["check", "--candidate", task, "--base", base, "--contract", extended,
                   "--file", args[args.index("--file")+1], "--timeout", "240", "--task-launcher"]
        if language == "python":
            command.extend(["--expected-revision", row["revision"]])
        observe(f"check{row['index']}", command)
        require(sha(journal) == digest and tree(base) == start, "Changed parent or checkout")
    invoke(exe, folder, "review", ["review", task])
    require(sha(journal) == digest and tree(base) == start, "Review mutated source or history")
    with (folder / "inputs.json").open("x") as file:
        print(json.dumps(dict(version=1, binary=sha(exe), original=sha(args[args.index("--contract")+1]),
                              expanded=sha(extended), entry=sha(base / args[args.index("--file")+1]),
                              journal_before=digest, journal_after=sha(journal),
                              same_checkout=tree(base)==start), indent=2), file=file)


def verify(folder, language):
    python = language == "python"
    base = check_dedent.FIXTURE if python else JS
    entry = check_dedent.ENTRY if python else "index.js"
    plans = folder if python else base
    original = plans / ("original.json" if python else "acceptance.json")
    extended = plans / "extended.json"
    meta = json.loads((folder / "inputs.json").read_bytes())
    require(meta["original"] == sha(original) and meta["expanded"] == sha(extended)
            and meta["entry"] == sha(base/entry) and meta["same_checkout"]
            and meta["journal_before"] == meta["journal_after"], "Changed case or recorded mutation")
    old, new = [json.loads(p.read_bytes()) for p in (original, extended)]
    require(all(new.get(key, [])[:len(old.get(key, []))] == old.get(key, [])
                for key in ("cases", "structure")), "Old expectations modified")

    def load(label):
        return terminal((folder / (label+".jsonl")).read_bytes())

    def audit(label, expected, total, decisions):
        rows = load(label)
        r = rows[-1]["receipt"]
        grades = [e["data"] for e in rows if e.get("operation") == "evidence"]
        passed = expected[-1] == total
        usage = r["usage"]
        require(r["status"] == rows[-1]["status"] == ("verified" if passed else "failed")
                and rows[-1]["exit"] == r["exit"] == int(not passed)
                and (r["first_eligible_us"] is not None) == passed
                and usage["decisions"] == decisions
                and r["provider"] == ("session" if decisions else "none")
                and r["intent"] == ("fix" if decisions else "check")
                and usage["api_key_calls"] == usage["codex_invocations"] == usage["chatgpt_requests"] == 0
                and usage["checks"] == usage["guest_attempts"] == len(expected)
                and not r["host_changes"] and not r["unresolved_effects"], "Wrong outcome or charge")
        require([g["passed"] for g in grades] == expected and grades[0] == r["before"]
                and grades[0]["revision"] == r["base"] and grades[-1] == r["after"]
                and grades[-1]["revision"] == r["candidate"]
                and all(g["contract"] == r["contract"] and g["total"] == total and g["skips"] == 0
                        and g["baseline"] == (i == 0) for i,g in enumerate(grades)),
                "Lost a frozen case or revision")
        check_trace(r, load(label+"-explain"), load(label+"-recover"), "per_task", grades)
        return r, grades

    parent, prior = audit("fix", [17,11,17] if python else [22,22], 17 if python else 22, 4 if python else 3)
    require(load("review")[-1]["receipt"] == parent, "Parent receipt changed")
    history = load("revisions")[-1]["result"]["revisions"]
    seen = {parent["task"]}
    for i, (row, earlier) in enumerate(zip(history, prior[1:], strict=True), start=1):
        expected = ([19,13] if i == 1 else [19,19]) if python else [32,22]
        child, grades = audit(f"check{i}", expected, expected[0], 0)
        link = child["parent"]
        source = link["regrade"]["original"]
        require(child["base"] == parent["base"] and row["index"] == link["branch"] == i
                and row["revision"] == link["revision"] == earlier["revision"] == child["candidate"]
                and child["task"] not in seen and child["contract"] != parent["contract"]
                and link["task"] == parent["task"] and row["check_digest"]
                and link["prior_check"] == row["check_digest"]
                and source["contract"] == parent["contract"] and source["baseline"]
                and source["primary"] == len(old["cases"]) and source["counts"] == len(old.get("structure", [])),
                "Reused task or wrong prior evidence")
        failures = earlier["failures"] if python else [c["name"] for c in new["cases"][22:]]
        require(grades[-1]["failures"] == failures, "Wrong failure identity")
        seen.add(child["task"])
    print(f"{language} checked {len(history)} retained revisions and {len(prior)+2*len(history)} fresh grades")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("binary", type=Path, nargs="?")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--case", choices=CASES)
    p.add_argument("--replay", action="store_true")
    a = p.parse_args()
    require(a.replay == (a.binary is None), "Supply a binary for a fresh run or --replay for an audit")
    path = a.out.resolve()
    if not a.replay:
        require(not path.is_relative_to(ROOT), "Use a fresh output directory outside the repository")
        os.umask(0o077)
        path.mkdir(mode=0o700)
    for language in ([a.case] if a.case else CASES):
        folder = path / language
        if not a.replay:
            run(a.binary.resolve(strict=True), folder, language)
        verify(folder, language)


if __name__ == "__main__":
    main()
