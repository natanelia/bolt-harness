#!/usr/bin/env python3
"""Check a complete local ask, its review and a denied replay on Linux or macOS.

Use python3 -EsB scripts/check_agent_addons.py /path/to/bh [--out report.json].
The authenticated model peer returns fixed actions. Only the bundled handbook
service runs. No model weights, provider account or external service is needed.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import socket
import struct
import subprocess
import sys
import tempfile
import time
import zlib

from check_evidence import ROOT, digest, require

sys.path.insert(0, str(ROOT / "integrations/local"))
import peer

EXAMPLE = ROOT / "examples/checkout"
PRICING = "shop/pricing.py"
HANDBOOK = ROOT / "integrations/addons/handbook.py"
PROFILE = HANDBOOK.with_suffix(".json")
SKILL = HANDBOOK.parent / "review-pricing/SKILL.md"
EXTENSION = ROOT / "examples/addons/source.json"
GOAL = "Which expression computes the invoice total, and what is the voucher policy risk?"
RULE = "Vouchers apply only to merchandise. Delivery fees remain payable."
SPANS = {"defn": (4, b"def invoice_total(items, voucher_cents):\n"),
         "formula": (7, b"    return max(0, merchandise + delivery_fee(merchandise) - voucher_cents)\n")}
ANSWER = ("invoice_total subtracts the voucher after adding delivery. A voucher can cover delivery "
          "even though the handbook excludes it. Only the pricing expression was inspected.")
PROGRAM = ('const rule = await tools.mcp({name:"handbook"}); '
           'const defn = await tools.extension({name:"source.definition",input:{query:"def invoice_total("}}); '
           'const formula = await tools.read({path:"shop/pricing.py",start:7,end:7}); '
           'return {rule:rule,defn:defn,formula:formula};')
RUN = dict(op="run", name="code", input=PROGRAM)


def compact(obj):
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode()


def bindings():
    def pin(name, path, domain):
        raw = path.read_bytes()
        return dict(name=name, bytes=len(raw), id=digest(domain, raw))

    cfg = peer.strict_object(PROFILE.read_bytes())
    mcp = dict(name="handbook", tool="handbook.lookup", principal="demo", inventory=cfg["inventory"],
               arguments_id=digest("bolt.mcp.arguments/1", compact({"topic": "shipping"})),
               id=digest("bolt.mcp.selection/1", PROFILE.read_bytes()))
    return dict(code_mode=True, mcp=mcp, skills=[pin("review-pricing", SKILL, "bolt.skill/1")],
                extensions=[pin("source", EXTENSION, "bolt.extension/1")])


def check_schema(schema, enabled):
    branches = schema["properties"]["action"]["anyOf"]
    operations = {}
    for shape in [schema, *branches]:
        require(shape["type"] == "object" and shape["additionalProperties"] is False
                and set(shape["required"]) == set(shape["properties"]), "Unbounded action schema")
    for branch in branches:
        fields = branch["properties"]
        op, = fields["op"]["enum"]
        operations.setdefault(op, []).append(fields)
    require(set(operations) == {"inspect", "discover", "finish"} | ({"run"} if enabled else set()),
            "Wrong read-only operations")
    discover, = operations["discover"]
    require(discover["name"]["enum"] == ["workspace", "tools", "checks"] + (["addons"] if enabled else []),
            "Wrong discover grants")
    if enabled:
        run, = operations["run"]
        require(set(run) == set(RUN) and run["input"]["type"] == "string"
                and run["name"]["enum"] == ["code", "extension", "mcp"], "Incorrect run schema")


def decide(request, enabled, turn, source):
    """Validate the real wire projection before proposing each action."""
    check_schema(request["response_schema"], enabled)
    context = peer.strict_object(request["prompt"].removesuffix("\n").rsplit("\n", 1)[-1])
    require(context["goal"] == GOAL and context["mode"] == "ask" and context["base"] == "r0"
            and context["files"] == [dict(path=PRICING, bytes=len(source), editable=False, create=False)]
            and context["remaining_edits"] == 0 and context["remaining_decisions"] == 2 - turn,
            "Unexpected scope or budget")
    if not enabled:
        require("addons" not in context and "skills" not in context and not context["recent"]
                and "review-pricing" not in request["prompt"] and "source.definition" not in request["prompt"],
                "Unselected tools reached the local peer")
        # Intentionally disregard the schema. The controller must also enforce it.
        return RUN
    doc, = context["skills"]["documents"]
    catalog = context["addons"]
    tool, = json.loads(EXTENSION.read_bytes())["tools"]
    require(doc["name"] == "review-pricing" and doc["body"] == SKILL.read_text().split("\n---\n", 1)[1]
            and "Cannot grant access" in context["skills"]["scope"] and "Read-only advisory" in catalog["scope"],
            "Missing skill advice or authority boundary")
    require(all(catalog[k]["op"] == "run" and catalog[k]["name"] == k for k in ("code", "mcp", "extension"))
            and catalog["extension"]["tools"] == [dict(name="source.definition", description=tool["description"])]
            and catalog["mcp"]["alias"] == "handbook" and catalog["mcp"]["available"] is (turn == 0)
            and json.loads(catalog["mcp"]["input"]) == {"name": "handbook"}
            and "arguments" not in catalog["mcp"] and tool["program"] not in json.dumps(catalog),
            "Incorrect catalog or one-use MCP availability")
    # These are model-facing examples. Never teach a missing binding or a second use.
    extension = catalog["extension"]
    require(catalog["builtins"]["workspace"] == "return await tools.workspace({});"
            and catalog["builtins"]["checks"] == "return await tools.checks({});"
            and json.loads(extension["input"]) == {"name": "source.definition", "input": {}}
            and extension["code"] == f'return await tools.extension({extension["input"]});'
            and catalog["mcp"].get("code") == (
                'return await tools.mcp({"name":"handbook"});' if turn == 0 else None),
            "Incorrect Code Mode examples or stale MCP advice")
    if turn == 0:
        require(not context["recent"] and RULE not in request["prompt"], "Unexpected prior advice")
        return RUN

    observed, = context["recent"]
    result = observed["result"]
    value = result["value"]
    require(observed["op"] == "run" and result["advisory"] is True and result["tool"] == "code"
            and result["calls"] == 5 and value["rule"] == RULE, "Wrong composed observation")
    refs = []
    for label, (line, expected) in SPANS.items():
        item = value[label]
        require(item["path"] == PRICING and item["start"] == item["end"] == line
                and item["text"].encode() == source.splitlines(True)[line-1] == expected
                and item["base"] == "r0" and item["editable"] is False and re.fullmatch("s[0-9]+", item["span"]),
                "Missing current read-only span")
        refs.append(item["span"])
    require(len(set(refs)) == 2, "Distinct spans collapsed")
    return dict(op="finish", answer=ANSWER, refs=refs)


@contextmanager
def handbook(enabled, env, root):
    if not enabled:
        yield {}
        return
    client, server = socket.socketpair()
    with client, server, subprocess.Popen([sys.executable, "-ISB", HANDBOOK, "--stdio"], env=env,
                                        cwd=root, stdin=server, stdout=server, stderr=subprocess.PIPE) as child:
        server.close()
        try:
            yield dict(BOLT_MCP_FD=str(client.fileno()))
            client.close()
            _, err = child.communicate(timeout=3)
            require(child.returncode == 0 and not err, "Bundled handbook rejected the request")
        finally:
            if child.poll() is None:
                child.kill()


def invoke(command, root, env, code, hidden):
    fds = (int(env["BOLT_MCP_FD"]),) if "BOLT_MCP_FD" in env else ()
    result = subprocess.run(command, pass_fds=fds, stdin=subprocess.DEVNULL, capture_output=True,
                            cwd=root, env=env, timeout=15)
    require(not result.stderr and len(result.stdout) <= 1024 * 1024
            and not any(word in result.stdout for word in hidden), "Unexpected or sensitive CLI output")
    rows = [peer.strict_object(line) for line in result.stdout.splitlines()]
    require(rows and all(r["schema"] == "bolt.event/1" and r["seq"] == i + 1
                         and r.get("task") == rows[0].get("task")
                         and (r["event"] == "terminal") == (i == len(rows)-1) for i, r in enumerate(rows))
            and rows[-1]["exit"] == result.returncode == code, "Unexpected exit or incomplete event stream")
    return rows


def audit_journal(raw, receipt, requests):
    """Independently check order, request identity and settlement of each dispatch."""
    rows, previous = [], bytes(32)
    while raw:
        magic, seq, size, link = struct.unpack_from("<4sII32s", raw)
        frame, raw = raw[:size+48], raw[size+48:]
        require(magic == b"BH3\0" and link == previous and seq == len(rows)+1 and len(frame) == size+48
                and zlib.crc32(frame[:-4]) == int.from_bytes(frame[-4:], "little"), "Broken journal chain")
        rows.append(peer.strict_object(frame[44:-4]))
        previous = hashlib.sha256(frame).digest()
    task, base = receipt["task"], receipt["base"]
    require([r["event"] for r in rows] == ["start"] + ["intent", "settled"] * len(requests)
            + ["prepared", "delivery"] and rows[0]["task"] == task and rows[0]["base"] == base,
            "Missing or extra effects")
    effects = set()
    for i, (operation, request) in enumerate(requests):
        start, end = rows[2*i+1:2*i+3]
        require(start["operation"] == operation and start["request"] == request and start["revision"] == base
                and start["effect"] == end["effect"] and end["outcome"] == "observed"
                and start["effect"] not in effects, "Unexpected request or settlement")
        effects.add(start["effect"])


def check_receipt(rows, enabled, source, policy, sent):
    plan, receipt = rows[0], rows[-1]["receipt"]
    usage = receipt["usage"]
    local = receipt["local"]
    status = "answered" if enabled else "blocked"
    require(plan["event"] == "plan" and receipt["schema"] == "bolt.receipt/1"
            and rows[-1]["status"] == receipt["status"] == status and receipt["task"] == plan["task"]
            and receipt["provider"] == "local" and local == dict(plan["local"], fixture=True)
            and local["model"] == peer.FIXTURE and receipt["limits"]["policy_id"] ==
            digest("bolt.managed-policy/1", os.fsencode(policy), policy.read_bytes())
            and receipt.get("addons") == plan.get("addons") == (bindings() if enabled else None),
            "Wrong provider, policy, outcome or selection")
    require(usage["local_requests"] == usage["decisions"] == usage["reported_turns"] == len(sent)
            and usage.get("mcp_requests", 0) == int(enabled) and receipt["host_changes"] is False
            and receipt["candidate"] is None and not receipt["unresolved_effects"]
            and all(usage[k] == 0 for k in ("api_key_calls", "codex_invocations", "chatgpt_requests",
                                           "guest_attempts", "checks", "edits", "input_tokens", "output_tokens")),
            "Unexpected cost, edit, execution or effect")
    refs, lines = [], source.splitlines(True)
    for line, body in (SPANS.values() if enabled else []):
        lo = sum(map(len, lines[:line-1]))
        refs.append({"path": PRICING, "revision": receipt["base"], "line": line, "from": lo,
                     "to": lo+len(body), "content": digest("bolt.span/1", body)})
    reasons = [] if enabled else [dict(status="blocked", reason="No optional tool was selected.")]
    require(receipt["references"] == refs and receipt["answer"] == (ANSWER if enabled else "")
            and receipt["reasons"] == reasons and receipt["obligations"]["stale"] == 0
            and [r["op"] for r in rows if r["event"] == "observation"] == (["run"] if enabled else []),
            "Missing references, wrong answer or incorrect denial")
    requests = [("local", digest("bolt.local.request/1", local["endpoint"].encode(), req)) for req in sent]
    if enabled:
        call = [receipt["task"], receipt["base"], bindings()["mcp"]]
        requests.insert(1, ("mcp", digest("bolt.mcp.request/1", compact(call))))
    return receipt, requests


def exercise(binary, root, enabled):
    project, state = root / "checkout", root / "state"
    files = (PRICING, "shop/shipping.py", "tests/test_checkout.py", "acceptance.json")
    original = {name: (EXAMPLE / name).read_bytes() for name in files}
    for name, body in original.items():
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    source = original[PRICING]
    key = secrets.token_bytes(32)
    hidden = [key.hex().encode(), RULE.encode(), b"Identify which amount each discount applies to.",
              b"const rule = await tools.mcp(", compact({"topic": "shipping"})]
    clean = dict(HOME=str(root), LANG="C.UTF-8", PATH="", TERM="dumb")
    policy = root / "policy.json"
    rights = ["read", "local"] + (["skills", "code_mode", "extensions", "mcp"] if enabled else [])
    policy.write_bytes(compact(dict(schema="bolt.policy/1", version=1, allow=rights, projects=[str(project)],
                                    require_contract=True, seconds=30, memory_mib=1024, max_decisions=2,
                                    max_edits=0, expires_ms=int(time.time()*1000)+120000)))
    env = dict(clean, BOLT_MANAGED_POLICY=str(policy))
    profile, sock = root / "profile.json", root / "peer.sock"
    config = dict(schema="bolt.local/1", model_sha256=peer.FIXTURE, socket=str(sock), memory_mib=128)
    profile.write_bytes(compact(config))
    start = [binary, "--state", state, "--json"]
    args = [*start, "ask", GOAL, "--base", project, "--read", PRICING, "--max-decisions", "2",
            "--provider", "local", "--local-profile", profile]
    if enabled:
        args.extend(["--skill", SKILL, "--code-mode", "--extension", EXTENSION, "--mcp-server", PROFILE])
    code = 0 if enabled else 2
    turns = 2 if enabled else 1
    sent = []

    def respond(request, _checkpoint):
        action = decide(request, enabled, len(sent), source)
        sent.append(compact(request))
        return dict(action=action, input_tokens=0, output_tokens=0)

    def serve():
        for _ in range(turns):
            conn, _ = listener.accept()
            with conn:
                peer.handle(conn, config, key, respond)

    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(sock))
        listener.listen(1)
        listener.settimeout(6)
        if not enabled:
            # A CLI argument cannot manufacture the missing managed grant.
            denied = invoke([*args, "--code-mode"], root, dict(env, BOLT_LOCAL_SECRET=key.hex()), 2, hidden)
            require(len(denied) == 1 and denied[0]["status"] == "blocked"
                    and "Managed policy" in denied[0]["reason"] and not list(state.glob("*.bolt")),
                    "Managed policy allowed Code Mode before dispatch")
        with handbook(enabled, clean, root) as fd, ThreadPoolExecutor(max_workers=1) as worker:
            future = worker.submit(serve)
            rows = invoke(args, root, dict(env, **fd, BOLT_LOCAL_SECRET=key.hex()), code, hidden)
            future.result()
    require(len(sent) == turns, "Wrong number of authenticated model requests")
    receipt, requests = check_receipt(rows, enabled, source, policy, sent)
    journal = state / (receipt["task"] + ".bolt")
    require(journal.stat().st_size <= 4 * 1024 * 1024, "Unexpected task journal size")
    raw = journal.read_bytes()
    require(not any(word in raw for word in hidden), "Private provider or tool data reached the journal")
    audit_journal(raw, receipt, requests)
    # Both peers have exited. Review gets neither the peer key nor a launcher descriptor.
    review = invoke([*start, "review", receipt["task"]], root, env, code, hidden)
    require(review[-1]["receipt"] == receipt and journal.read_bytes() == raw, "Review changed the result")
    require({p.relative_to(project).as_posix(): p.read_bytes() for p in project.rglob("*") if p.is_file()}
            == original, "Checkout changed")
    report = dict(status=receipt["status"], exit=code, local_requests=len(sent),
                  mcp_requests=receipt["usage"].get("mcp_requests", 0), effects=[op for op, _ in requests],
                  references=receipt["references"], reviewed=True, checkout_unchanged=True)
    if enabled:
        report.update(skill="review-pricing", extension="source.definition", code_calls_including_nested=5)
    else:
        report.update(cli_grant_denied_before_dispatch=True, unselected_model_action_denied=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--out", type=Path, help="Optional new JSON report")
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    os.umask(0o077)
    cases = {}
    for enabled, label in ((True, "selected"), (False, "no_grants")):
        with tempfile.TemporaryDirectory(prefix="bolt-addons-") as tmp:
            cases[label] = exercise(binary, Path(tmp).resolve(), enabled)
        print(label, cases[label]["status"], "and independently reviewed")
    if args.out:
        inputs = [Path(__file__).resolve(), Path(peer.__file__), HANDBOOK, PROFILE, EXTENSION, SKILL,
                  EXAMPLE / PRICING]
        report = dict(schema="bolt.agent-addons-fixture/1", provider="local", fixture=peer.FIXTURE,
                      scope="Synthetic local model decisions and bundled handbook only. No model inference.",
                      binary=hashlib.sha256(binary.read_bytes()).hexdigest(),
                      inputs={str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs},
                      cases=cases)
        with args.out.open("x") as out:
            json.dump(report, out, indent=2, sort_keys=True)
            out.write("\n")


if __name__ == "__main__":
    main()
