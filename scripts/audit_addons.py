#!/usr/bin/env python3
"""Check host and MCP summaries offline. The standalone CLI targets alpha.7. No executable or peer is started.

The host report records a checklist only. Antigravity records registration
and removal only. These summaries cannot establish live model support.
"""
import argparse
import json
from pathlib import Path
import re

from audit_offline import binary_id, load, sha
from check_evidence import ROOT, require
from recorded_drivers import historical_recorder

LAB = ROOT / "evidence/alpha7"
VERSION = "5.0.0-alpha.7"
HOST = """doctor deny_redirected_browser deny_redirected_manual ask grouped_search
addon_preview addon_session deny_unselected_code reject_wrong_edit continue focused_repair
review export independent_check deny_traversal checkout_unchanged stale_review stale_export""".split()


def stops():
    """Review, recover and export each start fresh. Revocation blocks all three."""
    cancelled = dict(review=130, recover=0, export=2)
    unresolved = dict(review=6, recover=6, export=6)
    denied = dict(review=2, recover=2, export=2)

    def case(calls, code, status, settlement, restarts):
        return dict(tool_calls=calls, exit=code, status=status, pending=settlement is None,
                    settlement=settlement, restart_exits=restarts, restart_messages=0)

    return {
        "interrupt-before-call": case(0, 130, "cancelled", "Cancelled", cancelled),
        "interrupt-after-call": case(1, 6, "unresolved", None, unresolved),
        "code-interrupt-after-call": case(1, 6, "unresolved", None, unresolved),
        "kill-before-call": case(0, -9, None, None, unresolved),
        "kill-after-call": case(1, -9, None, None, unresolved),
        "revoke-before-call": case(0, 2, "blocked", "Blocked", denied),
        "revoke-after-call": case(1, 2, "blocked", "observed", denied),
        "revoke-lost-after-call": case(1, 6, "unresolved", None, denied),
    }


def quickstart(binary, *, version=VERSION):
    # Pin the reviewed client builds, including the Pi runtime and installed tree.
    common = dict(schema="bolt.mcp-quickstart/1", server_sha256=binary,
                  driver_sha256=historical_recorder(ROOT / "scripts/check_mcp_quickstart.py"),
                  demo_sha256=historical_recorder(ROOT / "integrations/mcp/checkout.py"),
                  pricing_sha256=sha(ROOT / "examples/checkout/shop/pricing.py"))
    fixture = dict(messages_sha256=historical_recorder(ROOT / "scripts/mcp_messages.py"),
                   peer_sha256=sha(ROOT / "scripts/read_task_peer.py"))
    inventory = ["bolt_discover", "bolt_finish", "bolt_inspect", "bolt_start"]
    answer = dict(outcome="answered", citation="shop/pricing.py:7", receipt_match=True)

    def messages(prefix):
        calls = [prefix + tool for tool in ("bolt_start", "bolt_inspect", "bolt_finish")]
        return dict(operation="offline Messages", requests=4, tools=calls, **answer)

    def client(arm, version, identity, *steps, **extras):
        checks = [dict(operation="mcp add", outcome="registered"), *steps,
                  dict(operation="mcp remove", outcome="removed")]
        return dict(arm=arm, version=version, sha256=identity, checks=checks, **common, **extras)

    return [
        dict(arm="bolt", version="bh " + version, sha256=binary,
             checks=[dict(operation="stdio", **answer)], **common),
        client("codex", "codex-cli 0.172.0-alpha.2",
               "b8c20a7af7f4608bd02dea61981fa42de10e49101ae19bfa9bff1ed6bc400ec0",
               dict(operation="mcp get --json", outcome="enabled"),
               dict(operation="app-server", tools=inventory, **answer)),
        client("agy", "1.6.4", "043f28fec0cb2dcf11e48e3789bef1c3588ed820a852bb0f02ddcd666132c9b9",
               dict(operation="mcp list", outcome="enabled")),
        client("claude", "2.1.358 (Claude Code)",
               "b4867406bbf4053e627d466a46dde08b509962e4f0cd240deefc08ed440617d5",
               dict(operation="mcp get", outcome="connected"), messages("mcp__bolt-demo__"), **fixture),
        client("pi", "1.12.0", "e79626f2dd6f94aa45d30f3fa63cd84319a6eefcd150b353cfaf274366926774",
               dict(operation="mcp list --json", outcome="connected", tools=inventory),
               messages("mcp__bolt_demo__"), node="v24.22.3",
               node_sha256="acbe4b8d9153b841ed0697cbfc4f93e767386620edb745ab9358306c0a6f31aa",
               tree_sha256="9558eccd76b8e0c3350106fe133a0b0e73afb88aefa8201490165d25ec90a9db", **fixture),
    ]


def expected(binary, *, version=VERSION):
    return {
        "offline/host.json": dict(schema="bolt.host-check/1", binary_sha256=binary, bh_version=version,
                                  bh_target="linux-x86_64", host="Linux", machine="x86_64", os_release="6.18.64",
                                  passed=HOST, scope="local CLI and text contracts only", inference=False, guest=False),
        "offline/stop.json": dict(schema="bolt.mcp-stop/1", binary=binary, cases=stops(),
                                  driver=sha(ROOT / "scripts/check_mcp_stop.py"),
                                  fixture=sha(ROOT / "scripts/check_mcp_client.py"),
                                  scope="Scripted session and local Unix socketpairs. No model or network service."),
        "cli/mcp.jsonl": quickstart(binary, version=version),
    }


def audit(root, sha256, *, version=VERSION):
    require(isinstance(sha256, str) and re.fullmatch("[0-9a-f]{64}", sha256), "Missing release digest")
    reports = expected(sha256, version=version)
    for name, wanted in reports.items():
        path = root / name
        require(path.is_file() and not path.is_symlink(), "Missing or linked " + name)
        actual = load(path, lines=name.endswith(".jsonl"))
        # Strictly distinguish false from zero and reject unexpected fields, including private data.
        require(json.dumps(actual, sort_keys=True, allow_nan=False) == json.dumps(wanted, sort_keys=True),
                "Unexpected identity, fields or outcomes in " + name)
    cases = reports["offline/stop.json"]["cases"]
    clients = reports["cli/mcp.jsonl"]
    answered = [r["arm"] for r in clients if any(c.get("receipt_match") for c in r["checks"])]
    return dict(binary=sha256, host_checklist=len(HOST), stops=len(cases),
                restarts=sum(len(row["restart_exits"]) for row in cases.values()),
                answered=answered, registration_only=[r["arm"] for r in clients if r["arm"] not in answered])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", type=Path, default=LAB)
    parser.add_argument("--binary", type=Path, help="Hash a release executable in place of the platform capture")
    args = parser.parse_args()
    try:
        result = audit(args.root, binary_id(args.root / "offline", args.binary))
    except (OSError, ValueError, TypeError, KeyError, RecursionError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, sort_keys=True))
