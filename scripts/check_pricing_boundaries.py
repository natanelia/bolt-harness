#!/usr/bin/env python3
"""Check two voucher patches under the existing suite and a separate function contract.

    python3 -EsB scripts/check_pricing_boundaries.py ./bh --out NEW_DIRECTORY
    python3 -EsB scripts/check_pricing_boundaries.py --audit DIRECTORY

Live runs require the measured Linux x86-64 release and its checkpoint guest.
Audit reads the saved traces and fixture data only. Neither path uses a model.
"""
import argparse
import difflib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

import check_addon_repair as original
from audit_lanes import CHECK, matches, same, stream
from audit_offline import LAB, binary_id, load, sha
from check_addon_repair import PRICING, SHIPPING, TEST, TIMEOUT
from check_evidence import ROOT, require
from check_examples import expected, json_digest
from check_package_examples import snapshot

FIXTURES = ROOT / "tests/checkout-review"
CONTRACT = FIXTURES / "contract.json"
ALTERNATE = FIXTURES / "alternate.patch"
DELIVERY = LAB / "checkout.patch"
CASES = ("alternate-suite", "alternate-boundaries", "checkout-boundaries")
WRONG = {"empty order with voucher": -27, "oversized voucher on a free shipping order": -4999}


def alternate(files):
    """This patch protects shipping only when a fee is present. It can issue a negative bill."""
    text = files[PRICING].decode()
    changed = text.replace("    return " + original.OLD, """    shipping = delivery_fee(merchandise)
    if shipping and voucher_cents >= merchandise:
        return shipping
    return merchandise + shipping - voucher_cents""")
    patch = "".join(difflib.unified_diff(text.splitlines(True), changed.splitlines(True),
                                         "a/" + PRICING, "b/" + PRICING)).encode()
    require(patch and patch == ALTERNATE.read_bytes(), "Changed alternate patch")
    return original.revision({**files, PRICING: changed.encode()})[0], patch


def grade(cases, contract, revision, baseline=False, errors=None):
    """Rebuild all ordered outputs and unchanged arguments without importing shop code."""
    errors = errors or {}
    rows, failures = [], []
    example = None
    for i, case in enumerate(cases):
        name, args = case["name"], case["args"]
        before, after = case["before"], case["after"]
        value = before if baseline else errors.get(name, after)
        rows.append(dict(id=i, kind="return", value=value, after=args))
        failed = value != (before if baseline else after)
        if (failed and not failures) or (example is None and before != after):
            example = dict(name=name, input=args, before=before, expected=after, actual=value,
                           arguments_unchanged=True)
        if failed:
            failures.append(name)
    require(example and failures == list(errors), "Missing voucher boundary or counterexample")
    observed = json_digest("bolt.observations/1", dict(error=None, line=None, rows=rows))
    return dict(check=CHECK, baseline=baseline, contract=contract, revision=revision, example=example,
                passed=len(rows)-len(failures), total=len(rows), failures=failures, skips=0,
                observed_digest=observed)


def reference():
    binary = binary_id(LAB, None)
    repair = original.audit_report(LAB / "repair.json", binary)
    receipt = repair["check"]
    files = original.inputs()
    require(sha(DELIVERY) == repair["patch_sha256"], "Export differs from the recorded checkout repair")
    candidate, patch = alternate(files)
    contract, hashes, count = expected(CONTRACT, receipt["checker"])
    cases = json.loads(json.dumps(load(CONTRACT)["cases"], sort_keys=True))
    before = grade(cases, contract, receipt["base"], baseline=True)
    after = grade(cases, contract, receipt["candidate"])
    require(count == 18 and contract != receipt["contract"] and candidate != receipt["candidate"]
            and hashes == dict(before=before["observed_digest"], after=after["observed_digest"]),
            "Changed pricing comparison")
    # Retain the exact source selection, runner and no-model usage from the original recheck.
    common = {k: receipt[k] for k in ("schema", "intent", "provider", "policy", "runner", "guest_profile",
              "checker", "scope", "base", "inventory", "usage", "review", "host_changes", "unresolved_effects",
              "parent", "recipe", "history")}
    alt = dict(candidate=candidate, patch_bytes=len(patch), patch_digest=json_digest("bolt.patch/1", patch.decode()))
    good = {k: receipt[k] for k in alt}
    suite = receipt["contract"]
    trials = {
        CASES[0]: dict(**common, **alt, contract=suite, before=receipt["before"],
                       after=original.expected_grade(False, candidate, suite)),
        CASES[1]: dict(**common, **alt, contract=contract, before=before,
                       after=grade(cases, contract, candidate, errors=WRONG)),
        CASES[2]: dict(**common, **good, contract=contract, before=before, after=after),
    }
    summary = dict(schema="bolt.checkout-boundaries/1", binary=binary, script=sha(Path(__file__)),
                   repair=repair["fix"]["task"], recheck=receipt["task"], contract=sha(CONTRACT),
                   alternate=sha(ALTERNATE), delivery=sha(DELIVERY), checkout_unchanged=True)
    return summary, trials


