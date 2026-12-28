#!/usr/bin/env python3
"""Recheck the alpha.9 Linux observations from the trusted package root. Runs no experiments."""
import argparse
import json
from pathlib import Path
import re
import runpy
import sys

import analyze_carrier
import audit_addons
import audit_addons8
import audit_formal9
import audit_lanes
import audit_offline
import audit_tty9
import check_addon_repair
import check_alpha8
import check_alpha9 as release
import check_pricing9
import check_mcp_windows
import compare_recorded
import report_files9
import report_prompt9
import report_retention
from audit_offline import load, sha
from check_evidence import ROOT, require

LAB = release.LAB
INVENTORY = "45646e10b219bed50bab8ee769c235a77d072e177744e56df20a13bf091738a5"  # Reviewed read-only MCP inventory, including the server version.
UNIT = "2876afe96fc4bce6c6a53a7bd22e30372a27f49e2a1a6628802c9a015e3ae1e2"
PIN = "def2b19e12bbfd64ba44ff3d3379246362cb77ab556360fcf3230b2499d4a922"  # Covers the full named release corpus apart from prose and optional paced observations.


def user_session(meta, binary, prior):
    folder = LAB / "offline"
    journal = load(folder / "upgrade.json")
    claims = {
        "answered": "create old_export old_audit new_audit old_recover new_recover new_turn mixed_audit copy_audit",
        "verified": "repair old_claims fresh_validation",
        "stale": "new_review new_claims deny_export deny_regrade",
        "blocked": "deny_from deny_no_grant",
        "failed": "reject",
        "unresolved": "deny_torn_earlier",
    }
    outcomes = {case: status for status, cases in claims.items() for case in cases.split()}
    require(journal["patch_sha256"] == "532fc45c3294c4cf986a95ebc0094aeed481082f55ff20d30892c552d60cbd70",
            "Unexpected upgrade patch digest")
    release.exact(journal, dict(schema="bolt.cross-journal/1", alpha8_sha256=prior["sha256"],
                  alpha9_sha256=binary, alpha8_checker=prior["checker"], alpha9_checker=meta["checker"],
                  verified_claims_made_stale=6, original_journals_unchanged=True, checkout_unchanged=True,
                  original_grants_restored=0, effects_replayed=0, patch_sha256=journal["patch_sha256"],
                  outcomes=outcomes), "Unexpected upgrade evidence")
    cancel = load(folder / "cancel.json")
    host = {k: meta["host"][k] for k in ("bh_version", "bh_target", "host", "machine", "os_release")}
    release.exact(cancel, dict(schema="bolt.host-cancel/1", binary_sha256=binary,
                  driver_sha256=sha(ROOT / "scripts/check_host_cancel.py"), manifest_checked=False, **host,
                  signal="SIGINT", status="cancelled", recorded="cancelled", exit=130, effects_replayed=0,
                  grants_restored=0, completed_decisions=1, grouped_queries=3, calls=4,
                  scope="offline session, responsive output"), "Unexpected interrupted session")
    voucher = load(folder / "vouchers.json")
    release.exact(voucher, dict(schema="bolt.voucher-review/1", binary=binary, provider="session",
                  driver=sha(ROOT / "scripts/check_vouchers.py"),
                  extension=sha(ROOT / "examples/addons/vouchers.json"),
                  skill=sha(ROOT / "integrations/addons/review-pricing/SKILL.md"),
                  direct_cases=6, calls=8, counts=[1, 1, 1, 2], citations=3, checks=0, host_changes=False),
                  "Unexpected read-only voucher exercise")
    return dict(upgrade=journal, cancel=cancel, voucher=voucher)


def unit_result(path, tests):
    count = len(tests)
    plural = "s" if count != 1 else ""
    lines = release.read(path, limit=2048).decode("ascii").strip().splitlines()
    require(lines, "Missing checkpoint test output")
    match = re.fullmatch(r"test result: ok\. (\d+) passed; 0 failed; 0 ignored; 0 measured; "
                         r"(\d+) filtered out; finished in [0-9]+\.[0-9]+s", lines[-1])
    require(match and match.groups() == (str(count), str(176-count))
            and lines[:-1] == [f"running {count} test{plural}", *[f"test {t} ... ok" for t in tests], ""],
            "Expected all filtered checkpoint tests in " + path.name)
    return list(tests)


def runtime(meta):
    folder = LAB / "offline"
    require(load(folder / "login.json")["unit"] == UNIT, "Different checkpoint fixture executable")
    windows = {}
    for arch in ("windows-x86_64", "windows-arm64"):
        row = load(folder / f"mcp-{arch}.json")
        expected = dict(schema="bolt.windows-mcp-control/1", profile=arch, native=False,
                        carrier=check_mcp_windows.IMAGES[arch], executable_sha256=meta["targets"][arch]["sha256"],
                        script_sha256=check_mcp_windows.sha(check_mcp_windows.SCRIPT),
                        fixture_sha256=sha(ROOT / "integrations/addons/handbook.json"),
                        preview="matched", live_exchange=False,
                        blocked=["selected-probe", "selected-ask", "numeric-descriptor", "unselected-ask"])
        release.exact(row, expected, "Unexpected Wine MCP client control in " + arch)
        windows[arch] = row
    return dict(unit=UNIT, windows=windows,
                bedrock=unit_result(folder / "bedrock.txt", ("provider::bedrock::tests::converse_and_replay",)),
                guest=unit_result(folder / "guest-profiles.txt", (
                    "guest::profile::multi_file_profiles",
                    "guest::profile::stopped_launcher_cleanup_rechecks_each_invocation_and_engine")))


