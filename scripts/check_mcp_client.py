#!/usr/bin/env python3
"""Exercise Bolt's MCP client with a local scripted socketpair and session input.

Requires a Linux or macOS bh with MCP client support. Each exchange gets a
fresh socketpair. Missing-descriptor and review cases have no socket.
No model, account or external network service is involved.
"""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import time

from check_evidence import digest, require
from finish_trial import journal_records

PROTOCOL = "2025-11-25"
SERVICE = {"name": "docs", "version": "1.2.0"}
METHODS = ("initialize", "notifications/initialized", "tools/list", "tools/call")
IDS = (1, None, 2, 3)
ARGS = {"query": "price"}
DESCRIPTION = "Find prices"
SOURCE = b"price_cents = 219\n"
INSTRUCTIONS = "PeerInstructionsMustStayPrivate"
ADVICE = "FixturePriceAdvice"
INITIALIZE = dict(protocolVersion=PROTOCOL, capabilities={"tools": {"listChanged": True}},
                  serverInfo=SERVICE, instructions=INSTRUCTIONS)
CHECKOUT = "project"
STATUS = {0: "answered", 2: "blocked", 6: "unresolved"}


def compact(value):
    return json.dumps(value, separators=(",", ":")).encode("utf-8")


def tool(changed=False):
    props = {"query": {"type": "string"}}
    if changed:
        props["revision"] = {"type": "integer"}
    schema = {"additionalProperties": False, "properties": props, "required": ["query"], "type": "object"}
    return dict(name="lookup", inputSchema=schema, description=DESCRIPTION)


def probe_result():
    # The typed Inventory and Tool serialize fields in declaration order.
    # Embedded JSON schema maps are key-sorted.
    raw = json.dumps([INITIALIZE, {"tools": [tool()]}], sort_keys=True, separators=(",", ":")).encode()
    discovery = digest("bolt.mcp.discovery/1", raw)
    item = dict(name="lookup", input_schema=tool()["inputSchema"], description=DESCRIPTION, annotations=None)
    inv = dict(protocol=PROTOCOL, server=SERVICE["name"], version=SERVICE["version"], tools=[item])
    pin = digest("bolt.mcp.inventory/1", compact(dict(inv, discovery_id=discovery)))
    return dict(inv, inventory=pin)


def selection(inventory):
    return compact(dict(schema="bolt.mcp/1", name="docs", principal="dev", inventory=inventory,
                        tool="lookup", arguments=ARGS, description=DESCRIPTION, read_only=True))


def binding():
    inventory = probe_result()["inventory"]
    return dict(name="docs", tool="lookup", principal="dev", inventory=inventory,
                arguments_id=digest("bolt.mcp.arguments/1", compact(ARGS)),
                id=digest("bolt.mcp.selection/1", selection(inventory)))


def visible_intent(state, prior):
    # The peer has the first request and has sent no reply. At this point
    # the journal must already bind the task, revision and reviewed call.
    journal, = set(state.glob("*.bolt")) - prior
    start, intent = journal_records(base64.b64encode(journal.read_bytes()))
    request = digest("bolt.mcp.request/1", compact([start["task"], start["base"], binding()]))
    require(start["event"] == "start" and start["task"] == journal.stem
            and intent["event"] == "intent" and intent["operation"] == "mcp"
            and intent["revision"] == start["base"] and intent["request"] == request
            and re.fullmatch(r"[0-9a-f]{32}", intent["effect"]), "Wrong pre-dispatch MCP intent")
    return intent["effect"]


def unique(fields):
    obj = dict(fields)
    require(len(obj) == len(fields), "Duplicate JSON member")
    return obj


def serve(peer, case, expected, policy, state, prior):
    """Check the exact request sequence. No tool or command interpreter."""
    with peer, peer.makefile("rb") as incoming:
        methods = []
        effect = None
        while line := incoming.readline(65537):
            require(len(line) <= 65536 and line.endswith(b"\n"), "Invalid MCP request frame")
            req = json.loads(line, object_pairs_hook=unique)
            i = len(methods)
            require(i < expected and req["jsonrpc"] == "2.0" and req["method"] == METHODS[i],
                    f"{case} sent an unexpected request")
            methods.append(req["method"])
            if i == 1:
                require(req == {"jsonrpc": "2.0", "method": METHODS[i]}, "Bad initialized notification")
                continue
            require(type(req["id"]) is int and req["id"] == IDS[i]
                    and set(req) == {"jsonrpc", "id", "method", "params"}, "Bad request ID or envelope")
            params = req["params"]
            if i == 0:
                if prior is not None:
                    effect = visible_intent(state, prior)
                info = params["clientInfo"]
                require(info["name"] == "bolt" and info["version"] and params == {
                    "protocolVersion": PROTOCOL, "capabilities": {},
                    "clientInfo": {"name": "bolt", "version": info["version"]},
                }, "Unexpected client capabilities")
                if case == "revoked":
                    # Finish revocation before the client can send initialized.
                    rules = json.loads(policy.read_bytes())
                    rules["allow"].remove("mcp")
                    policy.write_bytes(compact(rules))
                result = INITIALIZE
            elif i == 2:
                require(params == {}, "Unexpected tools/list selector")
                result = {"tools": [tool(changed=case == "mismatch")]}
            else:
                require(params == {"name": "lookup", "arguments": ARGS}, "Call differs from the reviewed profile")
                if case == "lost":
                    break  # The peer received the request, then disappeared without a reply.
                result = {"content": [{"type": "text", "text": ADVICE}], "isError": False}
                if case == "code":
                    result["structuredContent"] = {"hint": ADVICE}
            peer.sendall(compact({"jsonrpc": "2.0", "id": req["id"], "result": result}) + b"\n")
        require(tuple(methods) == METHODS[:expected], f"{case} sent {len(methods)} of {expected} requests")
        return methods, effect


