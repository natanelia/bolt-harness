#!/usr/bin/env python3
"""Check the four alpha.7 offline reports without running an executable or contacting a peer.

These are summaries. They cannot authenticate an author, recover missing receipts
or establish entitlement, isolation or costs on a live service.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re

from audit_platforms import check_package
from check_evidence import ROOT, digest, require
from check_mcp_client import probe_result
from recorded_drivers import archived_map, historical_recorder

LAB = ROOT / "evidence/alpha7/offline"
PRICING = "shop/pricing.py"
INPUTS = ("examples/addons/source.json", "examples/checkout/" + PRICING,
          "integrations/addons/handbook.json", "integrations/addons/handbook.py",
          "integrations/addons/review-pricing/SKILL.md", "integrations/local/peer.py",
          "scripts/check_agent_addons.py")
LOCAL = ["non-inference probe", "bad secret", "missing secret", "memory denial", "missing local profile",
         "project profile denied", "model mismatch", "peer memory mismatch", "investigation", "private fix",
         "replay", "unauthenticated", "invalid-tag", "oversized", "torn", "cancel"]


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(128 * 1024):
            h.update(chunk)
    return h.hexdigest()


def load(path, lines=False):
    """Bound reports, reject duplicate fields and avoid printing untrusted contents."""
    def unique(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs), "Duplicate field in report")
        return obj

    with path.open("rb") as f:
        raw = f.read(65537)
    require(0 < len(raw) <= 65536, "Missing or oversized report")
    items = [json.loads(row, object_pairs_hook=unique) for row in (raw.splitlines() if lines else [raw])]
    require(all(isinstance(x, dict) for x in items), "Expected object records")
    return items if lines else items[0]


def binary_id(directory, binary):
    if binary is not None:
        identity = sha(binary)
    else:
        header, *rows = load(directory.parent / "platforms/builds.jsonl", lines=True)
        host, = [r for r in rows if r.get("label") == "linux-x86_64"]
        require(header.get("schema") == "bolt.build/1" and header.get("checkpoint") is True
                and host.get("target") == "x86_64-unknown-linux-musl"
                and type(host.get("exit")) is int and host["exit"] == 0, "Wrong host build")
        identity = host.get("sha256")
    if directory.resolve() == LAB:
        check_package(ROOT, identity, historical=True)
    require(isinstance(identity, str) and re.fullmatch("[0-9a-f]{64}", identity), "Missing binary digest")
    return identity


def login_cases():
    token, revoke = "/api/accounts/oauth/token", "/api/accounts/oauth/revoke"
    auth = [token, "/.well-known/jwks.json"]
    models, responses = "/v1/models", "/v1/responses"
    cases = {}

    def add(names, code, status=None, calls=(), browser=0, release=False, **more):
        for name in names.split():
            row = dict(exit=code, browser=browser, calls=list(calls), release=release, **more)
            if status:
                row["status"] = status
            cases[name] = row

    # Only the test harness can route synthetic replies. The release checks never contact the peer.
    add("status after_denial after_disconnect after_logout local_logout never_retry_revoke", 4, "provider", release=True)
    add("denied no_client", 4, browser=1, release=True)
    add("prompt_timeout", 3, release=True)
    add("timeout", 3, browser=1, release=True)
    add("prompt_cancel", 130, release=True)
    add("cancel", 130, browser=1, release=True)
    add("stored", 0, "answered", release=True)
    add("review", 0, "verified", release=True)
    add("reuse", 0)
    add("enable first return short short_again short_concurrent short_pending", 0, calls=auth, browser=1)
    add("catalog doctor", 0, "answered", [models])
    add("ask grouped single", 0, "answered", [responses] * 2)
    add("fix done no_details", 0, "verified", [responses])
    add("rotate", 0, "answered", [token, models])
    add("concurrent", 0, "answered", [token, models, models], processes=2)
    add("logout", 0, "answered", [revoke])
    add("moved tamper unlock_logout vault_locked", 2, "blocked")
    add("no_plan no_refresh_retry other retired", 4, "provider")
    add("wrong_client wrong_issuer", 4, browser=1)
    add("bad_issuer expired_identity identity_only other_audience wrong_account wrong_nonce wrong_signature",
        4, calls=auth, browser=1)
    add("ambiguous_catalog disconnected duplicate_models unsafe_catalog", 4, "provider", [models])
    add("ambiguous_401 busy limit redirect refusal unauthorized", 4, "provider", [responses])
    add("refresh_busy reused", 4, "provider", [token])
    add("stale", 5, "stale", [responses])
    add("manual_retire repeat_retire", 6, "unresolved")
    add("uncertain_refresh", 6, "unresolved", [token])
    add("uncertain_revoke", 6, "unresolved", [revoke])
    add("bad_final_id bad_reasoning bad_usage changed_final different_text duplicate lost missing_end "
        "premature_done repeated_item sequence_gap tool wrong_id", 6, "unresolved", [responses])
    return cases


def mcp_cases():
    discovery = ["initialize", "notifications/initialized", "tools/list"]
    call = discovery + ["tools/call"]
    cases = {}

    def add(names, code, methods=(), **extra):
        status = {0: "answered", 2: "blocked", 6: "unresolved"}[code]
        for name in names.split():
            cases[name] = dict(exit=code, status=status, methods=list(methods), **extra)

    add("missing no-history deny-probe deny-ask override", 2)
    add("probe granted", 0, discovery)
    add("revoked", 2, discovery[:1])
    add("direct code", 0, call, pending=0)
    add("review-direct", 0, pending=0)
    add("mismatch", 2, discovery, pending=0)
    add("twice", 2, call, pending=0)
    add("lost", 6, call, pending=1)
    add("review-lost", 6, pending=1)
    return cases


def references():
    """Rebuild the read-only revision of the selected file copied under umask 077."""
    body = (ROOT / "examples/checkout" / PRICING).read_bytes()
    content = digest("bolt.file/1", body)
    fid = digest("bolt.working/1", PRICING.encode(), b"file", (0o600).to_bytes(4, "big"), content.encode())
    manifest = dict(present=True, path=PRICING, bytes=len(body), mode=0o600, content=content, revision=fid)
    base = digest("bolt.project/1", json.dumps([[manifest, False]], separators=(",", ":")).encode())
    lines = body.splitlines(keepends=True)
    refs = []
    for number in (4, 7):
        start = sum(map(len, lines[:number - 1]))
        line = lines[number - 1]
        refs.append({"path": PRICING, "revision": base, "line": number, "from": start, "to": start + len(line),
                     "content": digest("bolt.span/1", line)})
    return refs


def expected(binary, unit):
    status = dict(login="signed_out", account="default", credential_owner="bolt", direct=True,
                  api_key_route=False, codex_cli=False, inference=False, mcp=False, entitlement="unknown",
                  plan_grant=False, protection=None, manage_usage="https://chatgpt.com/settings/usage")
    selected = dict(status="answered", exit=0, local_requests=2, mcp_requests=1, effects=["local", "mcp", "local"],
                    skill="review-pricing", extension="source.definition", code_calls_including_nested=5,
                    references=references(), reviewed=True, checkout_unchanged=True)
    denied = dict(status="blocked", exit=2, local_requests=1, mcp_requests=0, effects=["local"], references=[],
                  cli_grant_denied_before_dispatch=True, unselected_model_action_denied=True,
                  reviewed=True, checkout_unchanged=True)
    return {
        "login.json": dict(schema="bolt.direct-login/1", binary=binary, unit=unit, empty_path=True,
                           script=historical_recorder(ROOT / "scripts/check_login.py"),
                           peer=historical_recorder(ROOT / "tests/fixtures/chatgpt_server.py"),
                           live_login=False, external_network=False, real_inference=False,
                           local_status=status, cases=login_cases()),
        "local.json": dict(binary=binary, mode="fixture", checks=LOCAL),
        "mcp.json": dict(schema="bolt.mcp-client-fixture/1", binary=binary, driver=sha(ROOT / "scripts/check_mcp_client.py"),
                         inventory=probe_result()["inventory"], cases=mcp_cases(),
                         scope="Scripted session and offline Unix socketpair. No model or network service."),
        "agent-addons.json": dict(schema="bolt.agent-addons-fixture/1", binary=binary, provider="local",
                                  fixture=hashlib.sha256(b"bolt.local/1 deterministic fixture").hexdigest(),
                                  inputs=archived_map({k: sha(ROOT / k) for k in INPUTS}), cases=dict(selected=selected, no_grants=denied),
                                  scope="Synthetic local model decisions and bundled handbook only. No model inference."),
    }


def audit(directory=LAB, binary=None, unit=None):
    executable = binary_id(directory, binary)
    login = load(directory / "login.json")
    test = sha(unit) if unit else login.get("unit")
    require(isinstance(test, str) and re.fullmatch("[0-9a-f]{64}", test) and test != executable,
            "Missing separate login test identity")
    reports = expected(executable, test)
    for name, wanted in reports.items():
        actual = login if name == "login.json" else load(directory / name)
        # Compare the entire typed object. Extra fields can leak private data, and false is not zero.
        require(json.dumps(actual, sort_keys=True, allow_nan=False) == json.dumps(wanted, sort_keys=True),
                "Unexpected fields, identity or case outcomes in " + name)
    cases = login["cases"]
    release = sum(row["release"] for row in cases.values())
    return dict(binary=executable, unit_checked=unit is not None, login_release=release, login_test=len(cases) - release,
                local_checklist=len(LOCAL), mcp=len(reports["mcp.json"]["cases"]),
                agent_addons=len(reports["agent-addons.json"]["cases"]))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", nargs="?", type=Path, default=LAB)
    p.add_argument("--binary", type=Path, help="Hash a release executable in place of the sibling platform capture")
    p.add_argument("--unit", type=Path, help="Also hash the test executable used for the synthetic sign-in flow")
    args = p.parse_args()
    try:
        result = audit(args.directory, args.binary, args.unit)
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as error:
        p.error(str(error))
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