def carrier(binary):
    folder = LAB / "lanes"
    require(binary == analyze_carrier.RELEASES["alpha.9"], "Wrong Linux controller in guest accounting")
    observed = load(folder / "carrier.json")
    computed = analyze_carrier.analyze(folder, None, None, None, release="alpha.9")
    release.exact(observed, computed, "Guest timings differ from the task traces")
    return computed["control"]


def functional(binary):
    folder = LAB / "offline"
    offline = audit_offline.audit(folder)
    require(offline["binary"] == binary, "Different controller in simulation results")
    fixtures = audit_addons8.expected(binary, version=release.VERSION, inventory=INVENTORY)
    for name, expected in fixtures.items():
        release.exact(load(folder / name), expected, "Unexpected fixture record in " + name)
    repair = check_addon_repair.audit_report(folder / "repair.json", binary)
    checked = check_pricing9.audit(LAB / "pricing")
    cases = {k: dict(status=r["status"], passed=r["after"]["passed"], total=r["after"]["total"])
             for k, r in checked.items()}
    fix = repair["fix"]
    return dict(simulations=offline, lanes=audit_lanes.audit(LAB / "lanes"), carrier=carrier(binary),
                mcp=audit_addons.audit(LAB, binary, version=release.VERSION),
                addon_cases={name: len(report["cases"]) for name, report in fixtures.items()},
                checkout=dict(candidate=fix["candidate"], passed=fix["after"]["passed"],
                              review=fix["review"], replay=repair["check"]["status"],
                              patch=repair["patch_sha256"], cases=cases))


def instrumented(binary, pins):
    # These two Linux drivers expect their shared libraries beside the working root.
    previous = sys.path[:]
    try:
        cancel = runpy.run_path(str(ROOT / "experiments/terminal/paired-output/paired.py"))
        search = runpy.run_path(str(ROOT / "experiments/addons/grouped-search/bench_grouped.py"))
    finally:
        sys.path[:] = previous
    timing = cancel["audit"](LAB / "terminal/interrupt.jsonl")
    for key, label in (("control", "control"), ("candidate", "trial")):
        arm = pins[label]
        release.exact(timing["binaries"][key], dict(bytes=arm["bytes"], sha256=arm["sha256"]),
                      "Cancellation compared different executables")
        require(timing["checkers"][key] == arm["checker"], "Wrong cancellation checker")
    require(timing["pairs"] == 100 and all(timing[k]["candidate"]["wrong_exits"] == 0
            for k in ("warmup", "measured")), "Incomplete or inconsistent cancellation observations")
    groups = {}
    for shape in ("narrow", "wide"):
        row = search["report"](LAB / "tools" / (shape + ".jsonl"), binary, historical=True)
        require(row["shape"] == shape and row["pairs"] == 100, "Different grouped search workload")
        groups[shape] = row
    return dict(cancellation=timing, searches=groups, files=report_files9.replay(LAB / "files", pins),
                recovery=audit_tty9.replay(LAB / "terminal", pins),
                terminal=report_prompt9.replay(LAB / "terminal", pins))


def audit(path=None, *, capture=None, require_soak=False):
    require(Path.cwd().resolve() == ROOT and sys.platform == "linux",
            "Run from the trusted package root on Linux")
    require(PIN and check_alpha8.binding(LAB) == PIN, "Changed or incomplete alpha.9 release evidence")
    import compare_release9
    meta = release.audit(capture=capture)
    binary = meta["targets"][release.NATIVE]["sha256"]
    if path is not None:
        require(path.is_file() and not path.is_symlink()
                and path.stat().st_size == meta["targets"][release.NATIVE]["bytes"] and sha(path) == binary,
                "Expected the alpha.9 Linux x86-64 executable")
    pins = report_prompt9.releases()
    require(pins["trial"]["sha256"] == binary, "Prompt trials reference a different release")
    result = dict(schema="bolt.release-observations/1", observations=PIN, maintenance=meta,
                  supplied_binary_checked=path is not None, formal=audit_formal9.audit(),
                  sessions=user_session(meta, binary, pins["control"]), functional=functional(binary),
                  runtime=runtime(meta),
                  comparisons=compare_recorded.report(compare_release9).splitlines(),
                  measurements=instrumented(binary, pins), paced=None)
    path = LAB / "terminal/soak.jsonl"
    if path.exists() or path.is_symlink() or require_soak:
        require(path.is_file() and not path.is_symlink(), "Missing paced terminal observations")
        paced = report_retention.audit(path, report_retention.ALPHA9)
        require(paced["binary"] == binary and paced["final_guard"] is True and paced["capture_sha256"] == sha(path),
                "Wrong, changing or incomplete alpha.9 retention result")
        result["paced"] = paced
    require(check_alpha8.binding(LAB) == PIN, "Evidence changed during replay")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--require-soak", action="store_true")
    args = parser.parse_args()
    try:
        result = audit(args.binary, capture=args.capture, require_soak=args.require_soak)
        print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    except (OSError, ValueError, KeyError, TypeError, IndexError, RuntimeError, AssertionError) as err:
        parser.error("Release report withheld. " + str(err))
