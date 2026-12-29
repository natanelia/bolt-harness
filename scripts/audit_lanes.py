#!/usr/bin/env python3
"""Audit recorded stale-link checks, private edits and durations offline. Executes no guest or model."""
import argparse
import difflib
import json
from pathlib import Path
import re

import archived10
import check_release11
import check_release12
import audit_platforms as platforms
import audit_platforms8 as alpha8
import check_lanes as lanes
from check_evidence import digest, require
from check_examples import expected, json_digest
from compare import ROOT, sha, terminal
from package import check_binary_source, check_fingerprint, sha as binary_digest

LAB = ROOT / "evidence/alpha7/lanes"
CASES = ("clear", "mutate", "scripted", "correct", "stale")
CHECK = "function examples · offline guest · host comparison"
LIMITS = dict(seconds=180, max_changes=4, max_guest_runs=5, max_model_calls=12,
              memory_mib=1024, paid_api_limit_microusd=0)
INVENTORY = dict(directories=[], omitted=0, membership=json_digest("bolt.inventory/1", [{}, {}, 0]))


def same(left, right):
    # In a typed grade, zero is different from false even though 0 == False in Python.
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def matches(actual, **fields):
    return fields.keys() <= actual.keys() and same(fields, {k: actual[k] for k in fields})


def read(path):
    data = platforms.read(path, 128 * 1024)
    require(data.endswith(b"\n"), "Incomplete record")
    return data


def stream(root, name, task):
    raw = read(root / (name + ".jsonl"))
    rows = terminal(raw, task)
    # The collector preserves Bolt's exact compact JSON. Also reject duplicate
    # keys, torn records and extra control data hidden in a second encoding.
    require(all(json.dumps(row, separators=(",", ":"), ensure_ascii=False, sort_keys=True).encode() == line
                for row, line in zip(rows, raw.splitlines(), strict=True)), "Changed event encoding")
    return rows


def context(root, binary):
    raw = read(root / "report.json")
    report = json.loads(raw)
    require(raw == (json.dumps(report, indent=2, sort_keys=True) + "\n").encode(), "Changed collector report encoding")
    location = root.resolve()
    historical = location == LAB
    archived8 = location == alpha8.LAB / "lanes"
    archived9 = location == ROOT / "evidence/alpha9/lanes"
    newer = not (historical or archived8 or archived9)
    saved12 = (newer and report["binary"] == check_release12.EXECUTABLE
               and platforms.version_at(ROOT) != check_release12.VERSION)
    saved11 = (newer and report["binary"] == check_release11.EXECUTABLE
               and platforms.version_at(ROOT) != check_release11.VERSION)
    saved10 = newer and report["binary"] == archived10.LINUX
    if archived9 or saved10 or saved11 or saved12:
        if saved12:
            version, sources = 12, check_release12.input_files()
        elif saved11:
            version, sources = 11, check_release11.input_files()
        elif saved10:
            from check_release10 import receipt_inputs
            version, sources = 10, receipt_inputs(report["binary"])
        else:
            from check_alpha9 import receipt_inputs
            version, sources = 9, receipt_inputs(report["binary"])
        # The finite oracle below uses the shared public fixtures. Reject
        # drift even when replaying on a later controller.
        require(all(platforms.read(lanes.FIXTURE / name) == sources["tests/fixtures/lanes/" + name]
                    for name in ("acceptance.json", "graph.py", "clear.patch", "mutate.patch", "correct.patch")),
                f"Changed alpha.{version} lane fixture")
    elif archived8:
        sources = alpha8.receipt_inputs(report["binary"])
    else:
        sources = platforms.source_inputs() if historical else platforms.current_inputs(ROOT)
    image, = re.findall(rb'const CHECKPOINT_IMAGE: &str =\s*"(sha256:[a-f0-9]{64})";', sources["src/guest.rs"])
    identity, checker = check_fingerprint(sources, image.decode(), True)
    if binary is not None:
        data = platforms.read(binary, min(binary.lstat().st_size, 64 * 1024 * 1024))
        check_binary_source(data, identity)
        executable = binary_digest(data)
    else:
        records = read(root.parent / "platforms/builds.jsonl").splitlines()
        header, *builds = [json.loads(row, object_pairs_hook=platforms.unique) for row in records]
        host, = [b for b in builds if b.get("label") == "linux-x86_64"]
        require(matches(header, schema="bolt.build/1", checkpoint=True) and
                matches(host, target="x86_64-unknown-linux-musl", exit=0), "Wrong platform capture")
        executable = host["sha256"]
    if not (archived8 or archived9 or saved10 or saved11):  # Each archive already validated its own package and build.
        platforms.check_package(ROOT, executable, historical=historical, identity=identity, checker=checker)
    tasks = report["tasks"]
    require(set(tasks) == set(CASES) and len(set(tasks.values())) == len(CASES)
            and all(re.fullmatch("[0-9a-f]{32}", task) for task in tasks.values())
            and re.fullmatch("[0-9a-f]{64}", executable) and report == dict(
                schema="bolt.lanes/1", script=sha(Path(lanes.__file__)), tasks=tasks, binary=executable,
                source=sha(lanes.FIXTURE / "graph.py"), contract=sha(lanes.CONTRACT), checker=checker),
            "Changed verifier, fixture, collector, binary or task")
    return tasks, checker, image.decode()


