#!/usr/bin/env python3
"""Regrade alpha.9's checked voucher patch and a suite-passing counterexample.

Capture requires the checkpoint guest, a previously checked repair and the
independently supplied SHA-256 of the release executable. Release replay reads
the installed repair and audited build identities. No model is involved.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

import check_addon_repair as repair
import check_alpha9 as release
import check_pricing8 as grading
import check_pricing_boundaries as pricing
from audit_lanes import LIMITS, same, stream
from audit_offline import binary_id, load, sha
from audit_platforms import current_inputs, version_at
from check_addon_repair import PRICING, SHIPPING, TEST, TIMEOUT
from check_evidence import ROOT, require
from check_examples import expected, json_digest
from check_package_examples import snapshot
from check_pricing_boundaries import ALTERNATE, CASES, CONTRACT, WRONG
from package import check_binary_source, source_fingerprint

REPAIR = release.LAB / "offline/repair.json"


def reference(path, binary):
    """Derive grades with the current repair's checker. Never import the checkout."""
    report = repair.audit_report(path, binary)
    checked = report["check"]
    files = repair.inputs()
    patch = repair.oracle(files)["patch"]
    alternate, wrong = pricing.alternate(files)
    require(sha(CONTRACT) == grading.FIXTURE, "Changed 18-case contract")
    contract, hashes, count = expected(CONTRACT, checked["checker"])
    cases = json.loads(json.dumps(load(CONTRACT)["cases"], sort_keys=True))
    before = pricing.grade(cases, contract, checked["base"], baseline=True)
    after = pricing.grade(cases, contract, checked["candidate"])
    require(count == 18 and contract != checked["contract"] and alternate != checked["candidate"]
            and hashes == dict(before=before["observed_digest"], after=after["observed_digest"]),
            "Unexpected contract or revisions")

    # Keep the exact no-model recheck scope. The independent CLI uses bare defaults.
    common = {key: checked[key] for key in (
        "schema", "intent", "provider", "policy", "runner", "guest_profile", "checker", "scope",
        "base", "inventory", "usage", "review", "host_changes", "unresolved_effects", "parent", "recipe", "history")}
    common.update(billing="No provider.", answer="", references=[], explain_change=False, limits=dict(LIMITS, bare=True))
    trials = {}
    for name, revision, diff, baseline, grade in (
        (CASES[0], alternate, wrong, checked["before"], repair.expected_grade(False, alternate, checked["contract"])),
        (CASES[1], alternate, wrong, before, pricing.grade(cases, contract, alternate, errors=WRONG)),
        (CASES[2], checked["candidate"], patch, before, after),
    ):
        trials[name] = dict(**common, before=baseline, after=grade, contract=grade["contract"], candidate=revision,
                            patch_bytes=len(diff), patch_digest=json_digest("bolt.patch/1", diff.decode()))
    summary = dict(schema="bolt.checkout-boundaries/3", binary=binary, checker=checked["checker"],
                   script=sha(Path(__file__)), validator=sha(Path(grading.__file__)), grader=sha(Path(pricing.__file__)),
                   repair_sha256=sha(path), repair=report["fix"]["task"], recheck=checked["task"],
                   contract=grading.FIXTURE, alternate=sha(ALTERNATE), delivery=report["patch_sha256"],
                   checkout_unchanged=True)
    return summary, trials, patch


def replay(folder, proof):
    summary, trials, patch = proof
    files = {"checkout.patch", "report.json", *(name + ".jsonl" for name in trials)}
    require(folder.is_dir() and not folder.is_symlink(), "Invalid checkout folder")
    found = {p.name for p in folder.iterdir()}
    require(files <= found <= files | {"README.md"}
            and all((folder / name).is_file() and not (folder / name).is_symlink() for name in found),
            "Missing, unexpected or linked checkout evidence")
    export = folder / "checkout.patch"
    require(export.stat().st_size == len(patch) and export.read_bytes() == patch and sha(export) == summary["delivery"],
            "Regraded bytes differ from the reviewed export")
    record = load(folder / "report.json")
    runs = record.pop("runs")
    require(same(record, summary) and set(runs) == set(trials), "Changed driver, repair or case inventory")
    seen = {summary["repair"], summary["recheck"]}
    results = {}
    for name, trial in trials.items():
        task = runs[name]["task"]
        require(re.fullmatch("[0-9a-f]{32}", task) and task not in seen, "Missing or repeated task")
        seen.add(task)
        rows = stream(folder, name, task)
        code = rows[-1]["exit"]
        require(same(runs[name], dict(task=task, exit=code, sha256=sha(folder / (name + ".jsonl")))),
                "Trace changed after capture")
        results[name] = grading.validate(rows, trial, code)
    return results


