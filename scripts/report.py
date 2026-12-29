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
import sys
import tempfile

import ci_check as ci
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
    ("both-removed", "Keep B→B", "both-removed.patch"),
    ("javascript-recipe", "JS · Recipe", "correct.patch"),
    ("typescript-external", "TS · Diff", "correct.patch"),
]
GUARDS = {
    "changed-patch": ("Diff changed after preview", "stale", 5, "No guest started for the unreviewed candidate."),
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


# Independent reconstruction of Frozen::new from the source distributed
# with this recording. The order is part of the versioned contract.
FROZEN_FILES = (
    "src/checker.rs", "src/edits.rs", "src/guest.rs", "src/receipt.rs", "src/engine.rs",
    "src/source.rs", "src/store.rs", "src/runtime.rs", "src/problem.rs", "src/main.rs",
    "src/ui.rs", "src/sink.rs", "src/bundle.rs", "src/preview.rs", "Cargo.toml", "Cargo.lock",
)


def frozen_contract(image, root=ROOT):
    cases, expected = [], []
    for i, (graph, removed) in enumerate(ci.cases()):
        links = [list(edge) for edge in graph.split()]
        cases.append(dict(id=i, links=links, removed=list(removed)))
        expected.append([edge for edge in links if set(edge).isdisjoint(removed)])
    inventory = json.dumps([cases, expected], separators=(",", ":")).encode("ascii")
    return ci.digest(b"stale-link/1", ci.POLICY.encode(), image.encode(),
                     *((root / name).read_bytes() for name in FROZEN_FILES), inventory)


def acceptance():
    summary = read_json(ACCEPTANCE / "summary.json")
    require(summary["binary_sha256"] == ci.EXECUTABLE and frozen_contract(ci.IMAGE) == ci.CONTRACT,
            "Release executable, sources or frozen cases differ from the CI pins")
    timed = {s["name"]: s for s in summary["rows"]}
    require(summary["schema"] == "bolt.gate-a/1" and summary["human_review"] == "pending", "Review state")
    require(len(timed) == len(summary["rows"]) == 14, "Unexpected trial count")
    attempts = []
    for key, label, path in RUNS:
        event = read_json(ACCEPTANCE / (key + ".json"))
        r = event["receipt"]
        wall = timed[key]["external_us"]
        require(event["event"] == "terminal" and r["schema"] == "bolt.receipt/1", "Missing terminal receipt")
        require(event["task"] == r["task"] == timed[key]["task"], "Inconsistent attempt identity")
        bad = key in {"clear-all", "both-removed"}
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
        require(after["witness"]["output"] == ([] if key == "clear-all" else [["A", "C"]]), "Wrong outcome")
        require(after["passed"] + after["failed"] == after["inventory"] == 44
                and after["passed"] == {"clear-all": 2, "both-removed": 30}.get(key, 44)
                and after["skips"] == 0, "Wrong result inventory")
        if key == "both-removed":
            fail = after["first_failure"]
            require(fail["id"] == 5 and fail["removed"] == ["B"] and fail["expected"] == [list("AA")]*2
                    and fail["actual"] == [list("BB"), list("AA"), list("AA")]
                    and fail["links"] == [list(e) for e in ["BB", "AA", "AA", "CB"]]
                    and after["boundary"]["output"] == before["witness"]["previous"], "Wrong self-link witness")
        require(after["previous_unchanged"] and after["witness"]["previous"] == before["witness"]["previous"],
                "Prior map is inconsistent")
        require(len(r["obligations"]) == 5 and (all(o["state"] == "supported" for o in r["obligations"]) != bad),
                "Obligation conflict")
        trace = r["trace"]
        validate_spans(trace["spans"], r["elapsed_us"])
        require((trace["first_valid_candidate_us"] is None) == bad, "Inconsistent acceptance time")
        attempts.append(dict(key=key, label=label, receipt=r, patch=patch, wall=wall, delivery=event["delivery_us"]))
    require({a["receipt"]["contract"]["digest"] for a in attempts} == {ci.CONTRACT}, "Different checker")
    require({a["receipt"]["environment"]["runner"] for a in attempts} == {ci.IMAGE}, "Different runner")
    require(len({a["receipt"]["after"]["digest"] for a in attempts if a["receipt"]["status"] == "verified"}) == 1,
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
    release = meta["binaries"][binary]
    require(release["sha256"] == report["sha256"] and release["runner"] == ci.IMAGE,
            "Another build or guest was measured")
    require(meta["language"] == "python" and meta["hardware"] == report["hardware"],
            "Unexpected language or measurement host")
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
        require(type(r["qualified"]) is bool and ci.integer(r["elapsed_us"]) and r["elapsed_us"] > 0,
                "Missing duration or qualification")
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
                require([s["operation"] for s in r["spans"]] == ["setup", "isolation", "baseline", "model_decision",
                                                                 "seal", "candidate", "acceptance"]
                        and all(s["outcome"] == "complete" for s in r["spans"]), "Incomplete agent operation")
                require(all(s["metrics"]["command_exit"] == s["metrics"]["driver_exit"] == 0
                            and not s["metrics"]["truncated"] and s["metrics"]["guest_driver_us"] > 0
                            for s in r["spans"] if s["operation"] in ("baseline", "candidate")),
                        "Missing guest timing or check evidence")
                require(r["ledger"]["outstanding_microusd"] == 0 and r["review"] ==
                        {"decision": "pending", "review_ms": None}, "Unexpected charge or review")
            else:
                require(r["status"] == "answered", "Wrong read-only result")
    result = dict(summary=summary, scenario=meta["scenario"], hardware=meta["hardware"], binaries=meta["binaries"])
    if meta["scenario"] == "demo":
        measured = [r for r in rows if not r["warmup"]]
        # Bundled demos seal mode 0644. The separate acceptance suite reads
        # the private fixture on disk, which can have another mode and ID.
        path = FIXTURES/"python"
        before = (path/"graph.py").read_bytes()
        after = patch_bytes(before, (path/"correct.patch").read_text(encoding="utf-8"), "graph.py")
        identities = tuple(manifest("graph.py", 0o644, data)["revision"] for data in (before, after))
        require({(r["base"], r["candidate"]) for r in rows if r["qualified"]} == {identities},
                "Unexpected bundled base or candidate")
        result["pairs"] = []
        for i in range(meta["rounds"]):
            entries = [r for r in measured if r["pair"] == i]
            result["pairs"].append({r["arm"]: dict(wall=r["elapsed_us"], loss=r["time_loss_us"],
                                                  qualified=r["qualified"]) for r in entries})
        result["wins"] = sum(p["bytecode"]["loss"] < p["control"]["loss"] for p in result["pairs"])
        result["ratio"] = summary["bytecode"]["mean_loss_us"] / summary["control"]["mean_loss_us"]
        for arm in arms:
            accepted = [r for r in measured if r["arm"] == arm and r["qualified"]]
            contract = frozen_contract(meta["binaries"][arm]["runner"])
            require(all(r["command_hash"] == contract for r in rows if r["arm"] == arm and r["qualified"]),
                    "Trial used a different checker, frozen inventory or image")
            if arm == "control":
                require(all(r["command_hash"] == agent["contract"]["digest"] for r in accepted),
                        "Control used a different contract")
            mem = [r["memory"]["qemu_peak_rss_kib"] for r in accepted]
            pss = [r["memory"]["controller_pss_peak_sample_kib"] for r in accepted]
            def spent(r, *ops):
                return sum(s["finish_us"] - s["start_us"] for s in r["spans"] if s["operation"] in ops)
            ops = ["setup", "isolation", "baseline", "model_decision", "seal", "candidate", "acceptance"]
            times = {op: [spent(r, op) for r in accepted] for op in ops}
            # The CLI spans form a strictly serial chain. Treat the remainder as
            # unassigned wall time. Never subtract the guest clock from the host.
            times["outside"] = [r["elapsed_us"]-spent(r, *ops) for r in accepted]
            require(all(t >= 0 for t in times["outside"]), "Overlapping operations in serial run")
            distribution = {k: dict(p50_us=percentile(v, .50), p95_us=percentile(v, .95)) for k, v in times.items()}
            summary[arm].update(operations=distribution,
                                eligible_p50_us=percentile([r["first_eligible_us"] for r in accepted], .5),
                                qemu_rss_p95_kib=percentile(mem, .95), controller_pss_p95_kib=percentile(pss, .95),
                                guest_share=(statistics.mean(spent(r, "baseline", "candidate") / r["elapsed_us"]
                                                             for r in accepted) if accepted else None))
    return result


def memory_trials(release_hash):
    from memory_lab import SIZE, PATTERNS, summarize as memory_summary
    path = EVIDENCE/"trials/memory.jsonl"
    records = [json.loads(line) for line in path.read_bytes().splitlines()]
    meta, rows, result = records[0], records[1:-1], records[-1]
    require(meta["schema"] == "bolt.memory/1" and meta["binary_sha256"] == release_hash, "Wrong memory trial binary")
    require(meta["rounds"] == 100 and meta["warmups"] == 1 and meta["bytes"] == SIZE
            and meta["patterns"] == PATTERNS and meta["match_limit"] == 1, "Unexpected memory workload")
    order = []
    rng = random.Random(meta["seed"])
    for pair in range(-1, meta["rounds"]):
        widths = [1, 10]
        rng.shuffle(widths)
        order.extend((pair, width) for width in widths)
    require([(r["round"], r["width"]) for r in rows] == order, "Memory sample sequence changed")
    for row in rows:
        require(0 < row["launch_window_us"] <= row["elapsed_us"] and row["simultaneous_samples"] >= 0,
                "Invalid batch timing")
        if row["simultaneous_samples"]:
            require(row["estimated_group_pss_kib"] >= row["largest_process_pss_kib"] > 0
                    and row["largest_process_hwm_kib"] > 0, "Invalid resident memory estimate")
    require(result["summary"] == memory_summary(rows), "Memory summary changed")
    return result["summary"]


def formal_evidence(release_hash):
    sys.path.insert(0, str(ROOT/"formal"))
    import check as specs
    from replay import project, matrix, recovery
    data = read_json(EVIDENCE/"formal/results.json")
    require(data["schema"] == "bolt.formal/1" and data["tools"] == {"tla-ts": "0.0.24", "tlc": "1.8.0"},
            "Missing model checkers")
    files = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT/"formal").iterdir()
             if p.suffix in (".tla", ".cfg", ".ts", ".py") or p.name in ("package.json", "package-lock.json")}
    require(files == data["files"] and data["tlc_sha256"] == specs.TLC_SHA256,
            "Formal sources or checker changed after checking")
    with tempfile.TemporaryDirectory(prefix="bolt-report-") as d:
        require(data["traces"] == project(ACCEPTANCE, Path(d)), "Trace projection changed")
        require(data["matrix"] == matrix(EVIDENCE/"trials/filter-matrix.jsonl", Path(d)), "Filter matrix changed")
        require(data["recovery"] == recovery(EVIDENCE/"platforms/linux-guard-tests.json", Path(d)),
                "Observed journal decisions changed")
    require(data["matrix"]["binary_sha256"] == data["traces"]["binary_sha256"] ==
            data["recovery"]["binary_sha256"] == release_hash,
            "Recorded evidence used another build")
    models = data["models"]
    expected = {**specs.COVERAGE, "BoltReplay": (115, 101, 9), "BoltRecovery": (96, 64, 2), "BoltMatrix": (96, 48, 1)}
    require(models.keys() == expected.keys() and len(models) == 7, "Incomplete model coverage")
    for name, counts in expected.items():
        require(tuple(models[name][k] for k in ("generated", "distinct", "depth")) == counts,
                f"State coverage changed for {name}")
    require(data["mutations"].keys() == specs.MUTATIONS.keys() and len(data["mutations"]) == 25
            and len(data["traces"]["cases"]) == 14, "Missing formal trials")
    for name, (model, _, _, invariant) in specs.MUTATIONS.items():
        result = data["mutations"][name]
        require(result["model"] == model and result["invariant"] == invariant and result["states"],
                f"Missing expected counterexample for {name}")
    for k, v in [*models.items(), *data["mutations"].items()]:
        ts = (v.get("model", k) == "filter.tla.ts")
        require(v["engines"] == (["tla-ts"] if ts else ["tla-ts", "tlc"]), "Incomplete engine comparison")
    selected = ("accept-prepared-on-restart", "accept-clear-all", "trust-saved-status", "skip-export-recheck",
                "succeed-without-output", "join-stalled-output", "detach-complete-output")
    require(all(len(data["mutations"][k]["states"]) >= 3 for k in selected), "Missing example trace")
    return dict(models=models, tools=data["tools"], controls=len(data["mutations"]),
                examples={k: data["mutations"][k] for k in selected}, cases=len(data["traces"]["cases"]),
                rows=data["matrix"]["rows"], recovery=data["recovery"]["cases"])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=EVIDENCE / "report.html")
    p.add_argument("--check", action="store_true", help="Fail if an existing report differs")
    args = p.parse_args()
    report = acceptance()
    report["formal"] = formal_evidence(report["sha256"])
    decisions = EVIDENCE / "formal/decisions.jsonl"
    if decisions.is_file():
        from model_decisions import explorer
        report["formal"]["decisions"] = explorer(decisions)
    report["memory"] = memory_trials(report["sha256"])
    names = ["ask", "doctor", "preview"]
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
