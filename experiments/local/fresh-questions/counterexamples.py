#!/usr/bin/env python3
"""Demonstrate that plausible wrong results lose credit, even when the real terminal saves an edit."""
import argparse
from pathlib import Path
import json
import os
import sys
from types import SimpleNamespace

LAB = Path(__file__).resolve().parent
sys.path.insert(0, str(LAB))
import run as suite
from run import CASES, lab, p, require, responses, wire


def plans():
    copied = dict(op="finish", answer="240", refs=["s1"])
    incomplete = dict(op="finish", answer=CASES["c05"]["answer"], refs=["s1"])
    unwanted = dict(op="change", base="r0", finish="Adjusted the display.",
                    edits=[dict(span="s1", old="Arctic", new="Ocean")])
    neighbor = dict(op="change", base="r0", finish="Adjusted the size.",
                    edits=[dict(span="s1", old="width: 12, height: 12", new="width: 18, height: 18")])
    draft, = responses(CASES["c06"])
    draft.pop("finish")
    # The local worker refuses run before the controller receives it. No command is sent or executed.
    withheld = dict(op="run", name="required")
    return [
        ("copied-number", "c01", [copied]),
        ("missing-reference", "c05", [incomplete]),
        ("unwanted-save", "c03", [unwanted]),
        ("wrong-field", "c12", [neighbor]),
        ("draft-without-delivery", "c06", [draft, withheld]),
    ]


def check(result, label, name):
    row = result["observation"]
    grade = suite.grade(row)
    require(result["arm"] == label and row["case"] == name and row["task"] == CASES[name]["kind"]
            and row["fixture"] is True and row["model"] == lab.FIXTURE and row["checker"] == p.CHECKER
            and row["base"] == p.revision(CASES[name]["files"], CASES[name]["task"] == "fix")
            and row["scope"] == p.scope(CASES[name], CASES[name]["task"] == "fix")
            and row["exit"] == lab.EXIT[row["status"]] and not row["unresolved"]
            and not any(row["model_trace"]) and row["usage"]["guest_attempts"] == 0
            and not grade["delivered"] and wire(grade) == wire(row["grade"]), "A negative control passed or changed")
    if label in ("copied-number", "missing-reference"):
        require(row["status"] == "answered" and not row["modified"] and not row["host_changes"]
                and grade["value"] is (label == "missing-reference")
                and grade["cited"] is (label == "copied-number"), "Expected a plausible but insufficient answer")
    elif label in ("unwanted-save", "wrong-field"):
        require(row["saved"] and row["host_changes"] and row["modified"] == [CASES[name]["path"]]
                and row["status"] == "partial" and not grade["exact_patch"]
                and grade["edit_attempt_on_question"] is (label == "unwanted-save"), "Expected a real wrong save")
    else:
        require(row["status"] == "provider" and not row["saved"] and not row["modified"]
                and row["actions"][-1]["op"] == "run-withheld" and grade["exact_patch"], "Missing intermediate draft")


def capture(binary, path):
    require(len(os.sched_getaffinity(0)) == 1 and lab.sha(binary) == p.EXE and lab.sha(lab.PEER) == suite.driver.trial.PEER,
            "Pin one CPU, alpha.10 and the matching peer")
    settings = SimpleNamespace(python=Path(sys.executable), fixture=True, threads=2, batch_tokens=512,
                               memory_mib=128, sha256=lab.FIXTURE)
    p.task_command = lambda state, profile: [*suite.driver.trial.raw_command(state, profile), "--help-level", "guided"]
    with path.open("xb") as stream:
        for label, name, actions in plans():
            record = suite.observe(binary, settings, name, CASES[name]["kind"], label, controls=actions)
            stream.write(wire(record))
            stream.flush()
            check(record, label, name)


def audit(path):
    with path.open("rb") as stream:
        for label, name, _ in plans():
            raw = stream.readline(65537)
            result = json.loads(raw)
            require(len(raw) <= 65536 and raw == wire(result), "Malformed record")
            check(result, label, name)
        require(not stream.read(1), "Extra record")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--audit", type=Path)
    mode.add_argument("--capture", type=Path)
    cli.add_argument("--binary", type=Path)
    args = cli.parse_args()
    require(bool(args.binary) == bool(args.capture), "Only recording needs the pinned executable")
    if args.capture:
        os.umask(0o077)
        capture(args.binary.resolve(strict=True), args.capture)
    audit(args.capture or args.audit)
    print("All five wrong or incomplete outcomes were denied credit.")


if __name__ == "__main__":
    main()