def audit(folder):
    # The installed repair route calls check_alpha9.receipt_inputs. It checks
    # the maintenance pin and Linux executable before rebuilding the checker.
    require(REPAIR.resolve(strict=True) == REPAIR, "Unexpected release repair path")
    return replay(folder, reference(REPAIR, binary_id(REPAIR.parent, None)))


def capture(binary, identity, path, folder, root):
    require(version_at(ROOT) == release.VERSION and sha(binary) == identity, "Wrong release or executable SHA-256")
    check_binary_source(binary.read_bytes(), source_fingerprint(current_inputs(ROOT)))
    proof = reference(path, identity)
    summary, trials, patch = proof
    folder.mkdir(mode=0o700)
    export = folder / "checkout.patch"
    with export.open("xb") as dest:
        dest.write(patch)
    project = root / "checkout"
    for name, body in repair.inputs().items():
        target = project / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
    original = snapshot(project)
    env = dict(HOME=str(root), LANG="C.UTF-8", PATH="", TERM="dumb")
    if "BOLT_MANAGED_POLICY" in os.environ:
        env["BOLT_MANAGED_POLICY"] = os.environ["BOLT_MANAGED_POLICY"]
    command = [binary, "--bare", "--json", "--state", root / "state", "check", "--base", project,
               "--file", PRICING, "--read", SHIPPING, "--timeout", str(TIMEOUT)]
    runs = {}
    for name, trial in trials.items():
        selection = ["--test", TEST] if name == CASES[0] else ["--read", TEST, "--contract", CONTRACT]
        diff = export if name == CASES[2] else ALTERNATE
        args = [*command, *selection, "--patch", diff, "--expected-revision", trial["candidate"]]
        trace = folder / (name + ".jsonl")
        require(sha(binary) == identity and sha(export) == summary["delivery"] and sha(ALTERNATE) == summary["alternate"]
                and sha(CONTRACT) == summary["contract"], "Changed execution input")
        with trace.open("xb") as out:
            run = subprocess.run(args, cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=out,
                                 stderr=subprocess.PIPE, timeout=TIMEOUT + 60)
        require(not run.stderr and snapshot(project) == original and sha(binary) == identity,
                "Diagnostics or changed checkout or executable")
        receipt = grading.validate(stream(folder, name, None), trial, run.returncode)
        runs[name] = dict(task=receipt["task"], exit=run.returncode, sha256=sha(trace))
        print(name, receipt["status"], f"{receipt['after']['passed']}/{receipt['after']['total']}", flush=True)
    with (folder / "report.json").open("x") as out:
        print(json.dumps(dict(summary, runs=runs), indent=2, sort_keys=True), file=out)
    replay(folder, reference(path, identity))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--sha256", help="Reviewed release executable digest")
    parser.add_argument("--repair", type=Path, help="Fresh repair report from check_addon_repair.py")
    parser.add_argument("--out", type=Path, help="Fresh directory for all three traces")
    parser.add_argument("--audit", type=Path, help="Replay against the installed alpha.9 repair and release pins")
    args = parser.parse_args()
    if args.audit:
        if any(value is not None for value in (args.binary, args.sha256, args.repair, args.out)):
            parser.error("--audit uses the installed release records only")
        audit(args.audit)
        print("Offline audit passed. Both pass the suite. The alternate fails two of 18 examples.")
        return
    if not all((args.binary, args.sha256, args.repair, args.out)):
        parser.error("Use --binary FILE --sha256 HASH --repair FILE --out NEW_DIRECTORY or --audit DIRECTORY")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="bolt-pricing-") as tmp:
        root = Path(tmp).resolve()
        try:
            capture(args.binary.resolve(strict=True), args.sha256, args.repair, args.out.absolute(), root)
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
        raise SystemExit(f"Incomplete or inconsistent voucher evidence. {exc}") from None
