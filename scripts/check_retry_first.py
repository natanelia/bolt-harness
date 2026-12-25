#!/usr/bin/env python3
"""Validate previous-regression-first ordering on two frozen offline workflows.

Capture is explicit. Each checked file starts a new guest. The default replay
performs no execution and recomputes every expected order and grade.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

from check_fail_fast import inputs, recover
from check_regrade import invoke
from compare import environment, require, sha, tree
from search_fixtures import record

SCHEMA = "bolt.retry-first/2"
# The first trial predates tested_files in the revisions response.
EARLIER = "e31d6e28f99217b665bb1de04ebe6eb133e1d138d0bf7007705441cc9b7e1009"
LANGUAGES = ("python", "javascript")
CASES = ("repeat", "change")
ARMS = ("fast", "retry")
LABELS = ("stale", "outgoing", "preserve")


def fixture(language, case):
    """The second edit either breaks preservation again or breaks the primary test."""
    entry, files, tests, script, _ = inputs(language)
    actions = list(map(json.loads, script.splitlines()))
    wrong, empty, correct = [a["edits"][0]["replace"] for a in actions[1:]]
    if case == "repeat":
        wrong = (correct.replace("'B' not in p", "'B' not in p and 'A' not in p")
                 if language == "python" else
                 correct.replace("!p.includes('B')", "!p.includes('B') && !p.includes('A')"))
    require(len({files[entry], wrong, empty, correct}) == 4, "Indistinct attempts")
    for a, text in zip(actions[1:], [empty, wrong, correct], strict=True):
        a["edits"][0]["replace"] = text
    body = b"".join(json.dumps(a).encode()+b"\n" for a in actions)
    selected = [tests[0], tests[2], tests[1]]
    files = {name: files[name] for name in [entry, *selected]}
    return entry, files, selected, body


def signature(language, case):
    entry, files, selected, body = fixture(language, case)
    return hashlib.sha256(json.dumps([entry, files, selected], sort_keys=True).encode()+body).hexdigest()


def order(case, arm):
    first = [1, 2, 3]
    promoted = [3, 1, 2]
    if case == "repeat":
        return [first, first, [3], promoted] if arm == "retry" else [first]*4
    return [first, first, [3, 1] if arm == "retry" else [1], first]


def capture_turn(exe, work, root, lang, case, arm, launcher, regrade=None, *, edits=3, stream):
    entry, _, tests, script = fixture(lang, case)
    args = ["--base", root, "--file", entry, "--test", tests[0], "--regression", tests[1],
            "--regression", tests[2], "--timeout", "280"]
    if launcher != "file":
        args.append("--"+launcher+"-launcher")
    if regrade:
        parent, revision = regrade
        args = ["check", "--candidate", parent, "--expected-revision", revision, *args]
        script = b""
    else:
        script = b"".join(script.splitlines(keepends=True)[:1+edits])
        args = ["fix", "Remove all links touching B and preserve every other link.",
                "--provider", "session", "--max-edits", str(edits), "--max-decisions", str(1+edits),
                "--retry-first" if arm == "retry" else "--fail-fast", *args]
    checkpoint = tree(root)
    label = "recheck" if regrade else ("repair" if edits == 3 else "rejected")
    start = time.perf_counter_ns()
    events = invoke(exe, work, label, args, script)
    wall_us = (time.perf_counter_ns()-start) // 1000
    terminal = events[-1]
    r = terminal.get("receipt", {})
    if terminal["exit"] != (0 if label == "repair" else 1):
        # Preserve the failure even when the work directory is reclaimed.
        # There is no completion footer, so audit can never accept the sample.
        record(stream, dict(interrupted=True, arm=arm, label=label, terminal=terminal,
                            wall_us=wall_us, unchanged=tree(root) == checkpoint))
        os.fsync(stream.fileno())
        raise RuntimeError(f"{label} ended with exit {terminal['exit']}. See the incomplete capture.")
    task = r["task"]
    print(lang, case, launcher, arm, label, r["status"], r["usage"]["guest_attempts"], "starts",
          f"{wall_us/1e6:.3f} s", flush=True)
    journal = work/"private"/(task+".bolt")
    digest = sha(journal)
    trace = invoke(exe, work, label+"-explain", ["explain", task])
    history = invoke(exe, work, label+"-revisions", ["revisions", task])[-1]["result"]["revisions"]
    natural = subprocess.run([exe, "--state", work/"private", "revisions", task], cwd=work,
                             env=dict(PATH=os.defpath, HOME=str(work), NO_COLOR="1"),
                             stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
    require(natural.returncode == 0 and not natural.stderr, "Revision rendering failed")
    replay = recover(exe, work, label, task)
    require(digest == sha(journal) and tree(root) == checkpoint, "Source or journal changed")
    return dict(language=lang, case=case, arm=arm, launcher=launcher, label=label,
                fixture=signature(lang, case), wall_us=wall_us, receipt=r, history=history,
                grades=[e["data"] for e in events if e.get("operation") == "evidence"],
                required=[e["data"] for e in events if e.get("operation") == "required"],
                replay=replay, trace=trace, terminal_history=natural.stdout.decode(), unchanged=True)


def costs(row):
    """Independent sum of the host check intervals on the dependency path."""
    path = row["receipt"]["critical_path"]
    spans = [e["data"] for e in row["trace"] if e.get("operation") == "timing"]
    require([s["seq"] for s in spans] == path["span_ids"] == list(range(1, len(spans)+1)),
            "Unexpected fork or missing interval on this serial fixture")
    stages = {"baseline", "candidate", "grade", "record_check", "structure"}
    groups = []
    for grade in row["grades"]:
        rev = grade["revision"]
        selected = [s for s in spans if s["revision"] == rev and s["operation"] in stages]
        require([s["operation"] for s in selected[-2:]] == ["grade", "record_check"]
                and selected[-1]["outcome"] == "complete"
                and selected[-2]["outcome"] == ("Required assertion failed" if grade["failures"] else "complete"),
                "Missing or contradictory recorded grade")
        groups.append(dict(revision=rev, baseline=grade["baseline"], recorded=True,
                           grade="mismatch" if grade["failures"] else "matched",
                           dependent_us=sum(s["finish_us"] - s["start_us"] for s in selected),
                           span_ids=[s["seq"] for s in selected]))
    total = sum(g["dependent_us"] for g in groups)
    lost = sum(g["dependent_us"] for g in groups[1:] if g["grade"] == "mismatch")
    require(0 < lost <= total <= path["dependent_work_us"] <= row["wall_us"], "Invalid check time")
    return dict(dependent_us=total, rejected_us=lost, attempts=groups)


def validate(row, *, earlier=False):
    lang, case, arm, launcher = [row[k] for k in ("language", "case", "arm", "launcher")]
    require(lang in LANGUAGES and case in CASES and arm in ARMS and launcher in ("file", "group", "task")
            and signature(lang, case) == row["fixture"], "Wrong scenario")
    r, replay, trace, history, grades = [row[k] for k in ("receipt", "replay", "trace", "history", "grades")]
    regrade = row["label"] == "recheck"
    rejected = row["label"] == "rejected"
    require(regrade or rejected or row["label"] == "repair", "Wrong action")
    edits = 2 if rejected else 3
    failed = regrade or rejected
    retry = arm == "retry" and not regrade
    tests = fixture(lang, case)[2]
    labels = [f"[{i+1}] " + (f"test_{name}.Case.test_{name}" if lang == "python" else name)
              for i, name in enumerate(LABELS)]
    # On a complete recheck of the second wrong edit both AB and BA survive in the change case.
    groups = [[1, 2, 3], [1, 2, 3]] if regrade else order(case, arm)
    failures = ([[], [3] if case == "repeat" else [1, 2]] if regrade else
                [[], [3], [3] if case == "repeat" else [1], []])
    if rejected:
        groups, failures = groups[:-1], failures[:-1]
    starts = sum(map(len, groups))
    revisions = [r["base"]] + [i["revision"] for i in history]
    require(len(revisions) == len(groups) == len(set(revisions)) == len(grades)
            and revisions[-1] == r["candidate"] and r["before"] == grades[0] and r["after"] == grades[-1],
            "Attempt identity changed")
    expected_first = {rev:g[0] for rev, g in zip(revisions, groups, strict=True) if g[0] != 1}
    require(r.get("first_tests", {}) == expected_first and
            (r["status"], r["exit"]) == (("failed", 1) if failed else ("verified", 0))
            and row["unchanged"] and 0 < r["elapsed_us"] <= row["wall_us"] and not r["host_changes"]
            and not r["unresolved_effects"] and (r["first_eligible_us"] is None) == failed
            and (failed or 0 < r["first_eligible_us"] <= r["elapsed_us"])
            and r["provider"] == ("none" if regrade else "session"), "Wrong verdict or schedule")
    limits, usage = r["limits"], r["usage"]
    require(limits.get("fail_fast", False) == (not regrade) and limits.get("retry_first", False) == retry
            and limits.get("group_launcher", False) == (launcher == "group")
            and limits.get("task_launcher", False) == (launcher == "task")
            and usage["decisions"] == (0 if regrade else 1+edits) and usage["checks"] == len(groups)
            and (regrade or (limits["max_changes"] == usage["edits"] == edits
                             and limits["max_model_calls"] == 1+edits))
            and usage["guest_attempts"] == starts
            and not any(usage.get(k) for k in ("api_key_calls", "chatgpt_requests", "local_requests",
                                               "codex_invocations", "bedrock_requests")), "Unexpected usage")
    require(trace[-1]["receipt"] == r and replay["recorded"] == r["status"] and replay["task"] == r["task"]
            and replay["state"] == "complete" and replay["pending"] is replay["launcher"] is None
            and replay["grants_restored"] == replay["effects_replayed"] == 0 and not replay["more"],
            "Replay changed or granted authority")
    events = replay["events"]
    require([e["sequence"] for e in events] == list(range(1, replay["watermark"]+1))
            and events[-1]["kind"] == "delivery", "Incomplete journal")
    checks = [e for e in events if e["kind"] == "check"]
    required = []
    if not earlier:
        rendered = [line for line in row["terminal_history"].splitlines() if " · test order " in line]
        require(len(rendered) == len(history), "Missing human order")
    for i, (rev, group, bad, grade, check) in enumerate(zip(revisions, groups, failures, grades, checks, strict=True)):
        stopped = len(group) if len(group) < 3 else None
        hint = bad[0] if retry and bad and bad[0] > 1 else None
        example = bad[0] if bad else 1
        missing = [labels[j] for j in range(3) if j+1 not in group]
        require(grade["baseline"] == (i == 0) and grade["revision"] == rev == check["revision"]
                and grade["contract"] == r["contract"] and grade["skips"] == 0
                and grade["passed"] == len(group)-len(bad) and grade["total"] == 3
                and grade["failures"] == [labels[j-1] for j in bad] and grade.get("not_run", []) == missing
                and grade["example"]["inventory"] == grades[0]["example"]["inventory"]
                and grade["example"]["path"] == tests[example-1] and grade["example"]["name"] == labels[example-1]
                and grade["example"]["actual"] == ("assertion" if not i or bad else "pass")
                and check.get("stopped_after") == stopped and check.get("retry_test") == hint,
                f"Invalid attempt {i}")
        if i:
            require(history[i-1]["check_digest"] == check["evidence_digest"]
                    and history[i-1].get("stopped_after") == stopped, "History changed")
            if not earlier:
                text = rendered[i-1]
                prefix = " · test order " + " → ".join(map(str, group))
                suffix = f" · assertion failed in file {group[-1]} · remaining files not run" if stopped else ""
                require(history[i-1]["tested_files"] == group and text.endswith(prefix+suffix)
                        and rev in text, f"Incorrect file labels in revision {i}")
        for slot, member in enumerate(group):
            if slot or group[0] != 1:
                notice = dict(member=member, path=tests[member-1], revision=rev)
                if group[0] != 1:
                    notice["position"] = slot+1
                    if not slot:
                        notice["retry"] = True
                required.append(notice)
    require(row["required"] == required, "Wrong file dispatch order")
    obligations = [e["data"] for e in trace if e.get("operation") == "obligation"
                   and e["data"]["id"].startswith("candidate.")]
    require(len(obligations) == len(tests), "Missing obligation")
    for number, (o, file) in enumerate(zip(obligations, tests, strict=True), 1):
        state = "contradicted" if number in failures[-1] else "supported"
        if number not in groups[-1]:
            state = "unavailable"
        refs = [] if state == "unavailable" else [grades[-1]["observed_digest"]]
        require(o["id"] == f"candidate.{number}" and o["criterion"] == file and o["state"] == state
                and o["evidence_refs"] == refs, "Incorrect file obligation")
    spans = [e["data"] for e in trace if e.get("operation") == "timing"
             and e["data"]["operation"] in ("baseline", "candidate")]
    intents = [e for e in events if e["kind"] == "intent"]
    members = [e for e in events if e["kind"] == "guest_member"]
    ids = [e["effect"] for e in intents]
    grouped = launcher == "group"
    launches = members if grouped else intents
    require(len(ids) == len(set(ids)) == (len(groups) if grouped else starts)
            and ids == [e["effect"] for e in events if e["kind"] == "settled"]
            and [e["operation"] for e in intents] == ["guest_group" if grouped else "guest"]*len(ids)
            and len(spans) == len(launches) == starts
            and [e["kind"] for e in events if e["kind"] in ("launcher", "retired")]
                == (["launcher", "retired"] if launcher == "task" else []), "Missing settlement")
    if grouped:
        require([(e["effect"], e["index"]) for e in members] ==
                [(ids[i], j-1) for i, g in enumerate(groups) for j in g], "Mismatched grouped launcher")
    else:
        require(not members, "Unexpected group")
    slot = 0
    for i, group in enumerate(groups):
        for j, _ in enumerate(group):
            launch, span = launches[slot], spans[slot]
            m = span["metrics"]
            require(span["revision"] == launch["revision"] == revisions[i] and
                    span["operation"] == ("candidate" if i else "baseline") and span["outcome"] == "complete"
                    and m["effect_id"] == launch["effect"] and m["command_exit"] == m["driver_exit"] == 0
                    and m["qemu_elapsed_us"] > 0 and not m["truncated"]
                    and m["guest"].get("restarted", False) == ((launcher == "task" and slot > 0) or (grouped and j > 0)),
                    "Incomplete or misattributed execution")
            slot += 1
    expected = costs(row)
    if not earlier:
        require([e["data"] for e in trace if e.get("operation") == "check_work"] == [expected],
                "Misattributed check time")
    return starts


def capture(binary, path, lang, case, launcher, first, edits):
    exe = binary.resolve(strict=True)
    ident = sha(exe)
    arms = ARMS if first == "fast" else ARMS[::-1]
    with path.open("x") as f, tempfile.TemporaryDirectory(prefix="bh-prio-") as tmp:
        record(f, dict(schema=SCHEMA, edits=edits, language=lang, case=case, launcher=launcher, arms=arms, binary=ident,
                       fixture=signature(lang, case), environment=environment(), wall_started_ns=time.time_ns()))
        root = Path(tmp) / lang
        root.mkdir(mode=0o700)
        for name, text in fixture(lang, case)[1].items():
            (root / name).write_bytes(text.encode())
        initial = tree(root)
        for arm in arms:
            work = Path(tmp) / arm
            work.mkdir(mode=0o700)
            repair = capture_turn(exe, work, root, lang, case, arm, launcher, edits=edits, stream=f)
            record(f, repair)
            os.fsync(f.fileno())
            if arm == "retry":
                parent = repair["receipt"]["task"]
                revision = repair["history"][1]["revision"]
                journal = work/"private"/(parent+".bolt")
                before = sha(journal)
                recheck = capture_turn(exe, work, root, lang, case, arm, launcher, (parent, revision), stream=f)
                require(sha(journal) == before, "Regrade changed parent")
                record(f, recheck)
                os.fsync(f.fileno())
            require(tree(root) == initial and sha(exe) == ident, "Executable or input changed")
        record(f, dict(finished_ns=time.time_ns(), environment=environment()))
        os.fsync(f.fileno())


def audit(path):
    with path.open() as f:
        header, *rows, footer = map(json.loads, f)
    lang, case, launcher, arms = [header[k] for k in ("language", "case", "launcher", "arms")]
    earlier = header["schema"] == "bolt.retry-first/1" and header["binary"] == EARLIER
    edits = header.get("edits", 3 if earlier else None)
    require(edits in (2, 3) and (not earlier or edits == 3), "Changed edit allowance")
    label = "repair" if edits == 3 else "rejected"
    require((earlier or header["schema"] == SCHEMA) and re.fullmatch(r"[0-9a-f]{64}", header["binary"])
            and lang in LANGUAGES and case in CASES and tuple(arms) in (ARMS, ARMS[::-1])
            and header["fixture"] == signature(lang, case) and header["environment"] and footer.get("environment")
            and 0 < header["wall_started_ns"] < footer["finished_ns"], "Invalid capture")
    sequence = [(a, action) for a in arms
                for action in ([label, "recheck"] if a == "retry" else [label])]
    require([(row["arm"], row["label"]) for row in rows] == sequence and
            len({row["receipt"]["task"] for row in rows}) == len(rows), "Missing, duplicated or reordered run")
    results, counts = {}, {}
    for row in rows:
        require((row["language"], row["case"], row["launcher"]) == (lang, case, launcher), "Swapped case")
        key = row["arm"] if row["label"] == label else "recheck"
        counts[key] = validate(row, earlier=earlier)
        results[key] = row
    fast, retry, child = [results[k] for k in ("fast", "retry", "recheck")]
    base, parent, r = [row["receipt"] for row in (fast, retry, child)]
    require(all(base[k] == parent[k] == r[k] for k in ("base", "contract", "before"))
            and base["candidate"] == parent["candidate"]
            and (edits == 2 or base["after"] == parent["after"])
            and all(base["after"][k] == parent["after"][k] for k in ("example", "failures"))
            and [i["revision"] for i in fast["history"]] == [i["revision"] for i in retry["history"]],
            "Unequal repair inputs, edits or accepted evidence")
    prior = retry["history"][1]
    link = r["parent"]
    original = link["regrade"]["original"]
    baseline = next(e for e in retry["replay"]["events"] if e["kind"] == "check")
    require(link["task"] == parent["task"] and link["branch"] == prior["index"] == 2
            and r["candidate"] == link["revision"] == prior["revision"]
            and prior["check_digest"] == link["prior_check"]
            and original["contract"] == parent["contract"] and original["baseline"] == baseline["evidence_digest"]
            and original["primary"] == 3 and original["counts"] == 0,
            "Full check did not cover the rejected edit")
    print(lang, case, launcher, "starts", counts["fast"], "->", counts["retry"],
          "seconds", f"{fast['wall_us']/1e6:.3f} -> {retry['wall_us']/1e6:.3f}",
          "recheck", counts["recheck"], "starts", f"{child['wall_us']/1e6:.3f} s")
    return results


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--binary", type=Path)
    mode.add_argument("--audit", type=Path, nargs="+")
    cli.add_argument("--out", type=Path)
    cli.add_argument("--language", choices=LANGUAGES)
    cli.add_argument("--case", choices=CASES)
    cli.add_argument("--launcher", choices=("file", "group", "task"))
    cli.add_argument("--first", choices=ARMS)
    cli.add_argument("--edits", type=int, choices=(2, 3), help="Allow two edits for rejection, three for repair")
    args = cli.parse_args()
    inputs = [args.out, args.language, args.case, args.launcher, args.first]
    if args.binary:
        if not all(inputs):
            cli.error("Capture needs --out, --language, --case, --launcher and --first")
        capture(args.binary, *inputs, args.edits or 3)
        audit(args.out)
    else:
        if any(inputs) or args.edits:
            cli.error("Offline replay only takes --audit files")
        for path in args.audit:
            audit(path)


if __name__ == "__main__":
    main()
