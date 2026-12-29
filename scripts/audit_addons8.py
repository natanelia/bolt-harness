#!/usr/bin/env python3
"""Check alpha.8 Linux add-on reports offline. No executable or peer is launched.

These local receipts establish consistency only. They cannot authenticate a
publisher, show real provider usage or authorize a future connection.
"""
import argparse
from recorded_drivers import historical_recorder
import json
from pathlib import Path
import stat

import audit_offline as offline
import audit_platforms8 as platforms
from check_evidence import ROOT, digest, require

LAB = ROOT / "evidence/alpha8/offline"
PROFILE = "integrations/addons/handbook.json"
PAIR = "scripts/check_mcp_pair.py"
PROBE = ("scripts/check_mcp_profile.py", "scripts/check_mcp_client.py",
         PROFILE, "integrations/addons/handbook.py")
# Pin the ten reviewed inputs as a set, including the three report drivers.
FIXTURES = "260855033d47896b55af771d51db9dfa9a7cc15e98ae7aa046ba9b88be2295e5"
INVENTORY = "5bdf25c13b1c3cfab33148cf80d03bddd8c8b44b81752ebbe8243b9ee8008965"


def compact(obj):
    return json.dumps(obj, separators=(",", ":"), sort_keys=True, allow_nan=False).encode()


def profile(binary, inputs):
    path = ROOT / PROFILE
    rule = offline.load(path)
    binding = {k: rule[k] for k in ("name", "principal", "inventory", "tool")}
    binding.update(id=digest("bolt.mcp.selection/1", path.read_bytes()),
                   arguments_id=digest("bolt.mcp.arguments/1", compact(rule["arguments"])))
    methods = ["initialize", "notifications/initialized", "tools/list", "tools/call"]
    cases = {}
    for names, code, frames in (
        ("offline", 0, 0),
        ("absent-profile no-connection no-history not-read-only denied", 2, 0),
        ("revoked", 2, 1),
        ("matched granted restored", 0, 3),
        ("mismatch unlisted task-mismatch", 2, 3),
        ("task-direct", 0, 4),
    ):
        for name in names.split():
            cases[name] = dict(status="blocked" if code else "answered", exit=code, methods=methods[:frames])
    return dict(schema="bolt.mcp-profile-fixture/1", platform="linux", binary=binary, cases=cases,
                inputs={Path(k).name: inputs[k] for k in PROBE}, handbook=binding)


def pair(binary, driver, *, inventory=INVENTORY, version=platforms.VERSION):
    def selection(pin):
        args = dict(goal="Where is the delivery fee?", mode="ask", focus="fees.py:1")
        data = dict(schema="bolt.mcp/1", name="fees", principal="developer", inventory=pin,
                    tool="bolt_start", arguments=args, description="Look up the delivery fee.", read_only=True)
        return digest("bolt.mcp.selection/1", compact(data))

    def receipt(status, requests, *citations):
        return dict(status=status, mcp_requests=requests, citations=list(citations),
                    host_changes=False, unresolved=0)

    # Both client paths attempted an MCP exchange. Only the selected path
    # obtained a preview. Its service was cancelled and cannot supply a citation.
    wrong = ("0" if inventory[0] != "0" else "1") + inventory[1:]
    mismatch = dict(exit=2, client=receipt("blocked", 1), service=None,
                    selection=selection(wrong), preview_calls=0)
    local = digest("bolt.span/1", b"subtotal_cents = 2400\n")
    selected = dict(exit=0, client=receipt("answered", 1, local), service=receipt("cancelled", 0),
                    selection=selection(inventory), preview_calls=1)
    return dict(schema="bolt.mcp-pair-fixture/1", platform="linux", binary=binary, driver=driver,
                inventory=inventory, protocol="2025-11-25", version=version,
                tools=["bolt_start", "bolt_inspect", "bolt_discover", "bolt_finish"],
                projects_unchanged=True, cases=dict(mismatch=mismatch, selected=selected))


def expected(binary, *, inventory=INVENTORY, version=platforms.VERSION):
    # The agent fixture is unchanged. Reuse its independent source and receipt oracle.
    agent = offline.expected(binary, None)["agent-addons.json"]
    inputs = {**agent["inputs"], **{k: historical_recorder(ROOT / k) if k.endswith("handbook.py") else offline.sha(ROOT / k) for k in (*PROBE, PAIR)}}
    require(digest("bolt.addon-fixture/1", compact(inputs)) == FIXTURES, "Changed alpha.8 fixtures")
    return {"agent-addons.json": agent, "profile.json": profile(binary, inputs),
            "pair.json": pair(binary, inputs[PAIR], inventory=inventory, version=version)}


def audit(directory=LAB, binary=None):
    _, builds = platforms.audit()
    identity = builds["linux-x86_64"]["sha256"]
    require(binary is None or offline.sha(binary) == identity, "Expected the alpha.8 Linux release")
    reports = expected(identity)
    for name, wanted in reports.items():
        path = directory / name
        require(stat.S_ISREG(path.lstat().st_mode), "Expected a regular report")
        # Compare exact typed records, including all fields and effect order.
        require(compact(offline.load(path)) == compact(wanted), "Unexpected identity or observations in " + name)
    return dict(binary=identity, cases={name: len(report["cases"]) for name, report in reports.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", type=Path, default=LAB)
    parser.add_argument("--binary", type=Path, help="Also hash the actual executable without running it")
    opts = parser.parse_args()
    try:
        print(json.dumps(audit(opts.directory, opts.binary), sort_keys=True, indent=2))
    except (ValueError, OSError, KeyError, TypeError, RecursionError) as exc:
        parser.error(str(exc))
