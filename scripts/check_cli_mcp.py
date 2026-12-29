#!/usr/bin/env python3
"""Check offline MCP discovery on Linux x86-64, without a prompt or tool call.

Supply one or more trusted executables. Each runs with a disposable home in a
fresh network namespace. Pi requires the staged npm entrypoint and --node.
"""
import argparse
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import tempfile

SCRIPT = "/mcp-compat.py"
PYTHON = "/usr/bin/python3.13"
PEER = [PYTHON, "-ISB", SCRIPT, "--peer"]
TRACE = Path("/tmp/mcp.trace")
HANDSHAKE = ["initialize", "notifications/initialized", "tools/list", "listed"]
TOOL = dict(name="lookup", description="An inert synthetic listing.",
            inputSchema={"type": "object", "properties": {}})


def require(ok, message):
    if not ok:
        raise ValueError(message)


def serve():
    """Guest-only fixture. Record method names, never arguments. No invocation path."""
    with TRACE.open("a", buffering=1) as log:
        print("spawn", file=log)
        for _ in range(12):
            line = sys.stdin.buffer.readline(65537)
            if not line:
                return
            require(len(line) <= 65536 and line.endswith(b"\n"), "Invalid request")
            req = json.loads(line)
            method = req["method"]
            allowed = (*HANDSHAKE[:3], "server/discover", "resources/list", "resources/templates/list")
            print(method if method in allowed else "unexpected", file=log)
            require(method in allowed and req["jsonrpc"] == "2.0", "Unexpected method")
            if method == "notifications/initialized":
                continue
            reply = dict(jsonrpc="2.0", id=req["id"])
            if method == "initialize":
                reply["result"] = dict(protocolVersion=req["params"]["protocolVersion"],
                                       capabilities={"tools": {}},
                                       serverInfo={"name": "fixture", "version": "1.0.0"})
            elif method == "server/discover":
                reply["error"] = dict(code=-32601, message="Method not found")
            elif method == "tools/list":
                reply["result"] = {"tools": [TOOL]}
            else:
                reply["result"] = {"resourceTemplates" if "templates" in method else "resources": []}
            print(json.dumps(reply, separators=(",", ":")), flush=True)
            if method == "tools/list":
                print("listed", file=log)