def oracle(checker, mode):
    """Reconstruct every typed response, including the post-call arguments, without loading graph.py."""
    cases = lanes.expectations()
    contract, hashes, count = expected(lanes.CONTRACT, checker)
    source = (lanes.FIXTURE / "graph.py").read_text(encoding="utf-8")
    require(mode in ("0600", "0644", "0664"), "Unsupported fixture mode")
    prefix, last, end = source.rsplit("\n", 2)
    require(not end and last == "    return [edge for edge in links if edge[0] not in gone]", "Changed bug")
    bodies = dict(before=source, clear=prefix + "\n    return []\n",
                  mutate=prefix + "\n    links[:] = " + lanes.CORRECT.removeprefix("return ") + "\n    return links\n",
                  correct=prefix + "\n    " + lanes.CORRECT + "\n")
    proof = {}
    for label, body in bodies.items():
        patch = "".join(difflib.unified_diff(source.splitlines(True), body.splitlines(True),
                                            "a/graph.py", "b/graph.py"))
        baseline = label == "before"
        if not baseline:
            require(patch.encode() == (lanes.FIXTURE / (label + ".patch")).read_bytes(),
                    "Unexpected " + label + " diff")
        content = digest("bolt.file/1", body.encode())
        file_id = digest("bolt.working/1", b"graph.py", b"file", int(mode, 8).to_bytes(4, "big"), content.encode())
        manifest = dict(present=True, path="graph.py", bytes=len(body), mode=int(mode, 8),
                        content=content, revision=file_id)
        revision = json_digest("bolt.project/1", [[manifest, True]])
        observations, failures = [], []
        for i, case in enumerate(cases):
            answer = case["before" if baseline else "after"]
            value = [] if label == "clear" else answer
            args = case["args"]
            post = [value, args[1]] if label == "mutate" else args
            if post != args or value != answer:
                failures.append(case["name"])
            observations.append(dict(id=i, kind="return", value=value, after=post))
        observed = json_digest("bolt.observations/1", dict(error=None, line=None, rows=observations))
        first = cases[0]
        example = dict(name=first["name"], input=first["args"], before=first["before"], expected=first["after"],
                       actual=observations[0]["value"], arguments_unchanged=observations[0]["after"] == first["args"])
        grade = dict(baseline=baseline, check=CHECK, contract=contract, example=example, failures=failures,
                     observed_digest=observed, passed=count-len(failures), total=count, skips=0, revision=revision)
        proof[label] = dict(body=body, patch=patch, grade=grade, file_id=file_id,
                            file=dict(bytes=len(body), mode=mode, content=content))
    require(hashes == dict(before=proof["before"]["grade"]["observed_digest"],
                           after=proof["correct"]["grade"]["observed_digest"]), "Unexpected contract result")
    return cases, proof


