#!/usr/bin/env python3
"""Pair the exact Bolt alpha.8 checkout fix, changing only its --task-launcher flag.
Run from the trusted source root. Only --run launches Bolt, the peers or any VM.
"""
import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import secrets
import shutil
from statistics import median
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path.cwd() / "scripts"))
import audit_lanes as events
import check_addon_repair as repair
import check_pricing8 as release
import compare_task_launchers as pairs
from check_addon_repair import addons, compact, digest, require, same, sha, snapshot
from compare import ROOT, environment

BINARY = release.BINARY
ARMS = pairs.ARMS
RIGHTS = ["read", "edit", "guest", "task_launcher", "export", "local",
          "skills", "code_mode", "extensions", "mcp"]
LABEL = "experimental · stopped read-only container retained across this task · fresh isolated guest per check"
KINDS = ("fix", "check")


def identity(count):
    files = [Path(__file__), *[Path(m.__file__) for m in (events, repair, addons, pairs, release)],
             addons.HANDBOOK, addons.SKILL, addons.PROFILE, addons.EXTENSION, release.REPAIR]
    return dict(schema="bolt.checkout-launcher/1", pairs=count, seed=pairs.SEED, binary=BINARY,
                rights=RIGHTS, scripts={p.name: sha(p) for p in files}, human_review_ms=None, inference=False)


def save(path, item):
    with path.open("xb") as f:
        f.write(compact(item) + b"\n")


def result(rows, intent, arm, expected, policy, reference):
    """Check the actual plan and launcher before applying the published four-test oracle."""
    r = rows[-1]["receipt"]
    held = arm == "per_task" and intent == "fix"
    require(arm in ARMS and intent in KINDS and rows[0]["task"] == r["task"]
            and rows[-1]["status"] == "verified" and rows[-1]["exit"] == 0
            and all(e["task"] == r["task"] for e in rows)
            and same(rows[0]["limits"], r["limits"])
            and r["limits"].get("task_launcher", False) is held
            and rows[0].get("launcher") == (LABEL if held else None), "Unexpected launcher selection")
    normalized = deepcopy(rows)
    if held:
        for event in (normalized[0], normalized[-1]["receipt"]):
            event["limits"].pop("task_launcher")
    repair.audit(normalized, intent, expected, policy)
    pairs.equivalent(r, reference[intent])
    return r


def verify_effects(r, trace, recovery, arm, seen):
    """Check every local/MCP effect, then apply the unchanged VM lifecycle verifier."""
    history = recovery[-1]["result"]
    records = history["events"]
    require(history["through"] == history["watermark"] == len(records)
            and [e["sequence"] for e in records] == list(range(1, len(records)+1))
            and history["revision"] == r["candidate"], "Partial recovery history")
    intents = [e for e in records if e["kind"] == "intent"]
    settled = [e for e in records if e["kind"] == "settled"]
    fix = r["intent"] == "fix"
    operations = ["guest", "local", "mcp", "local", "guest"] if fix else ["guest", "guest"]
    require([e["operation"] for e in intents] == operations and len(settled) == len(intents)
            and [e["revision"] for e in intents] == [r["base"]] * (len(operations) - 1) + [r["candidate"]],
            "Unexpected effect count, operation or revision")
    others = set()
    for action, ack in zip(intents, settled, strict=True):
        require(action["effect"] == ack["effect"] and action["revision"] == ack["revision"]
                and action["sequence"] + 1 == ack["sequence"], "Unsettled effect")
        if action["operation"] != "guest":
            others.add(action["effect"])
    for identifier in [r["task"], *[e["effect"] for e in records if e["kind"] in ("intent", "launcher")]]:
        require(re.fullmatch("[0-9a-f]{32}", identifier) and identifier not in seen, "Reused task or effect")
        seen.add(identifier)
    timings = [e["data"] for e in trace if e.get("operation") == "timing"]
    recorded = [s for s in timings if s["operation"] in ("local", "code")]
    require([s["operation"] for s in recorded] == (["local", "code", "local"] if fix else [])
            and [s["metrics"]["effect_id"] for s in recorded] == [action["effect"] for action in intents[1:-1]],
            "Unbound scripted peer or handbook call")
    guest_only = deepcopy(recovery)
    guest_only[-1]["result"]["events"] = [e for e in records if e.get("effect") not in others]
    pairs.check_trace(r, trace, guest_only, arm if fix else "per_check", [r["before"], r["after"]])


