#!/usr/bin/env python3
"""Read a single line through NymCode's MCP server, without a model or account.

    python3 -IS integrations/mcp/checkout.py ./nymcode
    python3 -IS integrations/mcp/checkout.py ./nymcode --config

Supply a trusted NymCode binary. The example runs a fixed exchange against the
bundled checkout fixture. It never executes checkout code or installs a server.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from threading import Timer

CHECKOUT = Path(__file__).resolve().parents[2] / "examples/checkout"
FILE = "shop/pricing.py"
LINE = "    return max(0, merchandise + delivery_fee(merchandise) - voucher_cents)\n"
OFFSET = 239  # Byte offset of line seven in the LF-terminated fixture.
ANSWER = "The voucher is deducted from merchandise plus delivery."
PROTOCOL = "2025-11-25"
TOOLS = {"nymcode_start", "nymcode_inspect", "nymcode_discover", "nymcode_finish"}


def definition(binary, base=CHECKOUT):
    return {"command": str(binary), "args": ["mcp", "--bare", "--base", str(base), "--read", FILE]}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def span_digest():
    """Recompute NymCode's length-prefixed content ID for the inspected line."""
    digest = hashlib.sha256()
    for data in (b"bolt.span/1", LINE.encode()):
        digest.update(len(data).to_bytes(8, "little"))
        digest.update(data)
    return digest.hexdigest()


def exercise(call):
    """Use the live span returned by NymCode, never a guessed or cached handle."""
    plan, first = call("nymcode_start", goal="Where is the voucher applied?", mode="ask")
    selection, = plan["selection"]
    require(plan["event"] == "plan" and plan["intent"] == "ask" and plan["limits"]["bare"]
            and selection["path"] == FILE and not selection["editable"]
            and first["event"] == "decision_required", "Unexpected scope")
    seen, second = call("nymcode_inspect", path=FILE, start=7, end=7, query="")
    span = seen["result"]
    require(seen["event"] == "observation" and seen["op"] == "inspect"
            and span["path"] == FILE and span["start"] == span["end"] == 7
            and not span["editable"] and span["text"] == LINE
            and second["event"] == "decision_required", "Expected the bundled pricing line")
    done, = call("nymcode_finish", answer=ANSWER, refs=[span["span"]])
    receipt = done["receipt"]
    ref, = receipt["references"]
    events = (plan, first, seen, second, done)
    require(all(e["task"] == receipt["task"] and e["seq"] == i for i, e in enumerate(events, 1))
            and done["event"] == "terminal" and done["exit"] == 0
            and done["status"] == receipt["status"] == "answered"
            and receipt["base"] == ref["revision"] == plan["base"]
            and receipt["answer"] == ANSWER and ref["path"] == FILE and ref["line"] == 7
            and ref["content"] == span_digest() and ref["from"] == OFFSET
            and ref["to"] == OFFSET + len(LINE.encode())
            and receipt["host_changes"] is False and receipt["unresolved_effects"] == []
            and receipt["provider"] == "session" and receipt["usage"]["decisions"] == 2
            and all(receipt["usage"][k] == 0 for k in
                    ("edits", "checks", "guest_attempts", "api_key_calls", "chatgpt_requests", "codex_invocations")),
            "Expected one cited, read-only answer")
    return receipt


def connect(process):
    def rpc(ident, method, **params):
        message = {"jsonrpc": "2.0", "method": method, "params": params}
        if ident is not None:
            message["id"] = ident
        process.stdin.write(json.dumps(message).encode() + b"\n")
        process.stdin.flush()
        if ident is None:
            return
        line = process.stdout.readline(150 * 1024 + 1)
        require(line.endswith(b"\n") and len(line) <= 150 * 1024, "Missing or oversized reply")
        reply = json.loads(line)
        require(reply["jsonrpc"] == "2.0" and reply["id"] == ident and "error" not in reply,
                "Unexpected MCP response")
        return reply["result"]

    info = rpc(1, "initialize", protocolVersion=PROTOCOL, capabilities={},
               clientInfo={"name": "checkout", "version": "1.0.0"})
    require(info["protocolVersion"] == PROTOCOL and info["serverInfo"]["name"] == "nymcode",
            "Expected the NymCode MCP server")
    rpc(None, "notifications/initialized")
    tools = rpc(2, "tools/list")["tools"]
    require(len(tools) == len(TOOLS) and {t["name"] for t in tools} == TOOLS,
            "Expected four read-only tools")
    ids = iter((3, 4, 5))

    def call(tool, **arguments):
        result = rpc(next(ids), "tools/call", name=tool, arguments=arguments)
        require(not result["isError"], "NymCode declined a tool call")
        content, = result["content"]
        require(content["type"] == "text", "Expected a text result")
        return json.loads(content["text"])["events"]

    return exercise(call)


def review(binary, receipt, **options):
    """Read the same receipt from NymCode after the MCP process has closed."""
    require(re.fullmatch("[0-9a-f]{32}", receipt["task"]), "Invalid task ID")
    saved = subprocess.run([binary, "--bare", "--json", "review", receipt["task"]],
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, timeout=5, **options)
    require(saved.returncode == 0 and saved.stdout.endswith(b"\n"), "Missing stored result")
    terminal = json.loads(saved.stdout.splitlines()[-1])
    require(terminal["event"] == "terminal" and terminal["status"] == "answered"
            and terminal["receipt"] == receipt, "Stored receipt changed")


def run(server):
    with tempfile.TemporaryDirectory(prefix="nymcode-mcp-") as folder:
        home = Path(folder).resolve()
        env = {k: os.environ[k] for k in ("NYMCODE_MANAGED_POLICY", "SystemRoot") if k in os.environ}
        env.update(HOME=str(home), LOCALAPPDATA=str(home), PATH="", TERM="dumb")
        with subprocess.Popen([server["command"], *server["args"]], cwd=home, env=env,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
            timer = Timer(15, process.kill)
            timer.start()
            try:
                receipt = connect(process)
                process.stdin.close()
                require(process.wait(timeout=3) == 0, "NymCode did not exit cleanly")
            finally:
                timer.cancel()
                if process.poll() is None:
                    process.kill()
        review(server["command"], receipt, cwd=home, env=env)
        return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("nymcode", type=Path, help="Path to a trusted nymcode or nymcode.exe")
    parser.add_argument("--config", action="store_true", help="Only print the stdio server definition")
    args = parser.parse_args()
    server = definition(args.nymcode.resolve(strict=True))
    if args.config:
        print(json.dumps(server, indent=2))
        return
    try:
        run(server)
    except (ValueError, KeyError, TypeError, OSError, subprocess.TimeoutExpired) as error:
        raise SystemExit("MCP check failed. Check the executable, policy and bundled checkout.") from error
    print(f"{ANSWER}\n{FILE}:7  {LINE.strip()}\nanswered  |  4 read-only tools  |  checkout untouched")


if __name__ == "__main__":
    main()
