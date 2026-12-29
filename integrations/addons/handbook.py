#!/usr/bin/env python3
"""Try one fixed MCP call plus an exact source read without an account.

    python3 -IS integrations/addons/handbook.py /absolute/path/to/nymcode

Both ends are selected here. Never launch a script or read a server command
from the project being inspected. A real launcher must authenticate the
selected origin and enforce the server's read-only execution boundary.
"""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve()
PROJECT = HERE.parents[2] / "examples" / "checkout"
TOPIC = {"topic": "shipping"}
RULE = "Vouchers apply only to merchandise. Delivery fees remain payable."
TOOL = {
    "name": "handbook.lookup",
    "description": "Read the shipping policy for the checkout example.",
    "inputSchema": {"type": "object", "additionalProperties": False,
                    "properties": {"topic": {"type": "string", "enum": ["shipping"]}},
                    "required": ["topic"]},
    "annotations": {"readOnlyHint": True, "destructiveHint": False},
}
PROTOCOL = "2025-11-25"


def handbook():
    """The entire stdio peer. No project access, callbacks or remote requests."""
    for method in ("initialize", "notifications/initialized", "tools/list", "tools/call"):
        raw = sys.stdin.buffer.readline(65537)
        if not raw and method == "tools/call":  # inventory-only probe
            return
        if not raw.endswith(b"\n") or len(raw) > 65536:
            raise SystemExit("Incomplete MCP message")
        request = json.loads(raw)
        if request["method"] != method or request["jsonrpc"] != "2.0":
            raise SystemExit("Unexpected MCP request")
        if method == "initialize":
            result = {"protocolVersion": PROTOCOL, "capabilities": {"tools": {}},
                      "serverInfo": {"name": "checkout-handbook", "version": "1.0"}}
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            result = {"tools": [TOOL]}
        else:
            if request["params"] != {"name": TOOL["name"], "arguments": TOPIC}:
                raise SystemExit("Unreviewed call")
            result = {"content": [{"type": "text", "text": RULE}]}
        print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)


def launch(binary, home, command, actions=()):
    """Bind one reviewed service to one NymCode invocation using a fresh pair."""
    clean = {"HOME": str(home), "PATH": "", "LANG": "C.UTF-8", "TERM": "dumb"}
    env = clean.copy()
    for key in ("NYMCODE_MANAGED_POLICY", "BOLT_MANAGED_POLICY"):
        if key in os.environ:
            env[key] = os.environ[key]
    payload = "".join(json.dumps(a) + "\n" for a in actions).encode()
    client, peer = socket.socketpair()
    with client, peer, subprocess.Popen(
        [sys.executable, "-IS", HERE, "--stdio"], cwd=home, env=clean,
        stdin=peer, stdout=peer, close_fds=True,
    ) as service:
        peer.close()
        fd = client.fileno()
        env["NYMCODE_MCP_FD"] = str(fd)
        try:
            with subprocess.Popen(
                [binary, "--state", home / "state", "--json", *command, "--base", PROJECT],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, pass_fds=(fd,), cwd=home, env=env,
            ) as cli:
                client.close()
                try:
                    data, _ = cli.communicate(payload, timeout=12)
                except BaseException:
                    cli.kill()
                    raise
            service.wait(timeout=2)
        finally:
            if service.poll() is None:
                service.kill()
    events = [json.loads(line) for line in data.splitlines()]
    if not events or events[-1].get("event") != "terminal" or cli.returncode or service.returncode:
        if events:
            print(json.dumps(events[-1].get("reason",events[-1].get("status"))), file=sys.stderr)
        raise SystemExit("MCP example stopped. Check the binary, profile, policy and OS.")
    return events


def demo(binary, probe):
    with TemporaryDirectory(prefix="nymcode-handbook-") as temp:
        home = Path(temp)
        if probe:
            result = launch(binary, home, ["mcp-probe"])[-1]["result"]
            print(json.dumps(result, indent=2))
            return
        # The profile has been reviewed independently of today's handshake.
        # A changed schema, server or argument requires fresh review.
        events = launch(binary, home, [
            "ask", "Which checkout expression should I compare against the handbook?",
            "--provider", "session", "--read", "shop/pricing.py", "--read", "shop/shipping.py", "--code-mode",
            "--mcp-server", HERE.with_name("handbook.json"),
        ], [
            {"op": "run", "name": "code", "input": (
                'const rule = await tools.mcp({name:"handbook"}); '
                'const line = await tools.read({path:"shop/pricing.py",start:7,end:7}); '
                'const fee = await tools.read({path:"shop/shipping.py",start:1,end:7}); '
                'return {rule:rule,source:line,fee:fee};')},
            {"op": "finish", "answer": "Review the order of delivery and voucher application.",
             "refs": ["s1", "s2"]},
        ])
        observation, = [e["result"] for e in events if e["event"] == "observation"]
        value = observation["value"]
        receipt = events[-1]["receipt"]
        if not (observation["advisory"] is True and value["rule"] == RULE
                and receipt["usage"]["mcp_requests"] == 1 and len(receipt["references"]) == 2
                and value["fee"]["text"].split() == [
                    "FREE_DELIVERY", "=", "5000", "def", "delivery_fee(subtotal):",
                    "if", "subtotal", "==", "0", "or", "subtotal", ">=", "FREE_DELIVERY:",
                    "return", "0", "return", "550"]
                and receipt["status"] == "answered" and receipt["host_changes"] is False
                and value["source"]["text"].strip()
                == "return max(0, merchandise + delivery_fee(merchandise) - voucher_cents)"):
            raise SystemExit("Incomplete response")
        print("Handbook    " + RULE)
        print("Source      shop/pricing.py:7  " + ascii(value["source"]["text"].strip()))
        print("Review      " + receipt["answer"])
        print("Example     500 cents of goods, 550 delivery and a 750 voucher give 300 cents. The policy gives 550.")
        print("Receipt     One MCP call, two cited source spans, zero model calls. Checkout untouched.")
        print("Scope       Scripted investigation. No patch or test was run.")


if __name__ == "__main__":
    if sys.argv[1:] == ["--stdio"]:
        handbook()
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("nymcode", type=Path)
        parser.add_argument("--probe", action="store_true", help="List the fixed example tools only.")
        args = parser.parse_args()
        if not sys.platform.startswith(("linux", "darwin")):
            parser.error("The socketpair launcher requires Linux or macOS.")
        demo(args.nymcode.resolve(strict=True), args.probe)
