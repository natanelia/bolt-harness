#!/usr/bin/env python3
"""Contrast the alpha.8 checkout repair with a wrong patch that passes the suite.

    python3 -EsB scripts/check_pricing8.py ./bh --out NEW_DIRECTORY
    python3 -EsB scripts/check_pricing8.py --audit evidence/alpha8/pricing

Only capture needs the Linux x86-64 release and the pinned checkpoint guest.
Both modes require the checked repair receipts. The development cases await
human review. An offline record match cannot authenticate their author.
"""
import argparse
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

import check_addon_repair as repair
import check_pricing_boundaries as pricing
from audit_lanes import LIMITS, matches, same, stream
from audit_offline import load, sha
from check_addon_repair import PRICING, SHIPPING, TEST, TIMEOUT
from check_evidence import ROOT, require
from check_examples import expected, json_digest
from check_package_examples import snapshot
from check_pricing_boundaries import ALTERNATE, CASES, CONTRACT, WRONG

LAB = ROOT / "evidence/alpha8"
REPAIR = LAB / "offline/repair.json"
BINARY = "ebd4969983dbe97f950e5fa88b96e35671a4c417b6f7290eb1f7d41b236260f8"
FIXTURE = "7a0598d262ecea8f1a87fc9f5cff1389878dbdc2cc39f86728b11adefcce32d1"


def reference(path):
    """Bind the exact bytes of the checked export and independently grade all outputs."""
    report = repair.audit_report(path, BINARY)
    receipt = report["check"]
    files = repair.inputs()
    delivery = repair.oracle(files)["patch"]
    wrong_id, wrong_patch = pricing.alternate(files)
    require(sha(CONTRACT) == FIXTURE, "Changed 18-case contract")
    contract, hashes, count = expected(CONTRACT, receipt["checker"])
    cases = json.loads(json.dumps(load(CONTRACT)["cases"], sort_keys=True))
    before = pricing.grade(cases, contract, receipt["base"], baseline=True)
    after = pricing.grade(cases, contract, receipt["candidate"])
    require(count == 18 and contract != receipt["contract"] and wrong_id != receipt["candidate"]
            and hashes == dict(before=before["observed_digest"], after=after["observed_digest"]),
            "Wrong comparison contract or revisions")
    shared = {k: receipt[k] for k in (
        "schema", "intent", "provider", "policy", "runner", "guest_profile", "checker", "scope", "base",
        "inventory", "usage", "review", "host_changes", "unresolved_effects", "parent", "recipe", "history")}
    shared.update(billing="No provider.", answer="", references=[], explain_change=False)
    shared["limits"] = dict(LIMITS, bare=True)
    wrong = dict(candidate=wrong_id, patch_bytes=len(wrong_patch),
                 patch_digest=json_digest("bolt.patch/1", wrong_patch.decode()))
    correct = {k: receipt[k] for k in wrong}
    suite = receipt["contract"]
    trials = {
        CASES[0]: dict(**shared, **wrong, contract=suite, before=receipt["before"],
                       after=repair.expected_grade(False, wrong_id, suite)),
        CASES[1]: dict(**shared, **wrong, contract=contract, before=before,
                       after=pricing.grade(cases, contract, wrong_id, errors=WRONG)),
        CASES[2]: dict(**shared, **correct, contract=contract, before=before, after=after),
    }
    summary = dict(schema="bolt.checkout-boundaries/2", binary=BINARY, script=sha(Path(__file__)),
                   grader=sha(Path(pricing.__file__)), repair_sha256=sha(path), repair=report["fix"]["task"],
                   recheck=receipt["task"], contract=FIXTURE, alternate=sha(ALTERNATE),
                   delivery=report["patch_sha256"], checkout_unchanged=True)
    return summary, trials, delivery


def validate(rows, trial, code):
    r = pricing.validate(rows, trial, code)
    plan, path = rows[0], r["critical_path"]
    elapsed = r["elapsed_us"]
    post = None if code else elapsed - r["first_eligible_us"]
    require(matches(plan, exposure="local only", limits=trial["limits"], inventory=r["inventory"],
                    guest_profile=r["guest_profile"], parent=None, recipe=None)
            and matches(r["obligations"], required=trial["after"]["check"], current=0, observations=0, stale=0)
            and matches(path, failed_operations=code, model_request_us=0, post_eligible_us=post, elapsed_us=elapsed)
            and matches(path["guest_host_intervals"], samples=2) and matches(path["included_in_model"], samples=0)
            and type(elapsed) is int and 0 < elapsed <= TIMEOUT * 1_000_000
            and (code or type(r["first_eligible_us"]) is int)
            and 0 < path["guest_stages_us"] <= path["dependent_work_us"] <= elapsed
            and path["guest_stages_us"] + path["controller_us"] + path["client_wait_us"] == path["dependent_work_us"]
            and path["dependent_work_us"] + path["outside_path_us"] == elapsed,
            "Changed limits, incomplete guest evidence or inconsistent timing")
    scope = plan["contract"]["scope"]
    if trial["after"]["total"] == 4:
        require(matches(scope, kind="suite", evidence="in-process", entry=TEST, regressions=[]),
                "Unexpected suite scope")
    else:
        names = [item["name"] for item in load(CONTRACT)["cases"]]
        require(same(scope, dict(kind="function", entry=PRICING, function="invoice_total", purpose="repair",
                                 arguments_must_survive=True, cases=names, structure=[])), "Changed function scope")
    return r


