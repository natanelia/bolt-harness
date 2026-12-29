#!/usr/bin/env python3
"""Audit an alpha.11 to alpha.12 history upgrade and a disposable rollback on Linux."""
import argparse
import json
import os
from pathlib import Path
import platform
import tempfile

import check_release11 as old
import check_release12 as new
import check_upgrade11 as study
import upgrade_profile as profile
from check_cross_journal import matches, require, sha
from check_upgrade10 import LINUX, canonical, contents, digest, parse

ROOT = Path(__file__).resolve().parents[1]
REPORT = new.LAB / "upgrade/report.json"
BUILDS = new.LAB / "platforms/builds.jsonl"
ARCHIVE = ROOT / "website/downloads/Bolt-5.0.0-alpha.11-preview-app-linux-x86_64.tar.gz"
ARCHIVE_SHA = "118227b6f8fc3fe2fc6e8189ac5fa474d97a3eb5de68d9834b8e934d191155d2"
BUILDS_SHA = "d97a841b3360971fc72f22bdf6fd82efe488fc76775b6347dc59363c4c7b7872"
HISTORY_SHA = "931f3a309a0d6f004677d009f6c56de35c2a53716aa1980be3ab7df1dc4500b1"
DRIVERS = ("check_upgrade12", "upgrade_profile", *study.DRIVERS)


def prior():
    builds = old.LAB / "platforms/builds.jsonl"
    saved = contents(old.LAB / "upgrade/report.json")
    require(digest(contents(builds)) == BUILDS_SHA and digest(saved) == HISTORY_SHA,
            "Changed previous release evidence")
    controller = profile.Controller.pinned(old).read(builds)
    require(matches(parse(saved), **profile.prefixed("alpha11", controller)),
            "Previous history and release disagree")
    return controller


def inputs(builds):
    previous = prior()
    current = profile.Controller.pinned(new).read(builds)
    paths = [ROOT / "scripts" / (name + ".py") for name in DRIVERS] + [ROOT / "integrations/local/peer.py"]
    return dict(**profile.prefixed("alpha11", previous), **profile.prefixed("alpha12", current),
                alpha11_archive_sha256=ARCHIVE_SHA, alpha11_history_sha256=HISTORY_SHA, alpha11_builds_sha256=BUILDS_SHA,
                drivers={str(path.relative_to(ROOT)): digest(contents(path)) for path in paths})


def report(pins, data):
    previous, current = pins["alpha11_checker"], pins["alpha12_checker"]
    require(previous != current, "Checker identity did not change")
    study.check_history(data, profile.roles(previous, current))
    drafts = data["sandboxed"]
    require(set(drafts) == {"forward", "rollback"}, "Wrong private draft cases")
    study.check_private(drafts["forward"], previous)
    study.check_private(drafts["rollback"], current)
    session = data["named_session"]
    profile.check_named(session, previous, current)
    # Every trial is a different task. No named turn may stand in for a
    # standalone record or repeat a task from the seven-turn Git fixture.
    tasks = [entry["task"] for entry in data["checkpoints"][-1]["audit"]["entries"]]
    tasks.extend(row["task"] for row in data["rechecks"].values())
    tasks.extend(row["task"] for row in drafts.values())
    tasks.extend(row["task"] for row in session["turns"])
    require(len(tasks) == len(set(tasks)) and session["id"] != data["checkpoints"][0]["audit"]["session"],
            "Repeated task or session across fixtures")
    fields = ("checkpoints", "receipts", "claims", "exports", "outcomes", "rechecks", "sandboxed", "named_session")
    checked = dict(schema="bolt.upgrade/3", platform=LINUX, **pins, **{k: data[k] for k in fields},
                   route="scripted-session-and-canned-local-peer", inference=False, guest_runs=0,
                   checkout_unchanged=True, original_journals_unchanged=True, grants_restored=0, effects_replayed=0,
                   verified_claims_made_stale_per_direction=6, mixed_turns=6, rollback_copy_turns=7,
                   production_ready=False)
    return dict(checked, capture_sha256=digest(canonical(checked)))


def audit(path=REPORT, builds=None):
    """Reconstruct all expected outcomes from the release pins. Never launch either app."""
    try:
        saved = parse(contents(path))
        result = report(inputs(BUILDS if builds is None else builds), saved)
        study.exact(saved, result, "report, release or driver")
        return result
    except (AttributeError, KeyError, IndexError, TypeError, RecursionError) as error:
        raise ValueError("Malformed upgrade evidence") from error


def capture(binary, builds, archive=ARCHIVE):
    require(platform.system() == "Linux" and platform.machine() == "x86_64", "Requires Linux x86-64")
    require("BOLT_MANAGED_POLICY" not in os.environ, "Use a dedicated unmanaged test environment")
    pins = inputs(builds)
    previous = prior()
    current = profile.Controller.pinned(new).read(builds)
    with tempfile.TemporaryDirectory(prefix="bolt-upgrade12-", dir="/tmp") as directory:
        f = profile.Fixture(Path(directory), archive, ARCHIVE_SHA, binary, builds, previous, current)
        data = study.sessions(f, profile.roles(previous["checker"], current["checker"]))
        data["sandboxed"] = dict(forward=study.sandbox(f.old, f.new), rollback=study.sandbox(f.new, f.old))
        data["named_session"] = profile.named_chat(f.old, f.new)
        require(sha(f.old) == pins["alpha11_sha256"] and sha(f.new) == pins["alpha12_sha256"],
                "Executable changed")
    study.exact(inputs(builds), pins, "capture inputs")
    return report(pins, data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="operation", required=True)
    run = subs.add_parser("run", help="Check both binaries in disposable fixtures")
    run.add_argument("binary", type=Path, help="Pinned Linux x86-64 alpha.12 executable")
    run.add_argument("--archive", type=Path, default=ARCHIVE, help="Pinned alpha.11 app tarball")
    run.add_argument("--out", type=Path, required=True, help="New JSON report destination")
    replay = subs.add_parser("audit", help="Check evidence without running the apps")
    replay.add_argument("report", nargs="?", type=Path, default=REPORT)
    for command in (run, replay):
        command.add_argument("--builds", type=Path, default=BUILDS, help="Reviewed alpha.12 builds.jsonl")
    args = parser.parse_args()
    try:
        if args.operation == "run":
            require(not os.path.lexists(args.out), "Choose a new report destination")
            result = capture(args.binary, args.builds, args.archive)
            with args.out.open("x", encoding="utf-8") as output:
                print(json.dumps(result, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False), file=output)
            path = args.out
        else:
            path = args.report
        result = audit(path, args.builds)
        print(json.dumps(dict(command=args.operation, capture_sha256=result["capture_sha256"],
                              controller=result["alpha12_revision"], outcomes=len(result["outcomes"]),
                              exports=len(result["exports"]), sandboxed=len(result["sandboxed"]),
                              named_turns=len(result["named_session"]["turns"])), sort_keys=True))
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
