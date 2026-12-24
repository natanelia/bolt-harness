#!/usr/bin/env python3
"""Replay a public CPython defect through bh fix and independent bh check.

The host verifies frozen inputs and evaluates receipts. Only Bolt's selected
offline guest may import or execute the module. No inference or API traffic.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import time

from compare import ROOT, require, sha, terminal, tree
from measure_cli import change

FIXTURE = ROOT / "tests/fixtures/cpython"
ENTRY = "Lib/textwrap.py"
GOAL = ("Normalize whitespace-only lines in dedent. Keep each LF, keep CR on nonblank lines, "
        "and preserve space and tab indentation rules. Explain the repair.")
OLD = r"_whitespace_only_re = re.compile('^[ \t]+$', re.MULTILINE)"
WRONG = r"_whitespace_only_re = re.compile(r'^\s+$', re.MULTILINE)"
FIX = r"_whitespace_only_re = re.compile(r'^[^\S\n]+$', re.MULTILINE)"
ANSWER = ("The updated blank-line matcher accepts whitespace except LF. Keeping LF outside "
          "the match preserves consecutive blank lines. Nonblank lines retain their final CR.")
PINNED = {
    ENTRY: "c5593eb24995fb47d3593aea5bcbab34b9c137102847e2cd620424bf07a303b3",
    "LICENSE": "b0e25a78cffb43f4d92de8b61ccfa1f1f98ecbc22330b54b5251e7b6ba010231",
    "acceptance.json": "ee433505b1d9eff8a15bf39310bd7fef189c58cf11cbc3a16152029f603f8844",
    "codex.patch": "ae894e1e4d70d86d40adb9bc3a81eaa419ca7089c5f81904d352f0169e3015ab",
    "collapse.patch": "9f43e4d9bef8546a36b629aaa9ba57ad122f59e89f3fad3aa774257cccbdedb1",
    "upstream.patch": "670bfb08c56f09efa1015e39fe2fcc25a889fd5ba1709525f6ec8d45dce028f2",
}
WRONG_FAILURES = [
    "blank CRLF after content", "five blank Windows lines", "blank ASCII separators",
    "one newline", "do not merge blank lines", "LF with empty neighbors",
]


def inputs():
    for name, expected in PINNED.items():
        require(sha(FIXTURE/name) == expected, f"Changed public fixture {name}")
    source = (FIXTURE/ENTRY).read_text(encoding="utf-8")
    require(source.count(OLD) == 1 and source.splitlines()[415] == OLD, "Changed source interval")
    contract = json.loads((FIXTURE/"acceptance.json").read_bytes())
    cases = contract["cases"]
    require(contract["kind"] == "function" and contract["entry"] == ENTRY
            and contract["function"] == "dedent" and len(cases) == 16
            and len({case["args"][0] for case in cases}) == 16
            and sum(c["before"] != c["after"] for c in cases) == 6, "Wrong witness set")
    # Preserve line count across all examples, even entirely blank inputs.
    require(all(c["args"][0].count("\n") == c["after"].count("\n") for c in cases),
            "A line boundary was lost")
    return cases


def actions():
    # Deliberately exercise recovery from a plausible bad edit. These are
    # recorded decisions, with no use of a provider or automatic retry.
    return [
        dict(op="inspect", path=ENTRY, start=416, end=417),
        change("r0", "s1", OLD, WRONG),
        change("r1", "s2", WRONG, FIX),
        dict(op="finish", refs=["s3"], answer=ANSWER),
    ]


def inspect(rows, case):
    r = rows[-1]["receipt"]
    status, code = {"collapse": ("failed", 1), "stale": ("stale", 5)}.get(case, ("verified", 0))
    scripted = case == "repair"
    count = 3 if scripted else 0 if case == "stale" else 2
    usage = r["usage"]
    require(rows[-1]["status"] == r["status"] == status and rows[-1]["exit"] == r["exit"] == code
            and rows[0]["checker"] == r["checker"] and rows[0]["contract"]["id"] == r["contract"]
            and r["intent"] == ("fix" if scripted else "check")
            and r["provider"] == ("session" if scripted else "none")
            and usage["checks"] == usage["guest_attempts"] == count
            and usage["edits"] == max(count - 1, 0)
            and usage["decisions"] == (len(actions()) if scripted else 0)
            and usage["api_key_calls"] == usage["codex_invocations"] == usage["chatgpt_requests"] == 0
            and not r["host_changes"] and not r["unresolved_effects"], f"Wrong outcome for {case}")
    grades = [e["data"] for e in rows if e.get("operation") == "evidence"]
    require(len(grades) == count, "Missing or unexpected evidence")
    if not count:
        require(r["candidate"] is None and r["first_eligible_us"] is None, "Accepted stale patch")
        return r
    require(grades[0] == r["before"] and grades[-1] == r["after"]
            and grades[0]["revision"] == r["base"] and grades[-1]["revision"] == r["candidate"]
            and grades[0]["example"]["actual"] == "a\r\n\r\n\r\n"
            and grades[0]["passed"] == 16 and grades[0]["baseline"]
            and not grades[0]["failures"] and all(
                g["total"] == 16 and g["skips"] == 0 and g["contract"] == r["contract"]
                and g["example"]["arguments_unchanged"] for g in grades)
            and all(not g["baseline"] for g in grades[1:]), "Baseline or inventory changed")
    if scripted or case == "collapse":
        require(grades[1]["passed"] == 10 and grades[1]["failures"] == WRONG_FAILURES
                and grades[1]["example"]["actual"] == "a\r\n", "Did not reject line collapse")
    if scripted:
        require(r["answer"] == ANSWER and len(r["references"]) == 1
                and r["references"][0]["path"] == ENTRY and
                r["references"][0]["revision"] == r["candidate"], "Missing current explanation")
    if status == "verified":
        require(grades[-1]["passed"] == 16 and not grades[-1]["failures"]
                and grades[-1]["example"]["actual"] == "a\r\n\n\n"
                and 0 < r["first_eligible_us"] <= r["elapsed_us"], "Insufficient final evidence")
    else:
        require(r["first_eligible_us"] is None, "Wrong candidate considered eligible")
    return r


def compare_results(cases):
    for key in ("base", "checker", "contract", "guest_profile"):
        require(len({r[key] for r in cases.values()}) == 1, "Different " + key)
    repair = cases["repair"]
    require(all(repair[key] == cases["codex"][key] for key in
                ("patch_digest", "candidate", "before", "after")), "Different Codex patch")
    require(cases["upstream"]["candidate"] != repair["candidate"]
            and cases["upstream"]["before"] == repair["before"] == cases["collapse"]["before"]
            and cases["upstream"]["after"]["observed_digest"] == repair["after"]["observed_digest"],
            "Results differ from the accepted upstream revision")


def brief(r, duration):
    longest = r.get("longest")
    return dict(task=r["task"], status=r["status"], candidate=r["candidate"], wall_us=duration,
                first_eligible_us=r["first_eligible_us"], controller_us=r["elapsed_us"],
                longest_operation=longest["operation"] if longest else None,
                longest_us=longest["finish_us"] - longest["start_us"] if longest else None,
                post_eligible_us=r["critical_path"]["post_eligible_us"],
                guest_stages_us=r["critical_path"]["guest_stages_us"],
                controller_pss_kib=r["memory"]["controller_pss_peak_sample_kib"],
                qemu_rss_kib=r["memory"]["qemu_peak_rss_kib"],
                worker_rss_kib=r["memory"]["guest_worker_peak_rss_kib"],
                usage=r["usage"])


def exercise(binary, out):
    started = time.monotonic_ns()
    inputs()
    initial = tree(FIXTURE)
    identity = sha(binary)
    base = [binary, "--state", out/"private", "--json"]
    scope = ["--base", FIXTURE, "--file", ENTRY, "--contract", FIXTURE/"acceptance.json", "--timeout", "240"]
    script = b"".join(json.dumps(a).encode() + b"\n" for a in actions())
    frozen = (time.monotonic_ns() - started) // 1000
    cases, results = {}, {}

    def invoke(label, command, data=b"", replay=None):
        start = time.monotonic_ns()
        p = subprocess.run([*base, *command], input=data, capture_output=True, timeout=320,
                           cwd=out, env=dict(PATH=os.defpath, HOME=str(out), NO_COLOR="1"))
        duration = (time.monotonic_ns() - start) // 1000
        with (out/(label+".jsonl")).open("xb") as dest:
            dest.write(p.stdout)
        rows = terminal(p.stdout, replay)
        require(rows[-1]["exit"] == p.returncode and not p.stderr and tree(FIXTURE) == initial
                and sha(binary) == identity, "Changed fixture, binary or child status")
        print(label, rows[-1]["status"], f"{duration/1e6:.2f} s", flush=True)
        return rows, duration

    for case in ("repair", "codex", "collapse", "stale", "upstream"):
        if case == "repair":
            args = ["fix", GOAL, "--provider", "session", "--explain-change",
                    "--max-decisions", "4", "--max-edits", "2", *scope]
        else:
            patch = case if case != "stale" else "collapse"
            args = ["check", "--patch", FIXTURE/(patch+".patch"), *scope]
            if case in ("codex", "stale"):
                args.extend(["--expected-revision", cases["repair"]["candidate"]])
        rows, elapsed = invoke(case, args, script if case == "repair" else b"")
        r = cases[case] = inspect(rows, case)
        results[case] = brief(r, elapsed)
        if case != "stale":
            replay, _ = invoke(case+".trace", ["explain", r["task"]], replay=r["task"])
            require(replay[-1]["receipt"] == r, "Durable outcome changed")
    compare_results(cases)
    task = cases["repair"]["task"]
    review, review_us = invoke("review", ["review", task], replay=task)
    require(review[-1]["receipt"] == cases["repair"], "Review does not match the repair")
    package = out/"export"
    exported, export_us = invoke("export", ["export", task, "--out", package])
    require(exported[-1]["result"]["verified"] and (package/"COMPLETE").is_file()
            and (package/"change.patch").read_bytes() == (FIXTURE/"codex.patch").read_bytes(),
            "Unexpected publication result")
    return dict(schema="bolt.cpython-dedent/1", binary=identity, script=sha(Path(__file__)),
                report="https://github.com/python/cpython/issues/59250",
                upstream="6aa88a2cb36240fe2b587f2e82043873270a27cf", files=PINNED,
                fixture_setup_us=frozen, attempts=results, review_command_us=review_us,
                export_us=export_us, provider_requests=0, inference=False,
                human_review=dict(decision=None, duration_ms=None), billing="No provider dispatch in this replay.",
                unchanged_checkout=True, matching_upstream_observations=16)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--out", type=Path, required=True,
                        help="A new, private directory outside the source checkout. Keeps receipts on failure.")
    args = parser.parse_args()
    output = args.out.resolve()
    require(not output.is_relative_to(ROOT.resolve()), "Select a destination outside the checkout")
    output.mkdir(mode=0o700, exist_ok=False)
    with (output/"report.json").open("x") as destination:
        json.dump(exercise(args.binary.resolve(strict=True), output), destination, indent=2, sort_keys=True)
        destination.write("\n")