def audit(folder, path=REPAIR):
    summary, trials, delivery = reference(path)
    for name in ("checkout.patch", "report.json", *(case + ".jsonl" for case in CASES)):
        require(stat.S_ISREG((folder / name).lstat().st_mode), "Expected a regular file")
    patch = folder / "checkout.patch"
    require(patch.stat().st_size == len(delivery) and patch.read_bytes() == delivery
            and sha(patch) == summary["delivery"], "Patch differs from the checked export")
    report = load(folder / "report.json")
    runs = report.pop("runs")
    require(same(summary, report) and set(runs) == set(trials), "Changed inputs or missing trial")
    tasks = {summary["repair"], summary["recheck"]}
    results = {}
    for name, trial in trials.items():
        record = runs[name]
        task = record["task"]
        require(re.fullmatch("[a-f0-9]{32}", task) and task not in tasks, "Invalid or reused task")
        tasks.add(task)
        rows = stream(folder, name, task)
        require(same(record, dict(task=task, exit=rows[-1]["exit"], sha256=sha(folder / (name + ".jsonl")))),
                "Trace does not match its report")
        results[name] = validate(rows, trial, record["exit"])
    return results


def capture(binary, path, root, folder):
    require(sha(binary) == BINARY, "Expected the measured alpha.8 Linux x86-64 executable")
    summary, trials, delivery = reference(path)
    # The repair driver removes temporary state. Recreate only the bytes bound by both receipts.
    patch = folder / "checkout.patch"
    with patch.open("xb") as out:
        out.write(delivery)
    require(sha(patch) == summary["delivery"], "Reconstructed patch differs from export")
    project = root / "checkout"
    for name, body in repair.inputs().items():
        item = project / name
        item.parent.mkdir(parents=True, exist_ok=True)
        item.write_bytes(body)
    initial = snapshot(project)
    env = dict(HOME=str(root), LANG="C.UTF-8", PATH="", TERM="dumb")
    if "BOLT_MANAGED_POLICY" in os.environ:
        env["BOLT_MANAGED_POLICY"] = os.environ["BOLT_MANAGED_POLICY"]
    cmd = [binary, "--bare", "--json", "--state", root / "state", "check", "--base", project,
           "--file", PRICING, "--read", SHIPPING, "--timeout", str(TIMEOUT)]
    runs = {}
    for name, trial in trials.items():
        selection = ["--test", TEST] if name == CASES[0] else ["--read", TEST, "--contract", CONTRACT]
        diff = patch if name == CASES[2] else ALTERNATE
        args = [*cmd, *selection, "--patch", diff, "--expected-revision", trial["candidate"]]
        trace = folder / (name + ".jsonl")
        with trace.open("xb") as out:
            proc = subprocess.run(args, cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=out,
                                  stderr=subprocess.PIPE, timeout=TIMEOUT + 60)
        require(not proc.stderr and snapshot(project) == initial and sha(binary) == BINARY,
                "Unexpected diagnostics or changed checkout or executable")
        result = validate(stream(folder, name, None), trial, proc.returncode)
        runs[name] = dict(task=result["task"], exit=proc.returncode, sha256=sha(trace))
        print(name, result["status"], f"{result['after']['passed']}/{result['after']['total']}", flush=True)
    with (folder / "report.json").open("x") as out:
        json.dump(dict(summary, runs=runs), out, sort_keys=True, indent=2)
        out.write("\n")
    audit(folder, path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", type=Path)
    parser.add_argument("--repair", type=Path, default=REPAIR, help="Checked alpha.8 repair report")
    parser.add_argument("--audit", type=Path, help="Audit saved traces without executing Bolt")
    parser.add_argument("--out", type=Path, help="New folder for three independent checks")
    args = parser.parse_args()
    if args.audit:
        if args.binary or args.out:
            parser.error("--audit reads saved traces only")
        audit(args.audit, args.repair)
        print("Offline audit passed. Both pass the suite. Only the repair satisfies all 18 examples.")
        return
    if not args.binary or not args.out:
        parser.error("Supply the release binary and --out NEW_DIRECTORY or use --audit")
    os.umask(0o077)
    args.out.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(prefix="bolt-checkout-") as tmp:
        root = Path(tmp).resolve()
        try:
            capture(args.binary.resolve(strict=True), args.repair, root, args.out.resolve(strict=True))
        except BaseException:
            state = root / "state"
            if state.exists():
                hold = Path(tempfile.mkdtemp(prefix="bolt-checkout-investigate-", dir=root.parent)) / "state"
                state.rename(hold)
                print(f"Private state preserved at {hold}", flush=True)
            raise


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, TypeError, ValueError, AttributeError, IndexError, RecursionError,
            subprocess.TimeoutExpired) as exc:
        raise SystemExit(f"Incomplete or inconsistent checkout evidence. {exc}") from None
