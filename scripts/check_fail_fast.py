#!/usr/bin/env python3
"""Paired isolated test groups and retained-candidate checks, or offline replay.

Uses fresh QEMU guests per observed file, a deterministic session client and
no paid provider. Run in the same offline guest setup as check_groups.py.
"""
import argparse
import difflib
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time

from check_regrade import invoke
from compare import environment, require, sha, tree
from search_fixtures import record


LANGUAGES = ("python", "javascript")
NAMES = ("stale", "preserve", "outgoing", "both")
EXAMPLES = (("AB", []), ("AC", ["AC"]), ("BA", []), ("BB", []))
ARMS = ("full", "fast")
CASES = ("repair", "guard", "again", "cross", "diff")
SCHEMA = "bolt.fail-fast/1"


def inputs(language):
    py = language == "python"
    entry = "lanes.py" if py else "lanes.mjs"
    prefix = "def drop(links):\n    return " if py else "export const drop = links => "
    bodies = (["[p for p in links if p[0] != 'B']", "list(links)", "[]",
               "[p for p in links if 'B' not in p]"] if py else
              ["links.filter(p => p[0] !== 'B')", "links.slice()", "[]",
               "links.filter(p => !p.includes('B'))"])
    versions = [prefix + body + ("\n" if py else ";\n") for body in bodies]
    tests = {}
    for name, (probe, expected) in zip(NAMES, EXAMPLES, strict=True):
        if py:
            tests[f"test_{name}.py"] = (
                "import unittest\nfrom lanes import drop\nclass Case(unittest.TestCase):\n"
                f"    def test_{name}(self):\n        self.assertEqual(drop(['{probe}']), {expected!r})\n")
        else:
            tests[f"{name}.test.mjs"] = (
                "import test from 'node:test';\nimport assert from 'node:assert/strict';\n"
                "import { drop } from './lanes.mjs';\n"
                f"test('{name}', () => assert.deepEqual(drop(['{probe}']), {json.dumps(expected)}));\n")
    actions = [dict(op="inspect", path=entry, start=1, end=len(versions[0].splitlines()))]
    for i, text in enumerate(versions[1:]):
        actions.append(dict(op="change", base=f"r{i}", edits=[dict(span=f"s{i+1}", replace=text)]))
    script = b"".join(json.dumps(a).encode() + b"\n" for a in actions)
    patch = "".join(difflib.unified_diff(versions[0].splitlines(True), versions[1].splitlines(True),
                                         "a/"+entry, "b/"+entry)).encode()
    return entry, {entry: versions[0], **tests}, list(tests), script, patch


def run_order(languages, cases):
    for i, language in enumerate(languages):
        # Counterbalance the two main repair arms between languages.
        for arm in (ARMS if i % 2 == 0 else ARMS[::-1]):
            for case in cases:
                yield language, arm, case


def recover(exe, work, case, task):
    events = []
    for page in range(6):
        result = invoke(exe, work, f"{case}-recover-{page}",
                        ["recover", task, "--after", str(len(events))])[-1]
        require(result["exit"] == 0, "Recovery failed")
        history = result["result"]
        events.extend(history["events"])
        require(history["task"] == task and history["through"] == len(events)
                and history["state"] == "complete" and history["pending"] is None
                and history["launcher"] is None and history["effects_replayed"] == 0
                and history["grants_restored"] == 0, "Unsafe recovery")
        if not history["more"]:
            require(history["watermark"] == len(events), "Missing journal events")
            return {**history, "events": events}
    raise RuntimeError("Missing journal tail")