def actions(case):
    action = dict(op="run", name="mcp", input='{"name":"docs"}')
    if case == "override":
        return [dict(action, input='{"name":"docs","arguments":{"query":"other"}}')]
    if case == "twice":
        return [action, action]
    if case == "code":
        action = dict(op="run", name="code", input='return await tools.mcp({name:"docs"});')
    # Cite a real source span. Peer advice cannot stand in for project evidence.
    return [action, dict(op="inspect", path="a.py"),
            dict(op="finish", answer="The price is stored in price_cents.", refs=["s1"])]


def run(binary, root, case, args, exit_code, expected=None, policy=None, decisions=()):
    project = root / CHECKOUT
    state = root / "state"
    command = [binary, "--state", state, *args, "--json"]
    env = dict(HOME=str(root), PATH="", LANG="C.UTF-8", TERM="dumb")
    if policy:
        env["BOLT_MANAGED_POLICY"] = str(policy)
    payload = b"".join(compact(step) + b"\n" for step in decisions)
    options = dict(input=payload, env=env, cwd=project, timeout=12, capture_output=True)
    if expected is None:
        result = subprocess.run(command, **options)
        methods, effect = [], None
    else:
        with ThreadPoolExecutor(max_workers=1) as workers:
            child, peer = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
            with child:
                peer.settimeout(8)
                prior = set(state.glob("*.bolt")) if decisions else None
                future = workers.submit(serve, peer, case, expected, policy, state, prior)
                env["BOLT_MCP_FD"] = str(child.fileno())
                result = subprocess.run(command, pass_fds=(child.fileno(),), **options)
            methods, effect = future.result()
    require(not result.stderr and len(result.stdout) <= 1024 * 1024, f"{case} emitted unexpected diagnostics")
    require(INSTRUCTIONS.encode() not in result.stdout, f"{case} disclosed peer instructions")
    events = [json.loads(line, object_pairs_hook=unique) for line in result.stdout.splitlines()]
    require(events and all(e["schema"] == "bolt.event/1" and e["seq"] == i + 1
                           and e.get("task") == events[0].get("task")
                           and (e["event"] == "terminal") == (i + 1 == len(events))
                           for i, e in enumerate(events)), f"{case} returned incomplete events")
    last = events[-1]
    require(last["exit"] == result.returncode == exit_code and last["status"] == STATUS[exit_code],
            f"{case} expected {STATUS[exit_code]} and got exit {result.returncode}")
    if effect:
        require(re.fullmatch(r"[0-9a-f]{32}", last["task"])
                and last["receipt"]["unresolved_effects"] == ([effect] if exit_code == 6 else []),
                "Pending effect differs from the peer's observed intent")
        raw = (state / (last["task"] + ".bolt")).read_bytes()
        require(all(text not in raw for text in (INSTRUCTIONS.encode(), ADVICE.encode(), compact(ARGS))),
                "Persisted peer instructions, advisory content or raw arguments")
    require(list(project.iterdir()) == [project / "a.py"] and (project / "a.py").read_bytes() == SOURCE,
            f"{case} changed the project")
    return events, dict(exit=exit_code, status=last["status"], methods=methods)


def check_receipt(last, unresolved):
    receipt = last["receipt"]
    usage = receipt["usage"]
    require(receipt["schema"] == "bolt.receipt/1" and receipt["provider"] == "session"
            and receipt["task"] == last["task"] and receipt["status"] == last["status"]
            and not receipt["host_changes"] and receipt["candidate"] is None
            and usage["mcp_requests"] == 1 and usage.get("local_requests", 0) == 0
            and all(usage[k] == 0 for k in ("codex_invocations", "api_key_calls", "chatgpt_requests",
                                           "guest_attempts", "checks", "edits")),
            "Unexpected provider, host change, project execution or task outcome")
    require(ADVICE.encode() not in compact(receipt), "Raw advisory data leaked into the receipt")
    require(receipt["addons"]["mcp"] == binding(), "Lost or changed MCP authorization binding")
    pending = receipt["unresolved_effects"]
    require(len(pending) == int(unresolved) and all(re.fullmatch(r"[0-9a-f]{32}", e) for e in pending),
            "Missing or unexpected pending effect")
    return pending