def verify(folder, arm, reference, seen):
    expected = repair.oracle(repair.inputs())
    summary = repair.load(folder / "summary.json")
    policy = summary["policy"]
    for intent in KINDS:
        rows = events.stream(folder, intent, summary[intent])
        r = result(rows, intent, arm, expected, policy, reference)
        trace = events.stream(folder, intent+"-explain", r["task"])
        recovery = events.stream(folder, intent+"-recover", None)
        verify_effects(r, trace, recovery, arm, seen)
        require(0 < r["elapsed_us"] <= summary[intent+"_us"], "Impossible wall time")
    require(same(summary["streams"], {path.name: sha(path) for path in folder.glob("*.jsonl")})
            and len(summary["streams"]) == 6, "Changed trial streams")
    require(summary["arm"] == arm and summary["reviewed"] is True and summary["checkout_unchanged"] is True
            and summary["export"] == reference["patch_sha256"] and summary["total_us"] >=
            summary["fix_us"] + summary["review_export_us"] + summary["check_us"]
            and summary["review_export_us"] > 0, "Wrong timing or export")
    return summary


def setup(parent):
    project = parent / "checkout"
    files = repair.inputs()
    for name, body in {**files, "acceptance.json": (repair.EXAMPLE / "acceptance.json").read_bytes()}.items():
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    policy = parent / "policy.json"
    # Both invocations use exactly the same permissions and immutable project.
    save(policy, dict(schema="bolt.policy/1", version=1, allow=RIGHTS, projects=[str(project)],
                      require_contract=True, seconds=repair.TIMEOUT, memory_mib=1024, max_decisions=2,
                      max_edits=1, expires_ms=int(time.time() * 1000) + 1_200_000))
    return (project, snapshot(project), repair.oracle(files), policy,
            digest("bolt.managed-policy/1", os.fsencode(policy), policy.read_bytes()))