def run(binary, root, work, language, arm, cases):
    entry, _, tests, script, patch = inputs(language)
    original = tree(root)
    work.mkdir(mode=0o700)
    (work / "wrong.patch").write_bytes(patch)
    task = None
    for case in cases:
        fast = (arm == "fast") != (case == "cross")
        args = ["--base", root, "--file", entry, "--test", tests[0], "--read", tests[3],
                "--regression", tests[1], "--regression", tests[2], "--timeout", "280"]
        if fast:
            args.append("--fail-fast")
        body = b""
        if case == "repair":
            argv = ["fix", "Remove all links touching B and preserve the others.",
                    "--provider", "session", "--task-launcher", "--max-edits", "3",
                    "--max-decisions", "4", *args]
            body = script
        elif case == "diff":
            argv = ["check", "--patch", work / "wrong.patch", *args]
        else:
            revision = parent_history[1 if case == "guard" else 0]["revision"]
            argv = ["check", "--candidate", task, "--expected-revision", revision, *args]
            if case == "guard":
                argv.extend(["--group-launcher", "--regression", tests[3]])
            else:
                argv.append("--task-launcher")
        start = time.perf_counter_ns()
        rows = invoke(binary, work, case, argv, body)
        wall = (time.perf_counter_ns() - start) // 1000
        terminal = rows[-1]
        if terminal["exit"] != (0 if case == "repair" else 1):
            raise RuntimeError((case, terminal["exit"], terminal.get("message"),
                                terminal.get("receipt", {}).get("reasons")))
        r = terminal["receipt"]
        print(language, arm, case, r["status"], r["usage"]["guest_attempts"], "starts",
              wall / 1e6, "seconds", flush=True)
        journal = work / "private" / (r["task"] + ".bolt")
        digest = sha(journal)
        trace = invoke(binary, work, case+"-trace", ["explain", r["task"]])
        replay = recover(binary, work, case, r["task"])
        history = invoke(binary, work, case+"-revisions", ["revisions", r["task"]])[-1]["result"]["revisions"]
        if case == "repair":
            task, parent_journal, parent_digest, parent_history = r["task"], journal, digest, history
        require(sha(parent_journal) == parent_digest and sha(journal) == digest
                and tree(root) == original, "Changed a prior journal or project file")
        yield dict(language=language, arm=arm, case=case, wall_us=wall, receipt=r, history=history,
                   unchanged=True, grades=[e["data"] for e in rows if e.get("operation") == "evidence"],
                   trace=trace, replay=replay)


def expected(case, arm):
    # The crossed replay deliberately requests the opposite flag. The earlier
    # full result must be repeated in full and the earlier short run expanded.
    short = arm == "fast" and case != "cross"
    n = 4 if case == "guard" else 3
    failing_files = [[1, 3], [2], []] if case == "repair" else [[2] if case == "guard" else [1, 3]]
    observed = [n] + [f[0] if f and short else n for f in failing_files]
    return n, observed, [[]] + failing_files