def outcome(rows, label, checker, image, cases, proof):
    r = lanes.inspect_outcome(rows, label)
    plan = rows[0]
    scripted, stale = label == "scripted", label == "stale"
    intent = "fix" if scripted else "check"
    ends = [] if stale else ["clear", "correct"] if scripted else [label]
    baseline = proof["before"]["grade"]
    scope = dict(kind="function", function="remove_lanes", entry="graph.py", purpose="repair", structure=[],
                 cases=[c["name"] for c in cases], arguments_must_survive=True)
    selection = [dict(bytes=proof["before"]["file"]["bytes"], create=False, editable=True, path="graph.py")]
    shared = dict(base=baseline["revision"], checker=checker, intent=intent, inventory=INVENTORY,
                  guest_profile="linux-amd64/qemu-checkpoint/1", limits=LIMITS)
    account = "connected session · client controls its account" if scripted else "none"
    require(matches(plan, **shared, event="plan", account=account, host_apply=False, model=None, selection=selection,
                    contract=dict(id=baseline["contract"], scope=scope)) and
            matches(r, **shared, schema="bolt.receipt/1", task=plan["task"], policy="bolt.explicit-scope/1",
                    provider="session" if scripted else "none", runner=image, review="pending", history="journal",
                    scope=selection, host_changes=False, unresolved_effects=[]), "Changed plan, authority or receipt")
    attempts = 0 if stale else 1 + len(ends)
    require(matches(r["usage"], api_key_calls=0, chatgpt_requests=0, codex_invocations=0,
                    checks=attempts, guest_attempts=attempts, edits=len(ends), decisions=3 if scripted else 0,
                    invalid_actions=0, reported_turns=0,
                    billed_microusd=None if scripted else 0, input_tokens=None if scripted else 0,
                    output_tokens=None if scripted else 0)
            and all(same(r["usage"].get(k, 0), 0) for k in ("mcp_requests", "local_requests")),
            "Unrecorded provider activity or invented billing")
    path = r["critical_path"]
    post = r["elapsed_us"] - r["first_eligible_us"] if r["status"] == "verified" else None
    require(path["guest_host_intervals"] is None if stale else path["guest_host_intervals"]["samples"] == attempts,
            "Guest and check counts disagree")
    require(0 < r["elapsed_us"] <= LIMITS["seconds"] * 1_000_000
            and matches(path, elapsed_us=r["elapsed_us"], post_eligible_us=post, model_request_us=0,
                        failed_operations=int(label != "correct"))
            and path["dependent_work_us"] + path["outside_path_us"] == r["elapsed_us"]
            and path["guest_stages_us"] + path["client_wait_us"] + path["controller_us"] == path["dependent_work_us"]
            and path["outside_path_us"] >= path["decision_gaps_us"] >= 0
            and r["longest"]["task"] == r["task"] and 0 <= duration(r["longest"]) <= path["dependent_work_us"],
            "Inconsistent receipt timing")
    patch = proof[ends[-1]]["patch"] if ends else ""
    require(matches(r, patch_bytes=len(patch), patch_digest=json_digest("bolt.patch/1", patch)),
            "Receipt patch differs from the fixture")
    if stale:
        require(len(rows) == 2 and r["before"] is r["after"] is None and path["guest_stages_us"] == 0
                and r["reasons"] == [
                    dict(status="stale", reason="Supplied patch differs from the reviewed revision.")],
                "Stale review reached execution or failed for an unrelated reason")
        return r
    grades = [baseline] + [proof[k]["grade"] for k in ends]
    events = ["plan", "baseline", "evidence"]
    if scripted:
        events.extend(("decision_required", "observation", "decision_required"))
    for i in range(len(ends)):
        events.extend(("change", "candidate", "evidence"))
        if scripted and i == 0:
            events.extend(("observation", "decision_required"))
    require([e["operation"] if e["event"] == "progress" else e["event"] for e in rows] == events + ["terminal"]
            and rows[1]["data"] == dict(revision=r["base"])
            and same([e["data"] for e in rows if e.get("operation") == "evidence"], grades)
            and same([r["before"], r["after"]], [grades[0], grades[-1]])
            and [e["data"] for e in rows if e.get("operation") == "change"] == [
                dict(base=f"r{i}", patch_bytes=len(proof[name]["patch"]), revision=proof[name]["grade"]["revision"])
                for i, name in enumerate(ends, 1)]
            and [e["data"] for e in rows if e.get("operation") == "candidate"] == [
                dict(revision=g["revision"]) for g in grades[1:]], "Unexpected change, grade or revision")
    require(r["reasons"] == ([] if r["status"] == "verified" else [
                dict(status="failed", reason="The current candidate contradicts a required check.")]),
            "Unrelated rejection or unresolved verification")
    if scripted:
        inspect, edit = (e["result"] for e in rows if e["event"] == "observation")
        require(matches(inspect, text=proof["before"]["body"], path="graph.py", span="s1", base="r0")
                and matches(edit, check=grades[1], changed=["graph.py"], revision=grades[1]["revision"])
                and matches(edit["fresh"][0], text=proof["clear"]["body"], path="graph.py", span="s2", base="r1")
                and [(e["turn"], e["base"], e["revision"]) for e in rows if e["event"] == "decision_required"] == [
                    (1, "r0", r["base"]), (2, "r0", r["base"]), (3, "r1", grades[1]["revision"])],
                "Missing source or stale retry after the rejected edit")
    return r