def exercise(binary, root):
    project = root / CHECKOUT
    project.mkdir()
    (project / "a.py").write_bytes(SOURCE)
    cases = {}
    probe = ["mcp-probe", "--base", project]
    _, cases["missing"] = run(binary, root, "missing", probe, 2)
    events, cases["probe"] = run(binary, root, "probe", probe, 0, 3)
    inventory = events[-1]["result"]["inventory"]
    require(re.fullmatch(r"[0-9a-f]{64}", inventory) and events[-1]["result"] == probe_result(),
            "Inventory or projected tool schema mismatch")
    profile = root / "profile.json"
    profile.write_bytes(selection(inventory))
    profile.chmod(0o600)
    ask = ["ask", "Where is the price defined?", "--base", project, "--read", "a.py",
           "--provider", "session", "--mcp-server", profile]
    policy = root / "managed.json"
    rules = dict(schema="bolt.policy/1", version=1, expires_ms=int(time.time()*1000)+300000,
                 projects=[str(project)], require_contract=True, allow=["read", "session"],
                 seconds=30, memory_mib=1024, max_edits=0, max_decisions=4)
    policy.write_bytes(compact(rules))
    policy.chmod(0o600)
    for case, args, managed in [("no-history", [*ask, "--no-history"], None),
                                ("deny-probe", probe, policy), ("deny-ask", ask, policy)]:
        events, cases[case] = run(binary, root, case, args, 2, 0, managed, actions(case) if args != probe else ())
        require(all(row["event"] != "decision_required" for row in events), "Blocked request reached a decision")
        if managed:
            require(b"Managed policy" in compact(events[-1]), "Wrong denial reason")
        else:
            require(b"--no-history" in compact(events[-1]), "Wrong history denial reason")
    rules["allow"].append("mcp")
    policy.write_bytes(compact(rules))
    allowed, cases["granted"] = run(binary, root, "granted", probe, 0, 3, policy)
    require(allowed[-1]["result"] == probe_result(), "Managed probe returned a different tool inventory")
    _, cases["revoked"] = run(binary, root, "revoked", probe, 2, 1, policy)
    require(not (root / "state").exists(), "Read-only probe or early denial created task state")

    refused, cases["override"] = run(binary, root, "override", ask, 2, 0, decisions=actions("override"))
    require(not refused[-1]["receipt"]["usage"].get("mcp_requests"), "Overridden arguments consumed a request")
    for case, code, count in [("direct", 0, 4), ("code", 0, 4), ("mismatch", 2, 3),
                              ("twice", 2, 4), ("lost", 6, 4)]:
        args = [*ask, "--code-mode"] if case == "code" else ask
        events, cases[case] = run(binary, root, case, args, code, count, decisions=actions(case))
        last = events[-1]
        pending = check_receipt(last, case == "lost")
        cases[case]["pending"] = len(pending)
        if code == 0 or case == "twice":
            kind = "code" if case == "code" else "mcp"
            replies = [e["result"] for e in events if e["event"] == "observation"
                       and e["result"].get("tool") == kind]
            expected = {"hint": ADVICE} if case == "code" else ADVICE
            require(len(replies) == 1 and replies[0]["advisory"] is True and replies[0]["value"] == expected,
                    "Missing advisory observation")
            if code == 0:
                require(last["receipt"]["references"], "Answer lacks a source citation")
        else:
            require(ADVICE.encode() not in compact(events), "Failed exchange produced advisory data")
        if case in ("direct", "lost"):
            name = "review-" + case
            saved, cases[name] = run(binary, root, name, ["review", last["task"]], code)
            require(saved[-1]["task"] == last["task"] and check_receipt(saved[-1], case == "lost") == pending
                    and ADVICE.encode() not in compact(saved), "Review lost the outcome or disclosed advisory data")
            cases[name]["pending"] = len(pending)
    return dict(inventory=inventory, cases=cases)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help="Path to the local bh executable")
    parser.add_argument("--out", type=Path, help="Optional new JSON report path")
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="bolt-mcp-client-") as tmp:
        result = exercise(binary, Path(tmp).resolve())
    for case, row in result["cases"].items():
        print(case, row["status"], len(row["methods"]), "outbound MCP messages")
    if args.out:
        with binary.open("rb") as stream:
            identity = hashlib.file_digest(stream, "sha256").hexdigest()
        report = dict(schema="bolt.mcp-client-fixture/1", binary=identity,
                      driver=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                      scope="Scripted session and offline Unix socketpair. No model or network service.", **result)
        with args.out.open("x") as out:
            json.dump(report, out, indent=2)
            out.write("\n")


if __name__ == "__main__":
    main()
