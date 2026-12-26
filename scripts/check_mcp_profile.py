#!/usr/bin/env python3
"""Verify MCP profile matching with fresh local socket pairs and the bundled handbook.

From a trusted checkout on Linux or macOS run
python3 -ISB scripts/check_mcp_profile.py /absolute/path/to/bh
Python 3.11+. No provider, network service, client configuration, or existing state.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time

HERE = Path(__file__).resolve()
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE.parent), str(ROOT / "integrations/addons")]
import check_mcp_client as client
from check_evidence import require
from check_package_examples import snapshot
import handbook


def matched(event, binding, service):
    require(event["status"] == "answered" and event["exit"] == 0 and event["event"] == "terminal"
            and event.get("task") is None and "receipt" not in event,
            "A profile probe must complete without starting a task")
    result = event["result"]
    require(result == dict(profile_matches=True, tool_invoked=False, selection=binding,
                           inventory=binding["inventory"], protocol=client.PROTOCOL, **service)
            and result["profile_matches"] is True and result["tool_invoked"] is False,
            "The live profile did not match the independently calculated binding")


def exercise(binary, home):
    project = home / client.CHECKOUT
    project.mkdir()
    (project / "a.py").write_bytes(client.SOURCE)
    before = snapshot(project)
    cases = {}
    profile = home / "approved lookup.json"
    opt = ["--base", project, "--mcp-server", profile]
    policy = home / "managed.json"

    def probe(name, frames, status=2, managed=False, extra=()):
        # run() creates a new endpoint each time. The peer enforces exact
        # envelopes and discovery parameters and reads to EOF. Even one
        # extra key or request (including tools/call) fails this test.
        events, cases[name] = client.run(binary, home, name, ["mcp-probe", *opt, *extra],
                                         status, frames, policy if managed else None)
        event, = events
        require(not (home / "state").exists() and "receipt" not in event
                and client.compact(client.ARGS) not in client.compact(event),
                "A probe persisted state or printed profile arguments")
        if status == 0:
            matched(event, client.binding(), dict(server=client.SERVICE["name"], version=client.SERVICE["version"]))
        else:
            require("result" not in event and event["status"] == "blocked", "Expected blocked preflight")
        return event.get("reason", "")

    probe("absent-profile", 0)
    selected = client.selection(client.probe_result()["inventory"])
    profile.write_bytes(selected)
    profile.chmod(0o600)
    offline, cases["offline"] = client.run(binary, home, "offline", ["addons", *opt], 0)
    require(offline[-1]["result"]["addons"]["mcp"] == client.binding(), "Incorrect offline binding")
    probe("no-connection", None)
    probe("no-history", 0, extra=["--no-history"])
    probe("matched", 3, 0)
    probe("mismatch", 3)
    profile.write_bytes(client.compact(dict(json.loads(selected), tool="unknown")))
    probe("unlisted", 3)
    profile.write_bytes(client.compact(dict(json.loads(selected), read_only=False)))
    probe("not-read-only", 0)
    profile.write_bytes(selected)

    rules = dict(schema="bolt.policy/1", version=1, expires_ms=int(time.time()*1000) + 300000,
                 projects=[str(project)], require_contract=True, allow=["read", "session"],
                 seconds=30, memory_mib=1024, max_edits=0, max_decisions=4)
    policy.write_bytes(client.compact(rules))
    policy.chmod(0o600)
    require("Managed policy" in probe("denied", 0, managed=True), "Wrong managed denial")
    rules["allow"].append("mcp")
    policy.write_bytes(client.compact(rules))
    probe("granted", 3, 0, managed=True)
    probe("revoked", 1, managed=True)  # The peer revokes MCP before replying to initialize.
    require("mcp" not in json.loads(policy.read_bytes())["allow"], "No policy revocation")

    # Run another preflight after restoring the right, then attach the same
    # profile to two separate tasks. A fresh handshake is mandatory for each.
    policy.write_bytes(client.compact(rules))
    probe("restored", 3, 0, managed=True)
    ask = ["ask", "Where is the price defined?", "--read", "a.py", "--provider", "session", *opt]
    for case, code, frames in [("mismatch", 2, 3), ("direct", 0, 4)]:
        rows, cases["task-" + case] = client.run(binary, home, case, ask, code, frames, policy,
                                                  client.actions(case))
        client.check_receipt(rows[-1], False)
        if code:
            require(client.ADVICE.encode() not in client.compact(rows), "Inventory drift returned advice")
        else:
            reply, = [e["result"] for e in rows if e["event"] == "observation" and
                      e["result"].get("tool") == "mcp"]
            require(reply["advisory"] is True and reply["value"] == client.ADVICE
                    and rows[-1]["receipt"]["references"], "Fresh call or source citation missing")
    require(before == snapshot(project) and profile.read_bytes() == selected, "Fixture changed")
    return cases


def shipped(binary, home):
    path = handbook.HERE.with_name("handbook.json")
    raw = path.read_bytes()
    profile = json.loads(raw)
    pin = {k: profile[k] for k in ("name", "principal", "inventory", "tool")}
    pin["id"] = client.digest("bolt.mcp.selection/1", raw)
    pin["arguments_id"] = client.digest("bolt.mcp.arguments/1", client.compact(handbook.TOPIC))
    before = snapshot(handbook.PROJECT)
    event, = handbook.launch(binary, home, ["mcp-probe", "--mcp-server", path])
    matched(event, pin, dict(server="checkout-handbook", version="1.0"))
    require(before == snapshot(handbook.PROJECT) and path.read_bytes() == raw
            and not (home / "state").exists(), "Handbook preflight changed the fixture or created state")
    return pin


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--out", type=Path, help="Write a new sanitized JSON report")
    opts = parser.parse_args()
    require(sys.platform in ("linux", "darwin") and "BOLT_MANAGED_POLICY" not in os.environ,
            "Use an unmanaged Linux or macOS test environment. The test exercises its own fixture policies.")
    binary = opts.binary.resolve(strict=True)
    identity = sha(binary)
    with TemporaryDirectory(prefix="bolt profile ") as tmp:
        cases = exercise(binary, Path(tmp).resolve())
    with TemporaryDirectory(prefix="bolt handbook ") as tmp:
        pin = shipped(binary, Path(tmp).resolve())
    require(sha(binary) == identity, "Executable changed during the test")
    if opts.out:
        drivers = [HERE, Path(client.__file__), handbook.HERE, handbook.HERE.with_name("handbook.json")]
        report = dict(schema="bolt.mcp-profile-fixture/1", platform=sys.platform, binary=identity,
                      inputs={p.name: sha(p) for p in drivers}, cases=cases, handbook=pin)
        with opts.out.open("x") as stream:
            json.dump(report, stream, sort_keys=True, indent=2)
            stream.write("\n")
    print(f"{len(cases)} client checks and the shipped handbook passed. No profile probe called a tool.")
    print("Two fresh task connections rejected inventory drift and completed one recorded advisory call.")


if __name__ == "__main__":
    main()