def validate(rows, trial, code):
    plan, end = rows[0], rows[-1]
    r = end["receipt"]
    failed = bool(trial["after"]["failures"])
    status = "failed" if failed else "verified"
    reasons = [dict(status="failed", reason="The current candidate contradicts a required check.")] if failed else []
    require(type(code) is int and code == int(failed) and matches(end, exit=code, status=status)
            and matches(r, **trial, task=plan["task"], reasons=reasons, exit=code, status=status)
            and "addons" not in r and "local" not in r
            and (r["first_eligible_us"] is None if failed else 0 < r["first_eligible_us"] <= r["elapsed_us"]),
            "Unexpected result, evidence, authority or candidate")
    require(matches(plan, event="plan", intent="check", account="none", billing="none", host_apply=False,
                    model=None, selection=r["scope"], checker=r["checker"], base=r["base"])
            and plan["contract"]["id"] == r["contract"]
            and [x.get("operation") for x in rows] == [None, "baseline", "evidence", "change",
                                                       "candidate", "evidence", None]
            and all(x["event"] == "progress" for x in rows[1:-1])
            and same([x["data"] for x in rows[1:-1]], [
                dict(revision=r["base"]), trial["before"],
                dict(base="r1", revision=r["candidate"], patch_bytes=r["patch_bytes"]),
                dict(revision=r["candidate"]), trial["after"]]), "Missing check or changed plan")
    return r


def audit(folder):
    summary, trials = reference()
    report = load(folder / "report.json")
    records = report.pop("runs")
    require(same(report, summary) and set(records) == set(CASES), "Missing trial or changed input")
    tasks = {summary["repair"], summary["recheck"]}
    results = {}
    for name, trial in trials.items():
        record = records[name]
        task = record["task"]
        require(re.fullmatch("[0-9a-f]{32}", task) and task not in tasks, "Repeated task")
        tasks.add(task)
        rows = stream(folder, name, task)
        require(record["sha256"] == sha(folder / (name + ".jsonl")), "Changed trace")
        results[name] = validate(rows, trial, record["exit"])
    return results


def exercise(binary, root, folder):
    summary, trials = reference()
    require(sha(binary) == summary["binary"], "Supply the measured Linux x86-64 executable")
    project = root / "checkout"
    for name, body in original.inputs().items():
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    initial = snapshot(project)
    env = dict(HOME=str(root), LANG="C.UTF-8", PATH="", TERM="dumb")
    if "BOLT_MANAGED_POLICY" in os.environ:
        env["BOLT_MANAGED_POLICY"] = os.environ["BOLT_MANAGED_POLICY"]
    start = [binary, "--bare", "--json", "--state", root / "state", "check", "--base", project,
             "--file", PRICING, "--read", SHIPPING, "--timeout", str(TIMEOUT)]
    records = {}
    for name, trial in trials.items():
        scope = ["--test", TEST] if name == CASES[0] else ["--read", TEST, "--contract", CONTRACT]
        patch = DELIVERY if name == CASES[2] else ALTERNATE
        cmd = [*start, *scope, "--patch", patch, "--expected-revision", trial["candidate"]]
        path = folder / (name + ".jsonl")
        # Keep the raw stream even if interrupted, rejected, or missing a terminal event.
        with path.open("xb") as out:
            p = subprocess.run(cmd, cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=out,
                               stderr=subprocess.PIPE, timeout=TIMEOUT + 60)
        require(not p.stderr and snapshot(project) == initial, "Unexpected diagnostics or changed checkout")
        rows = stream(folder, name, None)
        r = validate(rows, trial, p.returncode)
        records[name] = dict(task=r["task"], exit=p.returncode, sha256=sha(path))
        print(name, r["status"], f"{r['after']['passed']}/{r['after']['total']}", flush=True)
    require(sha(binary) == summary["binary"], "Executable changed")
    with (folder / "report.json").open("x") as out:
        json.dump(dict(summary, runs=records), out, indent=2, sort_keys=True)
        out.write("\n")
    audit(folder)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?")
    parser.add_argument("--out", type=Path, help="New folder for all three traces")
    parser.add_argument("--audit", type=Path, help="Check a saved folder without starting Bolt")
    args = parser.parse_args()
    if args.audit:
        if args.binary or args.out:
            parser.error("--audit reads saved traces only")
        audit(args.audit)
        print("Offline audit passed. The alternate passed the suite but failed two boundaries.")
        return
    if not args.binary or not args.out:
        parser.error("Supply the release binary and --out NEW_DIRECTORY or --audit DIRECTORY")
    os.umask(0o077)
    args.out.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(prefix="bolt-pricing-") as tmp:
        root = Path(tmp).resolve()
        try:
            exercise(args.binary.resolve(strict=True), root, args.out)
        except BaseException:
            state = root / "state"
            if state.exists():
                hold = Path(tempfile.mkdtemp(prefix="bolt-pricing-investigate-", dir=root.parent)) / "state"
                state.rename(hold)
                print(f"Private state preserved at {hold}", flush=True)
            raise


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, TypeError, ValueError, AttributeError, IndexError, RecursionError,
            subprocess.TimeoutExpired) as exc:
        raise SystemExit(f"Incomplete or inconsistent pricing evidence. {exc}") from None