def obligations(items, r, cases, proof):
    scripted = r["intent"] == "fix"
    intent, effects, *checks = items
    goal = lanes.GOAL if scripted else "Check a supplied patch independently"
    require(matches(intent, id="intent", scope=r["task"], state="open", criterion=r["intent"],
                    inputs=[digest("bolt.goal/1", goal.encode())], verifier="developer review")
            and matches(effects, id="effects", scope=r["task"], state="supported", inputs=[r["provider"]]),
            "Unconfirmed intent or effects")
    if scripted:
        source = proof["before"]
        lookup = json_digest("bolt.lookup/1", [source["file_id"], dict(kind="span", start=1, end=7)])
        require(matches(checks.pop(), id="lookup.1", observed_on=r["base"], scope="graph.py", state="stale",
                        inputs=[source["file_id"]], evidence_refs=[lookup]), "Stale source observation reused")
    wanted = []
    for label, grade in (("baseline", r["before"]), ("candidate", r["after"])):
        for i, case in enumerate(cases, 1):
            wanted.append(dict(id=f"{label}.{i}", criterion=case["name"], scope=grade["revision"], state="supported",
                               inputs=[r["contract"], r["checker"], r["base"]], evidence_refs=[grade["observed_digest"]],
                               preserve=case["before"] == case["after"], origin="operator contract",
                               verifier="host comparison of guest observations"))
    require(same(wanted, checks), "Missing or stale protected example")


def duration(span):
    return span["finish_us"] - span["start_us"]


def timings(spans, r, work, proof):
    # These two capture paths are serial. Reject concurrency instead of adding
    # overlapping spans or mixing guest counters with host time.
    scripted = r["intent"] == "fix"
    operations = "snapshot plan journal_open " + ("" if scripted else "import ")
    operations += "isolation baseline grade record_check "
    if scripted:
        operations += "session inspect session change seal candidate grade record_check session change "
    else:
        operations += "external_diff "
    operations += "seal candidate grade record_check"
    require([s["operation"] for s in spans] == operations.split(), "Missing or reordered span")
    if scripted:
        sizes = [s["metrics"]["bytes_in"] for s in spans if s["operation"] == "session"]
        require(sizes == list(map(len, lanes.client().splitlines(keepends=True))), "Changed scripted inputs")
    else:
        require(spans[3]["metrics"]["bytes_in"] == r["patch_bytes"], "Different external diff")
    path = r["critical_path"]
    marks = iter(["clear", "correct"] if scripted else ["correct"])
    revision = r["base"]
    checks, guests = [], []
    for i, s in enumerate(spans):
        op, m = s["operation"], s["metrics"]
        if op == "candidate":
            revision = proof[next(marks)]["grade"]["revision"]
        failed = op == "grade" and revision == proof["clear"]["grade"]["revision"]
        queue = spans[i-1]["finish_us"] if i else 0
        require(matches(s, seq=i+1, task=r["task"], parents=[i] if i else [], queue_us=queue,
                        decision_gap_us=s["start_us"] - queue, revision=revision if i else "working",
                        charge_microusd=None if op == "session" else 0,
                        outcome="Required assertion failed" if failed else "complete")
                and queue <= s["start_us"] <= s["finish_us"] <= r["first_eligible_us"]
                and m["truncated"] is False, "Invalid span, revision, outcome or clock")
        if op not in ("baseline", "candidate"):
            continue
        intervals = m["guest"]
        require(m["command_exit"] == m["driver_exit"] == 0 and m["response_clock"] == "guest_stdout"
                and re.fullmatch("[0-9a-f]{32}", m["effect_id"])
                and 0 <= m["first_byte_us"] <= duration(s) and 0 < m["qemu_elapsed_us"] <= duration(s)
                and all(type(n) is int and n >= 0 for n in intervals.values())
                and sum(intervals.values()) <= duration(s), "Incomplete guest or invalid timing")
        guests.append(m)
        checks.append(dict(baseline=op == "baseline", revision=revision, recorded=True,
                           grade="matched" if revision in (r["base"], r["candidate"]) else "mismatch",
                           span_ids=[i+1, i+2, i+3], dependent_us=sum(map(duration, spans[i:i+3]))))
    rejected = sum(c["dependent_us"] for c in checks if c["grade"] == "mismatch")
    require(matches(work, attempts=checks, dependent_us=sum(c["dependent_us"] for c in checks),
                    rejected_us=rejected), "Lost or misattributed check time")
    host = {k: sum(m["guest"][k] for m in guests)
            for k in ("engine_check_us", "pack_us", "create_us", "attach_us", "cleanup_us")}
    host.update(samples=len(guests), restarts=0, restart_check_us=0)
    memory = r["memory"]
    require(len({m["effect_id"] for m in guests}) == len(guests)
            and 0 < memory["qemu_peak_rss_kib"] == max(m["qemu_rss_kib"] for m in guests)
            and 0 < memory["guest_worker_peak_rss_kib"] == max(m["worker_rss_kib"] for m in guests)
            and 0 < memory["controller_pss_peak_sample_kib"] and memory["aggregate_enforced"] is False,
            "Guest identity or separate memory peaks disagree")
    longest = max(reversed(spans), key=duration)
    require(same(r["longest"], longest) and matches(path, span_ids=list(range(1, len(spans)+1)),
            dependent_work_us=sum(map(duration, spans)), decision_gaps_us=sum(s["decision_gap_us"] for s in spans),
            client_wait_us=sum(duration(s) for s in spans if s["operation"] == "session"),
            guest_stages_us=sum(duration(s) for s in spans if s["operation"] in ("isolation","baseline","candidate")),
            guest_host_intervals=host, included_in_guest=dict(qemu_us=sum(m["qemu_elapsed_us"] for m in guests),
                                                            driver_us=sum(m["guest_driver_us"] for m in guests))),
            "Trace and critical path disagree")
    return dict(elapsed_us=r["elapsed_us"], first_eligible_us=r["first_eligible_us"], rejected_check_us=rejected,
                guest_stages_us=path["guest_stages_us"], guest_attach_us=host["attach_us"],
                longest=longest["operation"], longest_us=duration(longest))


