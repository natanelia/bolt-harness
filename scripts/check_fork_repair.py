#!/usr/bin/env python3
"""Reopen the public JS repair, add development examples and replay the known release.

This is a scripted two-span edit using upstream source. Neither repair is a new
model run. Only the configured offline guest may execute JavaScript.
"""
import argparse
import json
import os
from pathlib import Path

from camelcase_public import FIXTURE, patched
from check_evidence import digest
from check_regrade import create_case, invoke
from compare import ROOT, require, sha, terminal, tree
from compare_task_launchers import check_trace


def actions():
    old = patched("codex").decode().splitlines(keepends=True)
    new = patched("release").decode().splitlines(keepends=True)
    start = "export default function camelCase(input, options) {\n"
    boundary = old.index(start)
    split = new.index(start)
    return [
        dict(op="inspect", path="index.js", start=1, end=boundary),
        dict(op="inspect", path="index.js", start=boundary+1, end=len(old)),
        dict(op="change", base="r1", edits=[
            dict(span="s1", replace="".join(new[:split])),
            dict(span="s2", replace="".join(new[split:])),
        ]),
        dict(op="finish", refs=["s3"], answer=(
            "This comparison uses the upstream 10.0.1 implementation. It groups combining marks "
            "with their base letter when detecting boundaries. Check the full upstream diff "
            "before adopting the other changes in this release."
        )),
    ]


def exercise(exe, folder):
    require(not folder.is_relative_to(ROOT), "Use a new private directory outside the repository")
    os.umask(0o077)
    folder.mkdir(mode=0o700)
    _, original, script, extended = create_case("javascript", folder)
    initial = tree(FIXTURE)

    def run(label, argv, data):
        rows = invoke(exe, folder, label, argv, data)
        r = rows[-1]["receipt"]
        print(label, r["status"], r["task"], r["elapsed_us"], flush=True)
        require(r["status"] == "verified", "No verified candidate")
        for op in ("explain", "recover", "revisions"):
            invoke(exe, folder, label+"-"+op, [op, r["task"]])
        return r

    first = run("fix", original, script)
    journal = folder / "private" / (first["task"]+".nymcode")
    prior = sha(journal)
    fork = original.copy()
    fork[1] = "Apply the approved upstream release to address all 32 development cases and cite the change."
    fork[fork.index("--contract")+1] = extended
    fork.extend(["--fork", first["task"], "--at", first["candidate"]])
    data = b"".join(json.dumps(row).encode() + b"\n" for row in actions())
    second = run("fork", fork, data)
    for name, r in (("fix", first), ("fork", second)):
        review = invoke(exe, folder, name+"-review", ["review", r["task"]])
        require(review[-1]["receipt"] == r, "Changed review")
    require(initial == tree(FIXTURE) and prior == sha(journal), "Changed checkout or source task")
    (folder / "inputs.json").write_text(json.dumps(dict(
        version=1, binary=sha(exe), fixture=sha(FIXTURE/"index.js"),
        basic=sha(FIXTURE/"acceptance.json"), extended=sha(extended),
        release=sha(FIXTURE/"release.patch"), same_checkout=initial == tree(FIXTURE),
        journal_before=prior, journal_after=sha(journal)
    ), indent=2) + "\n")


def verify(folder):
    meta = json.loads((folder/"inputs.json").read_bytes())
    require(meta["same_checkout"] and meta["journal_before"] == meta["journal_after"]
            and meta["fixture"] == sha(FIXTURE/"index.js")
            and meta["basic"] == sha(FIXTURE/"acceptance.json")
            and meta["extended"] == sha(FIXTURE/"extended.json")
            and meta["release"] == sha(FIXTURE/"release.patch"), "Wrong source or recorded mutation")

    def read(label):
        return terminal((folder / (label+".jsonl")).read_bytes())

    def audit(label, expected, turns, patch):
        rows = read(label)
        r = rows[-1]["receipt"]
        require(rows[-1]["exit"] == r["exit"] == 0 and r["status"] == "verified"
                and r["provider"] == "session" and r["intent"] == "fix"
                and not r["unresolved_effects"] and not r["host_changes"], "Wrong verdict")
        usage = r["usage"]
        require(usage["edits"] == len(expected)-1 and usage["decisions"] == turns
                and usage["guest_attempts"] == usage["checks"] == len(expected)
                and usage["codex_invocations"] == usage["chatgpt_requests"] == usage["api_key_calls"] == 0,
                "Unexpected work")
        grades = [e["data"] for e in rows if e.get("operation") == "evidence"]
        require([g["passed"] for g in grades] == expected and all(
            g["total"] == expected[0] and not g["skips"] and g["contract"] == r["contract"]
            and g["baseline"] == (i == 0) for i,g in enumerate(grades))
            and r["before"] == grades[0] and r["after"] == grades[-1], "Wrong inventory")
        prompts = [e for e in rows if e["event"]=="decision_required"]
        require(len(prompts) == turns and prompts[-1]["pending"] == "explain_change"
                and prompts[-1]["edits_left"] == 0 and r["references"][0]["revision"] == r["candidate"]
                and r["first_eligible_us"] < r["elapsed_us"], "Missing explanation or extra edit allowed")
        body = (FIXTURE / (patch+".patch")).read_bytes().decode()
        require(digest("bolt.patch/1", json.dumps(body,ensure_ascii=False).encode()) == r["patch_digest"]
                and read(label+"-review")[-1]["receipt"] == r, "Wrong final diff or changed review")
        trace = read(label+"-explain")
        check_trace(r, trace, read(label+"-recover"), "per_task", grades)
        return r, grades, prompts, read(label+"-revisions")[-1]["result"]["revisions"]

    parent, _, _, old = audit("fix", [22,22], 3, "codex")
    child, grades, prompts, revisions = audit("fork", [32,22,32], 4, "canonical-release")
    link = child["parent"]
    require(parent["task"] == link["task"] != child["task"] and parent["base"] == child["base"]
            and link["extension"]["contract"] == parent["contract"] != child["contract"]
            and link["extension"]["primary"] == 22 and link["extension"]["counts"] == 0
            and link["prior_check"] == old[0]["check_digest"] != revisions[0]["check_digest"]
            and link["revision"] == old[0]["revision"] == parent["candidate"] == revisions[0]["revision"]
            == grades[1]["revision"] == prompts[0]["revision"] != child["candidate"]
            and revisions[1]["revision"] == child["candidate"], "Lost lineage")
    failures = [c["name"] for c in json.loads((FIXTURE/"extended.json").read_bytes())["cases"][22:]]
    require(grades[1]["failures"] == failures, "Unexpected counterexamples")
    sequence = [e["seq"] for e in read("fork") if e.get("operation")=="evidence"]
    require(sequence[1] < prompts[0]["seq"] < sequence[2] < prompts[-1]["seq"],
            "The agent acted before the fresh grade or bypassed the final check")
    print("Verified public fork, five starts, restored 22/32, release 32/32, original unchanged")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("binary", nargs="?", type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--replay", action="store_true")
    a = p.parse_args()
    require(a.replay == (a.binary is None), "Supply the binary or --replay")
    if not a.replay:
        exercise(a.binary.resolve(strict=True), a.out.resolve())
    verify(a.out)


if __name__=="__main__":
    main()