def validate(row):
    language, case, arm = row["language"], row["case"], row["arm"]
    r, replay, trace = row["receipt"], row["replay"], row["trace"]
    grades, history = row["grades"], row["history"]
    n, counts, failures = expected(case, arm)
    starts = sum(counts)
    tests = inputs(language)[2]
    labels = [f"[{i+1}] " + (f"test_{name}.Case.test_{name}" if language == "python" else name)
              for i, name in enumerate(NAMES[:n])]
    task = case in ("repair", "again", "cross")
    group = case == "guard"
    limits = r["limits"]
    require(limits.get("fail_fast", False) == ((arm == "fast") != (case == "cross"))
            and limits.get("task_launcher", False) == task and limits.get("group_launcher", False) == group,
            "Wrong mode")
    require((r["status"], r["exit"]) == (("verified", 0) if case == "repair" else ("failed", 1))
            and row["unchanged"] and not r["host_changes"] and not r["unresolved_effects"]
            and 0 < r["elapsed_us"] <= row["wall_us"]
            and (r["first_eligible_us"] is not None) == (case == "repair")
            and r["provider"] == ("session" if case == "repair" else "none"), "Invalid result")
    usage = r["usage"]
    require(usage["guest_attempts"] == starts and usage["checks"] == len(counts)
            and usage["decisions"] == (4 if case == "repair" else 0)
            and not any(usage.get(k) for k in ("api_key_calls", "chatgpt_requests", "local_requests",
                                              "codex_invocations", "bedrock_requests")),
            "Wrong dispatch count")
    require(trace[-1]["receipt"] == r and replay["recorded"] == r["status"] and replay["task"] == r["task"]
            and replay["state"] == "complete" and replay["launcher"] is replay["pending"] is None
            and not replay["more"] and replay["effects_replayed"] == replay["grants_restored"] == 0,
            "Replay changed the result")
    events = replay["events"]
    require([e["sequence"] for e in events] == list(range(1, replay["watermark"]+1))
            and events[-1]["kind"] == "delivery", "Incomplete record sequence")
    checks = [e for e in events if e["kind"] == "check"]
    checked = [r["base"]] + [a["revision"] for a in history]
    require(len(checked) == len(counts)
            and checked[-1] == r["candidate"] and len(set(checked)) == len(checked)
            and len(grades) == len(checks) == len(counts) and grades[0] == r["before"]
            and grades[-1] == r["after"], "Lost an attempt")
    for index, (revision, grade, count, bad, check) in enumerate(zip(checked, grades, counts, failures,
                                                                     checks, strict=True)):
        failure = [labels[i-1] for i in bad if i <= count]
        expected_stop = count if count < n else None
        require(grade["baseline"] == (index == 0) and grade["revision"] == revision == check["revision"]
                and grade["contract"] == r["contract"] and grade["total"] == n
                and grade["passed"] == count - len(failure) and grade["failures"] == failure
                and grade.get("not_run", []) == labels[count:] and grade["skips"] == 0
                and grade["example"]["inventory"] == grades[0]["example"]["inventory"]
                and grade["example"]["path"] == tests[(bad or [1])[0]-1]
                and grade["example"]["name"] == labels[(bad or [1])[0]-1]
                and grade["example"]["actual"] == ("assertion" if not index or bad else "pass")
                and check.get("stopped_after") == expected_stop, f"Wrong grade for attempt {index}")
        if index:
            h = history[index-1]
            require(h["check_digest"] == check["evidence_digest"] and h.get("stopped_after") == expected_stop,
                    "History lost an omission")
    obligations = [e["data"] for e in trace if e.get("operation") == "obligation"
                   and e["data"]["id"].startswith("candidate.")]
    require(len(obligations) == n, "Missing file obligation")
    for i, o in enumerate(obligations, 1):
        state = "unavailable" if i > counts[-1] else ("contradicted" if i in failures[-1] else "supported")
        require(o["criterion"] == tests[i-1] and o["state"] == state and
                o["evidence_refs"] == ([] if state == "unavailable" else [grades[-1]["observed_digest"]]),
                f"Wrong evidence state for member {i}")
    spans = [e["data"] for e in trace if e.get("operation") == "timing"
             and e["data"]["operation"] in ("baseline", "candidate")]
    intents = [e for e in events if e["kind"] == "intent"]
    members = [e for e in events if e["kind"] == "guest_member"]
    launches = members if group else intents
    ids = [e["effect"] for e in intents]
    require(len(ids) == len(set(ids)) == (len(counts) if group else starts)
            and ids == [e["effect"] for e in events if e["kind"] == "settled"]
            and [e["operation"] for e in intents] == ["guest_group" if group else "guest"] * len(ids)
            and len(spans) == len(launches) == starts
            and [e["kind"] for e in events if e["kind"] in ("launcher", "retired")]
            == (["launcher", "retired"] if task else []), "Lost a durable effect")
    if group:
        require([(e["effect"], e["index"]) for e in members] ==
                [(ids[i], j) for i, c in enumerate(counts) for j in range(c)], "Wrong group member order")
    else:
        require(not members, "Unexpected grouped intent")
    slot = 0
    for i, count in enumerate(counts):
        for j in range(count):
            launch, span = launches[slot], spans[slot]
            m = span["metrics"]
            require(span["revision"] == launch["revision"] == checked[i]
                    and span["operation"] == ("candidate" if i else "baseline")
                    and m["effect_id"] == launch["effect"] and span["outcome"] == "complete"
                    and m["command_exit"] == m["driver_exit"] == 0 and not m["truncated"]
                    and m["qemu_elapsed_us"] > 0
                    and m["guest"].get("restarted", False) == ((task and slot > 0) or (group and j > 0)),
                    "Unaccounted launch or incomplete guest")
            slot += 1


def fixture_digest(language):
    _, files, _, actions, patch = inputs(language)
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode() + actions + patch).hexdigest()


def capture(binary, path, languages, cases):
    exe = binary.resolve(strict=True)
    with path.open("x") as f, tempfile.TemporaryDirectory(prefix="bh-ff-") as tmp:
        identity = sha(exe)
        record(f, dict(schema=SCHEMA, languages=languages, cases=cases, binary=identity,
                       fixtures={lang: fixture_digest(lang) for lang in languages},
                       environment=environment(), wall_started_ns=time.time_ns()))
        for i, lang in enumerate(languages):
            root = Path(tmp) / lang
            root.mkdir(mode=0o700)
            for name, text in inputs(lang)[1].items():
                (root / name).write_bytes(text.encode())
            for arm in (ARMS if i % 2 == 0 else ARMS[::-1]):
                work = Path(tmp) / f"{lang}-{arm}"
                for row in run(exe, root, work, lang, arm, cases):
                    record(f, row)
                    os.fsync(f.fileno())
        require(sha(exe) == identity, "Executable changed")
        record(f, dict(finished_ns=time.time_ns(), environment=environment()))