def trace(rows, r, cases, proof):
    behavior, patch, impact, *rest, last = rows
    require(all(e["event"] == "progress" for e in (behavior, impact, *rest)) and
            matches(last, receipt=r, status="verified", exit=0) and
            matches(behavior, operation="behavior", data=r["after"]) and
            matches(patch, event="patch", more=False, offset=0, part=proof["correct"]["patch"]),
            "Stored delivery differs from run")
    change = dict(path="graph.py", action="edit", before=proof["before"]["file"], after=proof["correct"]["file"])
    require(impact["operation"] == "impact" and matches(impact["data"], schema="bolt.impact/1",
            base=r["base"], candidate=r["candidate"], contract=r["contract"], patch_digest=r["patch_digest"],
            changed=[change], created=0, deleted=0, host_changes=False, protected=[], selection_omissions=0,
            mode_changes=0, unchanged=0), "Changed base, candidate, file or permission")
    n = 2 + len(cases)*2 + (r["intent"] == "fix")
    obligations([e["data"] for e in rest[:n]], r, cases, proof)
    summary, work, guest, *spans = rest[n:]
    require([e["operation"] for e in rest] == ["obligation"]*n + ["critical_path", "check_work", "guest_timing"]
            + ["timing"]*len(spans) and summary["data"] == r["critical_path"]
            and guest["data"] == summary["data"]["guest_host_intervals"], "Missing or conflicting timing records")
    return timings([e["data"] for e in spans], r, work["data"], proof)


def audit(root=LAB, binary=None):
    tasks, checker, image = context(root, binary)
    traces = {name: stream(root, name + ".trace", tasks[name]) for name in ("scripted", "correct")}
    mode = traces["correct"][2]["data"]["changed"][0]["before"]["mode"]
    cases, proof = oracle(checker, mode)
    receipts = {name: outcome(stream(root, name, tasks[name]), name, checker, image, cases, proof) for name in CASES}
    require(all(receipts["scripted"][k] == receipts["correct"][k] for k in
                ("base", "candidate", "patch_digest", "before", "after")), "Different delivered candidate")
    return {name: trace(rows, receipts[name], cases, proof) for name, rows in traces.items()}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path, nargs="?", default=LAB)
    cli.add_argument("--binary", type=Path, help="Check this file's SHA-256 instead of the sibling platform manifest")
    args = cli.parse_args()
    try:
        audited = audit(args.folder, args.binary)
    except (ValueError, OSError, KeyError, IndexError, TypeError, AttributeError, RecursionError) as err:
        cli.exit(1, f"Lane evidence rejected. {err}\n")
    print("Both wrong edits failed 4 of 6. Stale review stopped before launch.")
    print("Identical private delivery passed 6 of 6. Human review pending.")
    for label, timing in audited.items():
        print(label, json.dumps(timing, sort_keys=True))