def stdio(arm, cli):
    """Use only the documented local app-server or ACP discovery interface."""
    def send(method, params, ident=None):
        req = dict(jsonrpc="2.0", method=method, params=params)
        if ident is not None:
            req["id"] = ident
        proc.stdin.write(json.dumps(req).encode() + b"\n")
        proc.stdin.flush()
        if ident is None:
            return
        for _ in range(24):
            line = proc.stdout.readline(65537)
            require(line.endswith(b"\n") and len(line) <= 65536, "Missing RPC response")
            reply = json.loads(line)
            if "method" in reply and "id" not in reply:
                continue
            require(reply.get("id") == ident and "method" not in reply, "Unexpected RPC response")
            return reply
        raise ValueError("Too many notifications")

    args = ["app-server", "--stdio"] if arm == "codex" else ["acp", "--stdio", "--disable-telemetry"]
    with subprocess.Popen(cli + args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as proc:
        info = dict(name="fixture", version="1.0.0")
        if arm == "codex":
            send("initialize", dict(clientInfo=info, capabilities={}), 1)["result"]
            send("initialized", {})
            data = send("mcpServerStatus/list", dict(limit=10), 2)["result"]["data"]
            item, = data
            require(item["name"] == "docs" and list(item["tools"]) == ["lookup"], "Missing tool")
        else:
            init = send("initialize", dict(protocolVersion=1, clientInfo=info, clientCapabilities={}), 1)
            require(init["result"]["protocolVersion"] == 1, "Unexpected ACP version")
            server = dict(name="docs", command=PEER[0], args=PEER[1:], env=[])
            error = send("session/new", dict(cwd="/work", mcpServers=[server]), 2)["error"]
            require(error["code"] == -32000 and re.search("authenticat|sign in|login", error["message"], re.I),
                    "Signed-out ACP behavior changed")
        proc.stdin.close()
        require(proc.wait(timeout=3) == 0, "RPC server did not exit cleanly")


def probe(arm, cli):
    signal.alarm(20)
    rows = []

    def run(*args, **opts):
        with tempfile.TemporaryFile() as output:
            subprocess.run([*cli, *args], stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL,
                           check=True, timeout=8, **opts)
            require(output.tell() <= 131072, "Excess CLI output")
            output.seek(0)
            return output.read(131072).decode()

    def record(operation, outcome, live=False):
        trace = TRACE.read_text().splitlines() if TRACE.exists() else []
        TRACE.unlink(missing_ok=True)
        expected = ["spawn", *(["server/discover"] if arm == "claude" else []), *HANDSHAKE]
        if live and arm == "codex":
            require(sorted(trace[len(expected):]) == ["resources/list", "resources/templates/list"],
                    "Unexpected resource probes")
            expected.extend(trace[len(expected):])
        require(trace == (expected if live else []), "Unexpected MCP traffic")
        rows.append(dict(operation=operation, outcome=outcome, trace=trace))

    if arm == "nymcode":
        client, server = socket.socketpair()
        with client, server, subprocess.Popen(PEER, stdin=server, stdout=server) as peer:
            server.close()
            result = json.loads(run("mcp-probe", "--base", "/work", "--json", pass_fds=(client.fileno(),),
                                    env={**os.environ, "NYMCODE_MCP_FD": str(client.fileno())}))["result"]
            client.close()
            require(peer.wait(timeout=2) == 0 and result["server"] == "fixture"
                    and [tool["name"] for tool in result["tools"]] == ["lookup"]
                    and re.fullmatch("[0-9a-f]{64}", result["inventory"]), "Invalid inventory")
        record("mcp-probe", "lookup", True)
    else:
        if arm == "agy":
            stdio(arm, cli)
            record("ACP session/new", "authentication required (-32000)")
        run("mcp", "add", "docs", "--", *PEER)
        record("mcp add", "registered")
        if arm == "pi":
            result = json.loads(run("mcp", "list", "--json"))
            item, = result["servers"]
            require(not result["errors"] and item["name"] == "docs" and item["state"] == "connected"
                    and item["tools"] == ["lookup"], "Missing Pi tool")
            record("mcp list --json", "lookup", True)
        elif arm == "claude":
            for args in [("list",), ("get", "docs")]:
                text = run("mcp", *args)
                require("docs:" in text and "✔ Connected" in text, "Missing health result")
                record("mcp " + " ".join(args), "connected", True)
        elif arm == "agy":
            text = run("mcp", "list")
            require(re.search(r"(?m)^docs\s+stdio\s+enabled\s+", text) and SCRIPT in text, "Missing config")
            record("mcp list", "enabled")
        elif arm == "codex":
            for args in [("list",), ("get", "docs")]:
                data = json.loads(run("mcp", *args, "--json"))
                item = data[0] if args == ("list",) else data
                require(item["name"] == "docs" and item["enabled"]
                        and item["transport"]["args"] == PEER[1:], "Missing config")
                record("mcp " + " ".join(args) + " --json", "enabled")
            stdio(arm, cli)
            record("app-server mcpServerStatus/list", "lookup", True)
    print(json.dumps(rows))


def main():
    import bench_cli as bench
    parser = argparse.ArgumentParser(description=__doc__)
    for name in (*bench.ARMS, "node"):
        parser.add_argument("--" + name, type=Path)
    args = parser.parse_args()
    if bool(args.pi) != bool(args.node) or not any(getattr(args, a) for a in bench.ARMS):
        parser.error("Supply at least one CLI, and pair --pi with --node")
    bench.subreaper()
    for arm in bench.ARMS:
        path = getattr(args, arm)
        if not path:
            continue
        argv = bench.sandbox(arm, path, node=args.node if arm == "pi" else None)
        status, out, err = bench.isolated([*argv, "--version"])
        require(status == 0, f"{arm} version failed")
        _, version = bench.response(arm, "--version", out, err)
        row = dict(arm=arm, version=version, sha256=bench.digest(path))
        sep = argv.index("--")
        if arm == "pi":
            status, out, err = bench.isolated([*argv[:sep+1], "/app/node", "--version"])
            require(status == 0 and not err and re.fullmatch("v" + bench.SEMVER, out.decode().strip()),
                    "Invalid Node version")
            row.update(node=out.decode().strip(), node_sha256=bench.digest(args.node),
                       tree_sha256=bench.modules(path)["sha256"])
        guest = argv[:sep] + ["--ro-bind", str(Path(__file__).resolve()), SCRIPT]
        for lib in (PYTHON, "/usr/lib/python3.13", "/lib/x86_64-linux-gnu/libz.so.1",
                    "/lib/x86_64-linux-gnu/libexpat.so.1"):
            guest.extend(["--ro-bind", lib, lib])
        status, out, err = bench.isolated([*guest, "--", PYTHON, "-ISB", SCRIPT, arm, *argv[sep+1:]])
        require(status == 0 and not err, f"{arm} MCP behavior changed or sandbox failed")
        print(json.dumps(dict(**row, checks=json.loads(out)), separators=(",", ":")), flush=True)


if __name__ == "__main__":
    if __file__ != SCRIPT:
        main()
    elif sys.argv[1:] == ["--peer"]:
        serve()
    else:
        probe(sys.argv[1], sys.argv[2:])