def execute(binary, folder, root, arm, fixture, reference):
    project, initial, expected, policy, binding = fixture
    root.mkdir(mode=0o700)
    folder.mkdir(mode=0o700)
    state, delivery = root / "state", root / "delivery"
    key = secrets.token_bytes(32)
    hidden = [key.hex().encode(), addons.RULE.encode(), b"Identify which amount each discount applies to.",
              b"const rule = await tools.mcp(", compact({"topic": "shipping"})]
    env = dict(HOME=str(root), LANG="C.UTF-8", PATH="", TERM="dumb", BOLT_MANAGED_POLICY=str(policy))
    start = [binary, "--bare", "--json", "--state", state]
    scope = ["--base", project, "--file", repair.PRICING, "--read", repair.SHIPPING,
             "--test", repair.TEST, "--timeout", str(repair.TIMEOUT)]
    doctor = subprocess.run([*start, "doctor"], stdin=subprocess.DEVNULL, capture_output=True, env=env,
                            cwd=root, timeout=10)
    repair.engine.result(doctor.stdout, doctor.returncode, False)
    require(snapshot(project) == initial and sha(binary) == BINARY, "Changed controller or project")

    def invoke(*args):
        return addons.invoke([*start, *args], root, env, 0, hidden)

    launch = ["--task-launcher"] if arm == "per_task" else []
    before = environment()
    t0 = time.monotonic_ns()
    fix = repair.repair([*start, "fix", repair.GOAL, *scope, *launch], root, env, key, hidden, expected)
    t1 = time.monotonic_ns()
    fixed = result(fix, "fix", arm, expected, binding, reference)
    require(snapshot(project) == initial, "Fix changed the checkout")
    task = fixed["task"]
    journal = state / (task + ".bolt")
    require(journal.stat().st_size <= 4 * 1024 * 1024, "Oversized journal")
    original = journal.read_bytes()
    require(not any(secret in original for secret in hidden), "Private peer content reached the journal")
    t2 = time.monotonic_ns()
    review = invoke("review", task)
    export = invoke("export", task, "--out", delivery)
    require(review[-1]["receipt"] == fixed and export[-1]["result"]["verified"] is True, "Review drift")
    repair.bundle(str(delivery), fixed)
    patch = delivery / "change.patch"
    require(json.loads((delivery / "base.json").read_bytes()) == expected["manifest"]
            and patch.read_bytes() == expected["patch"] and snapshot(project) == initial
            and journal.read_bytes() == original, "Changed export, journal or source")
    t3 = time.monotonic_ns()
    check = repair.execute([*start, "check", *scope, "--patch", patch, "--expected-revision",
                            fixed["candidate"]], root, env, hidden)
    t4 = time.monotonic_ns()
    after = environment()
    checked = result(check, "check", arm, expected, binding, reference)
    require(task != checked["task"] and journal.read_bytes() == original and snapshot(project) == initial,
            "Recheck changed task or source")
    for intent, rows in (("fix", fix), ("check", check)):
        task_id = rows[-1]["receipt"]["task"]
        for label, stream in ((intent, rows), (intent+"-explain", invoke("explain", task_id)),
                              (intent+"-recover", invoke("recover", task_id))):
            with (folder / (label+".jsonl")).open("xb") as f:
                for row in stream:
                    f.write(json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()+b"\n")
    require(sha(binary) == BINARY and snapshot(project) == initial and journal.read_bytes() == original,
            "Driver inputs changed")
    save(folder / "summary.json", dict(streams={p.name: sha(p) for p in folder.glob("*.jsonl")},
          arm=arm, policy=binding, fix=task, check=checked["task"],
          reviewed=True, checkout_unchanged=True, export=sha(patch), before=before, after=after,
          fix_us=(t1-t0)//1000, review_export_us=(t3-t2)//1000, check_us=(t4-t3)//1000,
          total_us=(t4-t0)//1000))


def order(n):
    for i, _, arm in pairs.order(n, "repair"):
        yield i, arm


def run(binary, out, n, reference):
    require("BOLT_MANAGED_POLICY" not in os.environ and not out.is_relative_to(ROOT)
            and sha(binary) == BINARY, "Use this offline fixture outside the repository, under no managed policy")
    out.mkdir(mode=0o700, exist_ok=False)
    save(out / "study.json", identity(n))
    seen = set()
    groups = list(order(n))
    for cycle in range(n):
        directory = Path(tempfile.mkdtemp(prefix="checkout-pair-")).resolve()
        try:
            fixture = setup(directory)
            for _, arm in groups[2*cycle:2*cycle+2]:
                require(shutil.disk_usage(out).free >= 800_000_000, "Insufficient free disk space for this arm")
                folder = out / f"{cycle}-{arm}"
                print("Starting", folder.name, flush=True)
                execute(binary, folder, directory / arm, arm, fixture, reference)
                row = verify(folder, arm, reference, seen)
                print(f"Repair {row['fix_us']/1e6:.3f} s, through recheck {row['total_us']/1e6:.3f} s", flush=True)
        except BaseException:
            print("Preserve the incomplete trial and private state at", directory, file=sys.stderr)
            raise
        shutil.rmtree(directory)  # Only the fresh private fixture after both complete outcomes.
    save(out / "complete.json", dict(trials=2*n, pairs=n, identifiers=len(seen)))


def audit(out, reference):
    header = repair.load(out / "study.json")
    n = header["pairs"]
    require(type(n) is int and n in range(2, 101, 2) and same(header, identity(n)), "Changed experiment identity")
    seen, full = set(), {}
    require({p.name for p in out.iterdir()} == {"study.json", "complete.json",
                *(f"{i}-{arm}" for i, arm in order(n))}, "Incomplete or unexpected trial directories")
    for i, arm in order(n):
        full.setdefault(i, {})[arm] = verify(out / f"{i}-{arm}", arm, reference, seen)
    require(same(repair.load(out / "complete.json"), dict(trials=2*n, pairs=n, identifiers=len(seen)))
            and all(p[ARMS[0]]["policy"] == p[ARMS[1]]["policy"] for p in full.values()),
            "Missing completion or different managed policy")
    for name in ("fix_us", "review_export_us", "check_us", "total_us"):
        a, b = ([p[arm][name] for p in full.values()] for arm in ARMS)
        print(f"{name} median per check {median(a):,.0f}, per task {median(b):,.0f}, "
              f"median paired ratio {median(y/x for x,y in zip(a,b,strict=True)):.4f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    g = parser.add_mutually_exclusive_group(required=True)
    g.add_argument("--run", type=Path, metavar="BH")
    g.add_argument("--audit", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--pairs", type=int, metavar="2,4,...,100")
    args = parser.parse_args()
    if args.run and (not args.out or args.pairs not in range(2,101,2)):
        parser.error("A run requires a fresh --out directory and an even number of --pairs from 2 to 100")
    if args.audit and (args.out or args.pairs is not None):
        parser.error("Use --audit DIR alone")
    os.umask(0o077)
    reference = repair.audit_report(release.REPAIR, BINARY)
    if args.run:
        run(args.run.resolve(strict=True), args.out.resolve(), args.pairs, reference)
    audit((args.audit or args.out).resolve(strict=True), reference)


if __name__ == "__main__":
    main()