def audit(path, progress=False):
    with path.open() as f:
        first = json.loads(next(f))
        rows = [json.loads(line) for line in f]
    languages, cases = first["languages"], first["cases"]
    require(first["schema"] == SCHEMA and languages in [list(LANGUAGES), *[[v] for v in LANGUAGES]]
            and cases in [list(CASES), ["repair"]]
            and first["fixtures"] == {lang: fixture_digest(lang) for lang in languages}, "Wrong fixture")
    order = list(run_order(languages, cases))
    complete = len(rows) == len(order)+1 and "finished_ns" in rows[-1]
    if complete:
        require(rows.pop()["finished_ns"] > first["wall_started_ns"], "Bad measurement interval")
    require((complete or progress) and len(rows) <= len(order), "Incomplete sample")
    seen = {}
    for row, key in zip(rows, order):
        require(key == (row["language"], row["arm"], row["case"]), "Wrong order")
        validate(row)
        lang, arm, case = key
        r = row["receipt"]
        if case in ("guard", "again", "cross"):
            parent = seen[(lang, arm, "repair")]
            p = r["parent"]
            slot = 1 if case == "guard" else 0
            selection = parent["history"][slot]
            original = p["regrade"]["original"]
            first_check = next(e for e in parent["replay"]["events"] if e["kind"] == "check")
            require(p["task"] == parent["receipt"]["task"] and p["branch"] == slot+1
                    and p["revision"] == selection["revision"] == r["candidate"]
                    and p["prior_check"] == selection["check_digest"]
                    and original["contract"] == parent["receipt"]["contract"]
                    and original["baseline"] == first_check["evidence_digest"]
                    and original["primary"] == 3 and original["counts"] == 0
                    and (r["contract"] != original["contract"]) == (case == "guard"),
                    "Regrade lost the original revision or evidence")
        elif case == "diff":
            parent = seen[(lang, arm, "repair")]
            require(r["parent"] is None and r["candidate"] == parent["history"][0]["revision"]
                    and r["after"] == parent["grades"][1], "External patch and session disagree")
        else:
            require(r["parent"] is None, "Repair imported a different result")
        seen[key] = row
    pairs = []
    for lang in languages:
        for case in cases:
            pair = [seen.get((lang, arm, case)) for arm in ARMS]
            if not all(pair):
                continue
            a, b = pair
            for key in ("base", "candidate", "checker", "contract", "provider", "runner", "guest_profile",
                        "patch_digest", "before", "status"):
                require(a["receipt"][key] == b["receipt"][key], f"Unequal {key}")
            for ga, gb in zip(a["grades"], b["grades"], strict=True):
                require(ga["revision"] == gb["revision"] and ga["example"] == gb["example"],
                        "Changed witness or candidate")
                if not gb.get("not_run"):
                    require(ga == gb, "Changed full grade")
            pairs.append(dict(language=lang, case=case, full_fast_starts=[r["receipt"]["usage"]["guest_attempts"]
                                                                        for r in pair],
                              full_fast_ms=[round(r["wall_us"]/1e3, 2) for r in pair]))
    return dict(complete=complete, attempts=len(rows), pairs=pairs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", type=Path)
    parser.add_argument("--language", choices=LANGUAGES)
    parser.add_argument("--repair-only", action="store_true")
    parser.add_argument("--progress", action="store_true")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--out", type=Path)
    target.add_argument("--audit", type=Path)
    args = parser.parse_args()
    if args.out:
        if not args.binary or args.progress:
            parser.error("Use BINARY --out FILE for a new offline run")
        capture(args.binary, args.out, (args.language,) if args.language else LANGUAGES,
                ("repair",) if args.repair_only else CASES)
    elif args.binary or args.language or args.repair_only:
        parser.error("Use --audit FILE [--progress] alone to read samples without executing Bolt")
    result = audit(args.out or args.audit, args.progress)
    print(json.dumps(result))
    return 0 if result["complete"] else 5


if __name__ == "__main__":
    raise SystemExit(main())
