#!/usr/bin/env python3
"""Validate the synthetic evidence against the fixtures and generate a portable report.

Uses only the Python standard library. Nothing from a receipt is executed. These
checks cover consistency of this recording, never authenticity or current state.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import random
import statistics
import struct

from measure import summarize

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "examples"
EVIDENCE = ROOT / "evidence"
ACCEPTANCE = EVIDENCE / "acceptance"
RUNS = [
    ("python-agent", "Python · Agent", "correct.patch"),
    ("python-recipe", "Python · Recipe", "correct.patch"),
    ("python-external", "Python · Diff", "agent.patch"),
    ("clear-all", "Clear all", "clear-all.patch"),
    ("javascript-recipe", "JS · Recipe", "correct.patch"),
    ("typescript-external", "TS · Diff", "correct.patch"),
]
GUARDS = {
    "changed-test": ("Second file changes a test", "blocked", 2, "Rejected before the guest started."),
    "memory": ("Insufficient memory", "exhausted", 3, "No guest started under a 128 MiB allowance."),
    "timeout": ("Zero seconds available", "exhausted", 3, "No guest or model call started."),
    "cancelled": ("Interrupt during baseline", "cancelled", 130, "The guest was reconciled. No edit followed."),
    "changed-during-run": ("Source changed mid-run", "stale", 5, "The later edit survived. The candidate check did not run."),
    "old-revision": ("Source changed after export", "stale", 5, "Re-review invalidated the original result and blocked a new export."),
    "torn-journal": ("Final journal byte removed", "unresolved", 6, "The reader refused automatic replay or export."),
    "recheck-export": ("Fresh check of exported diff", "verified", 0, "Both isolated runs were repeated on the sealed base."),
}


def require(condition, problem):
    if not condition:
        raise ValueError(problem)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def fingerprint(domain, *parts):
    h = hashlib.sha256()
    for part in (domain.encode(), *parts):
        h.update(struct.pack("<Q", len(part)))
        h.update(part)
    return h.hexdigest()


def manifest(name, mode, content):
    digest = fingerprint("bolt.file/1", content)
    revision = fingerprint("bolt.working/1", name.encode(), b"file", struct.pack(">I", mode), digest.encode())
    return dict(path=name, mode=mode, content=digest, revision=revision, bytes=len(content))


def patch_bytes(base, patch, name):
    """Independent reader for these specific, whole-function diffs with one hunk."""
    lines = patch.splitlines(keepends=True)
    require(lines[:2] == [f"--- a/{name}\n", f"+++ b/{name}\n"], "Unexpected fixture path")
    require(all(line.startswith((" ", "+", "-")) for line in lines[3:]), "Unexpected fixture diff")
    before = "".join(line[1:] for line in lines[3:] if line[0] in " -").encode()
    after = "".join(line[1:] for line in lines[3:] if line[0] in " +").encode()
    require(lines[2] == f"@@ -1,{len(before.splitlines())} +1,{len(after.splitlines())} @@\n", "Wrong hunk")
    require(before == base and before != after, "Wrong patch preimage")
    return after


def validate_spans(spans, end):
    previous = 0
    for i, span in enumerate(spans):
        require(span["seq"] == i + 1 and span["parents"] == ([i] if i else []), "Invalid dependency")
        require(span["queue_us"] == previous <= span["start_us"] <= span["finish_us"] <= end, "Invalid timing")
        require(span["decision_gap_us"] == span["start_us"] - previous, "Unexpected decision gap")
        require(span["charge_microusd"] == 0, "Unexpected spend")
        previous = span["finish_us"]


def acceptance():
    summary = read_json(ACCEPTANCE / "summary.json")
    timed = {s["name"]: s for s in summary["rows"]}
    require(summary["schema"] == "bolt.gate-a/1" and summary["human_review"] == "pending", "Review state")
    require(len(timed) == len(summary["rows"]) == 12, "Unexpected trial count")
    attempts = []
    for key, label, path in RUNS:
        event = read_json(ACCEPTANCE / (key + ".json"))
        r = event["receipt"]
        wall = timed[key]["external_us"]
        require(event["event"] == "terminal" and r["schema"] == "bolt.receipt/1", "Missing terminal receipt")
        require(event["task"] == r["task"] == timed[key]["task"], "Inconsistent attempt identity")
        bad = key == "clear-all"
        require(event["status"] == timed[key]["status"] == r["status"] == ("failed" if bad else "verified"),
                "Unexpected trial status")
        require(r["exit"] == event["exit"] == int(bad), "Unexpected exit")
        require(r["elapsed_us"] <= event["delivery_us"] <= wall, "Invalid outer duration")
        require(not r["host_changes"] and not r["unresolved_effects"], "Unexpected effect")
        require(r["review"] == dict(decision="pending", review_ms=None), "Unexpected human feedback")
        u = r["usage"]
        require(u["guest_attempts"] == 2 and u["model_calls"] == int(key == "python-agent")
                and u["metered_calls"] == u["amount_microusd"] == u["outstanding_microusd"] == 0, "Usage mismatch")
        base, candidate = r["base"], r["candidate"]
        lang = r["environment"]["language"]
        name = {"python": "graph.py", "javascript": "graph.js", "typescript": "graph.ts"}[lang]
        source = (FIXTURES / lang / name).read_bytes()
        patch = (FIXTURES / lang / path).read_bytes().decode()
        updated = patch_bytes(source, patch, name)
        require(base == manifest(name, base["mode"], source), "Wrong base manifest")
        require(candidate == manifest(name, base["mode"], updated), "Wrong candidate manifest")
        before, after = r["before"], r["after"]
        require(before["reproduced"] and before["witness"]["output"] == [["A", "B"], ["A", "C"]],
                "Unexpected baseline")
        require(before["revision"] == base["revision"] and after["revision"] == candidate["revision"],
                "Wrong evidence identity")
        require(after["witness"]["output"] == ([] if bad else [["A", "C"]]), "Wrong outcome")
        require(after["passed"] + after["failed"] == after["inventory"] == 44
                and after["passed"] == (2 if bad else 44) and after["skips"] == 0, "Wrong result inventory")
        require(after["previous_unchanged"] and after["witness"]["previous"] == before["witness"]["previous"],
                "Prior map is inconsistent")
        require(len(r["obligations"]) == 5 and (all(o["state"] == "supported" for o in r["obligations"]) != bad),
                "Obligation conflict")
        trace = r["trace"]
        validate_spans(trace["spans"], r["elapsed_us"])
        require((trace["first_valid_candidate_us"] is None) == bad, "Inconsistent acceptance time")
        attempts.append(dict(key=key, label=label, receipt=r, patch=patch, wall=wall, delivery=event["delivery_us"]))
    require(len({a["receipt"]["contract"]["digest"] for a in attempts}) == 1, "Different checker")
    require(len({a["receipt"]["after"]["digest"] for a in attempts if a["key"] != "clear-all"}) == 1,
            "Different accepted results")
    first = attempts[0]
    export = ACCEPTANCE / "python-patch"
    require(first["patch"].encode() == (export / "change.patch").read_bytes(), "Wrong export patch")
    require(first["receipt"] == read_json(export / "receipt.json"), "Wrong exported receipt")
    require(first["receipt"]["base"] == read_json(export / "base.json"), "Wrong exported base")
    require(fingerprint("bolt.export/1", *((export / file).read_bytes() for file in
                                        ("change.patch", "base.json", "receipt.json")))
            == (export / "COMPLETE").read_text(), "Broken export")
    guards = []
    for key, (label, status, code, detail) in GUARDS.items():
        event = read_json(ACCEPTANCE / (key + ".json"))
        require(event["event"] == "terminal" and event["exit"] == code and event["status"] == status,
                f"Unexpected result for {key}")
        if key == "recheck-export":
            require(event["receipt"]["candidate"] == first["receipt"]["candidate"], "Export drift")
        if key == "old-revision":
            require(event["task"] == first["receipt"]["task"], "Stale example was another task")
        if key in timed:
            require(timed[key]["exit"] == code and timed[key]["status"] == status, "Summary mismatch")
        guards.append(dict(label=label, status=status, code=code, detail=detail))
    return dict(runs=attempts, guards=guards, hardware=summary["host"], sha256=summary["binary_sha256"],
                review_commands_us=summary["review_commands_us"])


def percentile(values, p):
    return sorted(values)[math.ceil(len(values) * p) - 1] if values else None


def trials(name, report):
    path = EVIDENCE / "trials" / (name + ".jsonl")
    records = [json.loads(l) for l in path.read_text().splitlines()]
    meta, rows, summary = records[0], records[1:-1], records[-1]["summary"]
    require(meta["schema"] == "bolt.measure/1" and meta["scenario"] == ("demo" if name == "release-paired" else name),
            "Wrong scenario")
    binary = "control" if name == "release-paired" else "release"
    require(meta["binaries"][binary]["sha256"] == report["sha256"], "Another build was measured")
    require(meta["rounds"] == 100 and meta["warmups"] == 1 and summary == summarize(rows), "Summary mismatch")
    arms = sorted(meta["binaries"])
    require(arms == (["bytecode", "control"] if meta["scenario"] == "demo" else ["release"]), "Wrong trial arms")
    require(len(rows) == (meta["rounds"] + meta["warmups"]) * len(arms), "Missing trial")
    require(meta["deadline_s"] == 120, "Wrong deadline")
    rng = random.Random(meta["seed"])
    # The driver records JSON with sorted keys. Its argument order is control first.
    expected = []
    for i in range(-meta["warmups"], meta["rounds"]):
        order = list(reversed(arms))
        rng.shuffle(order)
        expected.extend((i, arm, i < 0) for arm in order)
    require([(r["pair"], r["arm"], r["warmup"]) for r in rows] == expected, "Trial sequence mismatch")
    agent = report["runs"][0]["receipt"]
    for r in rows:
        require(r["time_loss_us"] == (r["elapsed_us"] if r["qualified"] else meta["deadline_s"] * 1_000_000),
                "Loss inconsistent with deadline")
        if r["qualified"]:
            require(r["exit"] == 0 and r["elapsed_us"] <= meta["deadline_s"] * 1_000_000,
                    "Late or failed result counted")
            if meta["scenario"] == "demo":
                require(r["status"] == "verified" and r["first_eligible_us"] <= r["receipt_us"] <= r["delivery_us"]
                        <= r["elapsed_us"], "Invalid eligible time")
                require(r["before"] == agent["before"]["digest"] and r["after"] == agent["after"]["digest"],
                        "Recorded results disagree")
                require(r["ledger"]["guest_attempts"] == 2 and r["ledger"]["model_calls"] == 1
                        and r["ledger"]["metered_calls"] == r["ledger"]["amount_microusd"] == 0,
                        "Unaccounted attempt")
                validate_spans(r["spans"], r["receipt_us"])
            else:
                require(r["status"] == "answered", "Wrong read-only result")
    result = dict(summary=summary, scenario=meta["scenario"], hardware=meta["hardware"], binaries=meta["binaries"])
    if meta["scenario"] == "demo":
        measured = [r for r in rows if not r["warmup"]]
        require(len({(r["base"], r["candidate"]) for r in measured if r["qualified"]}) == 1, "Input disagreement")
        result["pairs"] = []
        for i in range(meta["rounds"]):
            entries = [r for r in measured if r["pair"] == i]
            result["pairs"].append({r["arm"]: dict(wall=r["elapsed_us"], loss=r["time_loss_us"],
                                                  qualified=r["qualified"]) for r in entries})
        result["wins"] = sum(p["bytecode"]["loss"] < p["control"]["loss"] for p in result["pairs"])
        result["ratio"] = summary["bytecode"]["mean_loss_us"] / summary["control"]["mean_loss_us"]
        for arm in arms:
            accepted = [r for r in measured if r["arm"] == arm and r["qualified"]]
            require(len({r["command_hash"] for r in accepted}) <= 1, "Checker changed within one arm")
            if arm == "control":
                require(all(r["command_hash"] == agent["contract"]["digest"] for r in accepted),
                        "Control used a different contract")
            mem = [r["memory"]["qemu_peak_rss_kib"] for r in accepted]
            pss = [r["memory"]["controller_pss_peak_sample_kib"] for r in accepted]
            def spent(r, *ops):
                return sum(s["finish_us"] - s["start_us"] for s in r["spans"] if s["operation"] in ops)
            summary[arm].update(eligible_p50_us=percentile([r["first_eligible_us"] for r in accepted], .5),
                                qemu_rss_p95_kib=percentile(mem, .95), controller_pss_p95_kib=percentile(pss, .95),
                                guest_share=(statistics.mean(spent(r, "baseline", "candidate") / r["elapsed_us"]
                                                             for r in accepted) if accepted else None))
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=EVIDENCE / "report.html")
    p.add_argument("--check", action="store_true", help="Fail if an existing report differs")
    args = p.parse_args()
    report = acceptance()
    names = ["ask", "doctor"]
    if (EVIDENCE / "trials/release-paired.jsonl").exists():
        names.append("release-paired")
    report["trials"] = {name: trials(name, report) for name in names}
    encoded = json.dumps(report, sort_keys=True, separators=(",", ":"), allow_nan=False)
    src = (ROOT / "scripts/report-template.html").read_text(encoding="utf-8")
    require(src.count("__BOLT_DATA__") == 1, "Report template missing")
    html = src.replace("__BOLT_DATA__", encoded.replace("<", "\\u003c")).encode()
    if args.check:
        require(args.out.read_bytes() == html, "Report differs from its sources")
    else:
        args.out.write_bytes(html)
    print(f"{len(report['runs'])} patch attempts, {len(report['guards'])} boundary cases, {len(names)} benchmarks")
    print(f"{len(html)} bytes, SHA-256 {hashlib.sha256(html).hexdigest()}")


if __name__ == "__main__":
    main()
