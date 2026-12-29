#!/usr/bin/env python3
"""Prove a complete offline checkout repair on Linux x86-64.

    python3 -EsB scripts/check_addon_repair.py /path/to/bh [--out report.json]
    python3 -EsB scripts/check_addon_repair.py --audit evidence/alpha7/offline/repair.json

Requires a trusted checkpoint build, rootless Docker and the pinned local
image. Only the bundled Python tests execute project code, inside fresh VMs.
The local peer makes two scripted decisions. No model weights or account.
Audit checks stored receipts and fixture bytes without starting Bolt, a
guest or a peer. It cannot authenticate the author or replay a human review.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import tempfile
import threading
import time

import archived10
import check_release11 as alpha11
import check_release12 as alpha12
import audit_platforms as platforms
import audit_platforms8 as alpha8
import bench_engine_probe as engine
import check_agent_addons as addons
from audit_lanes import INVENTORY, matches, same
from audit_offline import LAB, binary_id, load, sha
from check_agent_addons import EXAMPLE, PRICING, compact, peer
from check_evidence import ROOT, bundle, digest, require
from check_package_examples import snapshot
from compare import terminal
from measure_cli import change
from package import check_fingerprint

GOAL = "Apply vouchers only to merchandise. Preserve delivery fees and the free shipping threshold."
TEST = "tests/test_checkout.py"
SHIPPING = "shop/shipping.py"
OLD = "max(0, merchandise + delivery_fee(merchandise) - voucher_cents)"
NEW = "max(0, merchandise - voucher_cents) + delivery_fee(merchandise)"
NAMES = ["tests.test_checkout.Checkout.test_" + name for name in (
    "discount_below_subtotal", "empty_cart", "free_shipping_uses_original_subtotal",
    "voucher_cannot_pay_shipping")]
TIMEOUT = 180
SCOPE = "Scripted local peer, bundled handbook, frozen in-process unittest evidence in fresh guests."


def inputs():
    return {p: (EXAMPLE / p).read_bytes() for p in (PRICING, SHIPPING, TEST)}


def expected_grade(baseline, revision, contract):
    """Reconstruct all four frozen outcomes without importing checkout code."""
    tests = [dict(name=name, state="pass") for name in NAMES]
    if baseline:
        # The adapter reports observed outcomes as JSON objects with sorted keys.
        tests[-1] = dict(detail="0 != 550", line=9, name=NAMES[-1], state="assertion")
    row = dict(id=0, kind="return", value=tests, after=[TEST])
    observed = digest("bolt.observations/1", compact(dict(error=None, line=None, rows=[row])))
    example = dict(name=NAMES[-1], path=TEST, line=9, before="assertion", expected="pass",
                   actual=tests[-1]["state"], diagnostic=tests[-1].get("detail"),
                   inventory=digest("bolt.tests/1", compact(NAMES)))
    # On the base, "passed" counts matches to the expected failure and three passes.
    return dict(baseline=baseline, revision=revision, contract=contract,
                check="Python unittest · in-process evidence · frozen inventory",
                observed_digest=observed, total=4, passed=4, failures=[], skips=0, example=example)


def revision(files):
    manifest = []
    for path, body in sorted(files.items()):
        content = digest("bolt.file/1", body)
        identity = digest("bolt.working/1", path.encode(), b"file", (0o600).to_bytes(4, "big"), content.encode())
        manifest.append(dict(present=True, path=path, bytes=len(body), mode=0o600, content=content, revision=identity))
    nodes = [[item, item["path"] == PRICING] for item in manifest]
    return digest("bolt.project/1", compact(nodes)), manifest


def oracle(files):
    source = files[PRICING]
    lines = source.splitlines(True)
    require(source.count(OLD.encode()) == 1 and all(
        line <= len(lines) and lines[line - 1] == body for line, body in addons.SPANS.values()),
        "Unexpected checkout formula or definition")
    corrected = source.replace(OLD.encode(), NEW.encode())
    patch = "".join(difflib.unified_diff(source.decode().splitlines(True), corrected.decode().splitlines(True),
                                        "a/" + PRICING, "b/" + PRICING)).encode()
    base, manifest = revision(files)
    candidate, _ = revision({**files, PRICING: corrected})
    scope = [dict(path=p, bytes=len(files[p]), editable=p == PRICING, create=False) for p in sorted(files)]
    return dict(base=base, candidate=candidate, scope=scope, patch=patch, manifest=manifest,
                test=digest("bolt.test-file/1", TEST.encode(), files[TEST]))


def decide(request, turn, expected):
    """Require the reproduced assertion, skill and current tool evidence before editing."""
    prompt = request["prompt"]
    ctx = peer.strict_object(prompt.removesuffix("\n").rsplit("\n", 1)[-1])
    checks = ctx["checks"]
    base = checks["baseline"]
    require(ctx["mode"] == "fix" and ctx["goal"] == GOAL and same(ctx["files"], expected["scope"])
            and ctx["base"] == "r0" and ctx["remaining_edits"] == 1 and ctx["remaining_decisions"] == 2 - turn
            and checks["required"]["entry"] == TEST and checks["candidate"] is None
            and same(base, expected_grade(True, expected["base"], base["contract"])),
            "Missing protected baseline, wrong edit authority or wrong budget")
    doc, = ctx["skills"]["documents"]
    catalog = ctx["addons"]
    tool, = catalog["extension"]["tools"]
    require(doc["name"] == "review-pricing" and doc["body"] == addons.SKILL.read_text().split("\n---\n", 1)[1]
            and catalog["code"]["op"] == "run" and tool["name"] == "source.definition"
            and catalog["mcp"]["alias"] == "handbook" and catalog["mcp"]["available"] is (turn == 0),
            "Missing selected add-on or incorrect MCP grant")
    if turn == 0:
        require(not ctx["recent"] and addons.RULE not in prompt and OLD not in prompt, "Unexpected prior observation")
        return addons.RUN
    observation, = ctx["recent"]
    result = observation["result"]
    value = result["value"]
    require(observation["op"] == "run" and result["advisory"] is True and result["tool"] == "code"
            and result["calls"] == 5 and value["rule"] == addons.RULE, "Wrong composed evidence")
    for label, (line, body) in addons.SPANS.items():
        item = value[label]
        require(item["path"] == PRICING and item["start"] == item["end"] == line and item["text"].encode() == body
                and item["base"] == "r0" and item["editable"] is True, "Missing current editable span")
    require(value["defn"]["span"] != value["formula"]["span"], "Collapsed definition and edit spans")
    return change(ctx["base"], value["formula"]["span"], OLD, NEW)


def execute(command, root, env, hidden):
    """A guest task has a longer deadline than a local review or export."""
    fds = (int(env["BOLT_MCP_FD"]),) if "BOLT_MCP_FD" in env else ()
    process = subprocess.run(command, stdin=subprocess.DEVNULL, pass_fds=fds, cwd=root, env=env,
                             capture_output=True, timeout=TIMEOUT + 60)
    require(not process.stderr and len(process.stdout) <= 1024 * 1024
            and not any(word in process.stdout for word in hidden), "Unexpected or private task output")
    rows = terminal(process.stdout)
    end = rows[-1]
    require(process.returncode == end["exit"] == 0 and end["status"] == "verified",
            f"Guest task ended {end['status']} (exit {process.returncode}). Check bh --bare doctor --live.")
    return rows


def repair(command, root, env, key, hidden, expected):
    profile, path = root / "profile.json", root / "peer.sock"
    config = dict(schema="bolt.local/1", model_sha256=peer.FIXTURE, socket=str(path), memory_mib=128)
    profile.write_bytes(compact(config))
    stop = threading.Event()
    turns = []

    expected["exchanges"] = []

    def respond(request, _checkpoint):
        action = decide(request, len(turns), expected)
        turns.append(action["op"])
        answer = dict(action=action, input_tokens=0, output_tokens=0)
        # Measure the UTF-8 prompt, compact Rust request and the actual
        # Python reply serialization. Only the three counts survive.
        expected["exchanges"].append(dict(prompt=len(request["prompt"].encode()),
                                          request=len(compact(request)),
                                          response=len(json.dumps(answer, separators=(",", ":")).encode())))
        return answer

    def serve():
        while len(turns) < 2 and not stop.is_set():
            try:
                conn, _ = listener.accept()
            except TimeoutError:
                continue
            with conn:
                peer.handle(conn, config, key, respond)

    args = [*command, "--provider", "local", "--local-profile", profile, "--max-decisions", "2",
            "--max-edits", "1", "--skill", addons.SKILL, "--extension", addons.EXTENSION,
            "--code-mode", "--mcp-server", addons.PROFILE]
    with socket.socket(socket.AF_UNIX) as listener, addons.handbook(True, env, root) as fd:
        listener.bind(str(path))
        listener.listen(1)
        listener.settimeout(0.25)  # Stop promptly if the baseline never reaches a model decision.
        with ThreadPoolExecutor(max_workers=1) as worker:
            future = worker.submit(serve)
            try:
                rows = execute(args, root, dict(env, **fd, BOLT_LOCAL_SECRET=key.hex()), hidden)
            finally:
                stop.set()
                future.result()
    require(turns == ["run", "change"], "Missing authenticated decisions")
    return rows


def wire_usage(exchanges):
    require(isinstance(exchanges, list) and len(exchanges) == 2 and all(
        isinstance(row, dict) and set(row) == {"prompt", "request", "response"}
        and all(type(n) is int for n in row.values())
        and 0 < row["prompt"] < row["request"] <= 1024 * 1024
        and 0 < row["response"] <= 65536 for row in exchanges), "Incomplete local exchange sizes")
    return dict(
        cache=dict(coverage=0.0, covered_cached_tokens=None, covered_input_tokens=None,
                   eligible_hit_rate=None, observed_hit_rate=None, observed_share=None,
                   positive_reads=None, reporting_turns=0),
        transport=dict(projection_bytes=sum(t["prompt"] for t in exchanges),
                       request_body_bytes=sum(t["request"] for t in exchanges), request_bodies=len(exchanges),
                       response_bytes_observed=sum(t["response"] for t in exchanges),
                       scope="serialized bodies on measured attempts, excludes headers and framing"))


def audit_receipt(receipt, intent, expected, policy):
    fix = intent == "fix"
    checker = receipt["checker"]
    contract = digest("bolt.contract/1", compact([expected["test"], checker, dict(kind="suite", entry=TEST)]))
    limits = dict(bare=True, seconds=TIMEOUT, max_changes=1, max_model_calls=2, max_guest_runs=2,
                  memory_mib=1024, policy_id=policy, paid_api_limit_microusd=0)
    require(re.fullmatch("[0-9a-f]{32}", receipt["task"]) and re.fullmatch("[0-9a-f]{64}", policy)
            and matches(receipt, schema="bolt.receipt/1", status="verified", exit=0, intent=intent,
                        provider="local" if fix else "none", reasons=[], unresolved_effects=[], host_changes=False,
                        parent=None, recipe=None, policy="bolt.explicit-scope/1", limits=limits, inventory=INVENTORY,
                        runner=engine.IMAGE, guest_profile="linux-amd64/qemu-checkpoint/1", contract=contract,
                        scope=expected["scope"], base=expected["base"], candidate=expected["candidate"],
                        patch_bytes=len(expected["patch"]), answer="", references=[], review="pending",
                        patch_digest=digest("bolt.patch/1", compact(expected["patch"].decode()))),
            "Changed authority, contract, revision, runner or patch")
    turns = 2 if fix else 0
    usage = dict(edits=1, guest_attempts=2, checks=2, decisions=turns, reported_turns=turns, api_key_calls=0,
                 chatgpt_requests=0, codex_invocations=0, invalid_actions=0, repeated_reads=0,
                 input_tokens=0, output_tokens=0, billed_microusd=None if fix else 0,
                 cached_input_tokens=None if fix else 0)
    if fix:
        coverage = dict(attempts=2, reported=2, complete=True, source="local peer", scope="reported turns only",
                        cache_reports=0, reasoning_reports=0, effective_cached_share=None, eligible_hit_rate=None)
        usage.update(local_requests=2, mcp_requests=1, new_input_tokens=None, non_reasoning_output_tokens=None,
                     reasoning_tokens=None, token_coverage=coverage)
        if "exchanges" in expected:
            usage.update(wire_usage(expected["exchanges"]))
        endpoint = receipt["local"]["endpoint"]
        require(re.fullmatch("[0-9a-f]{64}", endpoint)
                and matches(receipt, addons=addons.bindings(), local=dict(
                    endpoint=endpoint, fixture=True, model=peer.FIXTURE, memory_mib=128)), "Unexpected local route")
    else:
        require("local" not in receipt and "addons" not in receipt, "Recheck obtained a peer or add-on")
    # The lookup and both r0 reads are superseded by the edit, never by another model turn.
    observations = 3 if fix else 0
    require(same(receipt["usage"], usage)
            and matches(receipt["obligations"], current=0, observations=observations, stale=observations),
            "Unexpected provider, add-on, guest or edit count")
    require(matches(receipt, before=expected_grade(True, expected["base"], contract),
                    after=expected_grade(False, expected["candidate"], contract)),
            "Wrong failure identity, inventory or regression outcome")
    path, elapsed = receipt["critical_path"], receipt["elapsed_us"]
    stages = [path[k] for k in ("model_request_us", "guest_stages_us", "controller_us", "client_wait_us")]
    require(0 < receipt["first_eligible_us"] <= elapsed <= TIMEOUT * 1000000
            and matches(path, elapsed_us=elapsed, failed_operations=0,
                        post_eligible_us=elapsed - receipt["first_eligible_us"])
            and all(type(n) is int and n >= 0 for n in stages) and sum(stages) == path["dependent_work_us"]
            and path["outside_path_us"] >= 0
            and path["dependent_work_us"] + path["outside_path_us"] == elapsed
            and path["guest_host_intervals"]["samples"] == 2 and path["included_in_model"]["samples"] == turns
            and (path["model_request_us"] > 0 if fix else path["model_request_us"] == 0)
            and 0 < path["guest_stages_us"] <= path["dependent_work_us"], "Inconsistent evidence timing")


def audit(rows, intent, expected, policy):
    plan, receipt = rows[0], rows[-1]["receipt"]
    audit_receipt(receipt, intent, expected, policy)
    require(matches(plan, event="plan", task=receipt["task"], intent=intent, base=receipt["base"],
                    checker=receipt["checker"], selection=receipt["scope"])
            and plan["contract"]["id"] == receipt["contract"] and same(plan.get("addons"), receipt.get("addons"))
            and (intent != "fix" or same(receipt["local"], dict(plan["local"], fixture=True))),
            "Plan differs from the delivered receipt")
    grades = [e["data"] for e in rows if e.get("operation") == "evidence"]
    require(same(grades, [receipt["before"], receipt["after"]]), "Missing or reordered evidence")
    return receipt


def audit_report(path: Path, sha256: str):
    """Validate a bounded pair of public receipts against a separately supplied build identity."""
    require(path.is_file() and not path.is_symlink(), "Missing or linked report")
    report = load(path)
    expected = oracle(inputs())
    header = {k: v for k, v in report.items() if k not in ("fix", "check")}
    schema = header.get("schema")
    if schema == "bolt.addon-repair/2":
        expected["exchanges"] = header.pop("exchanges", None)
        wire_usage(expected["exchanges"])
    else:
        require(schema == "bolt.addon-repair/1", "Unexpected checkout protocol")
    require(isinstance(sha256, str) and re.fullmatch("[0-9a-f]{64}", sha256)
            and same(header, dict(schema=schema, binary=sha256, fixture=peer.FIXTURE,
                                  scope=SCOPE, inference=False, checkout_unchanged=True, reviewed=True,
                                  patch_sha256=hashlib.sha256(expected["patch"]).hexdigest())),
            "Wrong binary, checkout, patch or review result")
    try:
        json.dumps(report, allow_nan=False)
        fixed, checked = report["fix"], report["check"]
        require(fixed["task"] != checked["task"] and fixed["checker"] == checked["checker"],
                "Reused task or different checker")
        policy = fixed["limits"]["policy_id"]
        audit_receipt(fixed, "fix", expected, policy)
        audit_receipt(checked, "check", expected, policy)
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError("Malformed repair report") from error
    # Rebuild the checker identity only after the inexpensive receipt checks.
    if path.resolve() == LAB / "repair.json":
        platforms.check_package(ROOT, sha256, historical=True)
        source = platforms.source_inputs()
    elif path.resolve() == alpha8.LAB / "offline/repair.json":
        source = alpha8.receipt_inputs(sha256)
    elif path.resolve() == ROOT / "evidence/alpha9/offline/repair.json":
        from check_alpha9 import receipt_inputs
        source = receipt_inputs(sha256)
    elif sha256 == archived10.LINUX:
        from check_release10 import receipt_inputs
        source = receipt_inputs(sha256)
    elif sha256 == alpha11.EXECUTABLE:
        source = alpha11.input_files()
    elif sha256 == alpha12.EXECUTABLE:
        source = alpha12.input_files()
    else:
        source = platforms.current_inputs(ROOT)
    _, checker = check_fingerprint(source, engine.IMAGE, True)
    require(fixed["checker"] == checker, "Checker differs from source and guest profile")
    return report


def exercise(binary, root):
    project, policy, state = root / "checkout", root / "policy.json", root / "state"
    files = inputs()
    for name, body in {**files, "acceptance.json": (EXAMPLE / "acceptance.json").read_bytes()}.items():
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    initial, expected = snapshot(project), oracle(files)
    key = secrets.token_bytes(32)
    hidden = [key.hex().encode(), addons.RULE.encode(), b"Identify which amount each discount applies to.",
              b"const rule = await tools.mcp(", compact({"topic": "shipping"})]
    rights = ["read", "edit", "guest", "export", "local", "skills", "code_mode", "extensions", "mcp"]
    policy.write_bytes(compact(dict(schema="bolt.policy/1", version=1, allow=rights, projects=[str(project)],
                                    require_contract=True, seconds=TIMEOUT, memory_mib=1024, max_decisions=2,
                                    max_edits=1, expires_ms=int(time.time() * 1000) + 600000)))
    policy_id = digest("bolt.managed-policy/1", os.fsencode(policy), policy.read_bytes())
    env = dict(HOME=str(root), LANG="C.UTF-8", PATH="", TERM="dumb", BOLT_MANAGED_POLICY=str(policy))
    start = [binary, "--bare", "--json", "--state", state]
    scope = ["--base", project, "--file", PRICING, "--read", SHIPPING, "--test", TEST, "--timeout", str(TIMEOUT)]
    doctor = subprocess.run([*start, "doctor"], stdin=subprocess.DEVNULL, capture_output=True, env=env,
                            cwd=root, timeout=10)
    engine.result(doctor.stdout, doctor.returncode, False)
    rows = repair([*start, "fix", GOAL, *scope], root, env, key, hidden, expected)
    fixed = audit(rows, "fix", expected, policy_id)
    require(snapshot(project) == initial, "Fix changed the checkout")
    print("bh fix     Reproduced 0 != 550. One private edit. All four tests passed.", flush=True)
    # Review and export run with both peers closed and no local secret or descriptor.
    task = fixed["task"]
    journal = state / (task + ".bolt")
    require(journal.stat().st_size <= 4 * 1024 * 1024, "Unexpected task journal size")
    original = journal.read_bytes()
    require(not any(word in original for word in hidden), "Private peer content reached the journal")
    review = addons.invoke([*start, "review", task], root, env, 0, hidden)
    delivery = root / "delivery"
    export = addons.invoke([*start, "export", task, "--out", delivery], root, env, 0, hidden)
    require(review[-1]["receipt"] == fixed and export[-1]["result"]["verified"] is True
            and journal.read_bytes() == original and snapshot(project) == initial, "Review or export changed the task")
    bundle(str(delivery), fixed)
    patch = delivery / "change.patch"
    require(json.loads((delivery / "base.json").read_bytes()) == expected["manifest"]
            and patch.read_bytes() == expected["patch"], "Export differs from the single-expression correction")
    rows = execute([*start, "check", *scope, "--patch", patch, "--expected-revision", fixed["candidate"]],
                   root, env, hidden)
    checked = audit(rows, "check", expected, policy_id)
    require(fixed["task"] != checked["task"] and all(fixed[k] == checked[k] for k in (
        "base", "candidate", "patch_digest", "runner", "checker", "contract", "before", "after"))
        and journal.read_bytes() == original and snapshot(project) == initial, "Replay differs from the private repair")
    print("bh check   Rechecked the exported patch without a model. Same evidence. Checkout unchanged.")
    return dict(schema="bolt.addon-repair/2", binary=sha(binary), fixture=peer.FIXTURE, scope=SCOPE,
                exchanges=expected["exchanges"],
                inference=False, checkout_unchanged=True, reviewed=True, patch_sha256=sha(patch),
                fix=fixed, check=checked)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?")
    parser.add_argument("--out", type=Path, help="Optional new JSON report")
    parser.add_argument("--audit", type=Path, help="Audit a saved report offline")
    parser.add_argument("--sha256", help="Expected executable SHA-256 instead of the sibling platform build record")
    args = parser.parse_args()
    if args.audit:
        if args.binary or args.out:
            parser.error("--audit reads a saved report only")
        try:
            identity = args.sha256 if args.sha256 is not None else binary_id(args.audit.parent, None)
            audit_report(args.audit, identity)
        except (OSError, ValueError, TypeError, KeyError, RecursionError) as error:
            parser.error(str(error))
        print("Both receipts match the checkout, four frozen tests and exact patch. Offline audit only.")
        return
    if not args.binary or args.sha256:
        parser.error("Supply a trusted bh binary or use --audit")
    if args.out and (args.out.exists() or args.out.is_symlink()):
        parser.error("--out requires a new report path")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="bolt-addon-repair-") as tmp:
        root = Path(tmp).resolve()
        try:
            report = exercise(args.binary.resolve(strict=True), root)
        except BaseException:
            if (root / "state").exists():
                hold = Path(tempfile.mkdtemp(prefix="bolt-addon-investigate-", dir=root.parent)) / "state"
                (root / "state").rename(hold)
                print(f"Private state retained at {hold}", flush=True)
            raise
    if args.out:
        with args.out.open("x") as dst:
            json.dump(report, dst, indent=2, sort_keys=True)
            dst.write("\n")


if __name__ == "__main__":
    main()
