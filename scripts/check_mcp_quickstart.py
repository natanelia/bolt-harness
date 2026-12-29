#!/usr/bin/env python3
"""Check offline MCP discovery on Linux x86-64, without a model or account.

Supply one or more trusted executables. Each runs with a disposable home in a
fresh network namespace. Pi requires the staged npm entrypoint and --node.
Checks actual registration and removal, then read-only calls directly,
through Codex's app-server, and via offline Messages fixtures in Pi and
Claude Code. Antigravity checks only its saved registration.
"""
import argparse
import json
from pathlib import Path
import re
import runpy
import signal
import subprocess
import sys
import tempfile

SCRIPT = "/mcp-quickstart.py"
DEMO = "/app/NymCode demo/integrations/mcp/checkout.py"
BINARY = "/app/NymCode demo/nymcode"
EXAMPLE = "/app/NymCode demo/examples/checkout"
NAME = "nymcode-demo"
PYTHON = "/usr/bin/python3.13"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def commands(arm, server):
    """Argument vectors for the three documented commands, with no shell."""
    exposure = ["--exposure", "direct"] if arm == "pi" else []
    scope = ["--scope", "local"] if arm == "claude" else []
    check = {"codex": ["get", NAME, "--json"], "claude": ["get", NAME],
             "pi": ["list", "--json"], "agy": ["list"]}
    return (["mcp", "add", NAME, *exposure, "--", server["command"], *server["args"]],
            ["mcp", *check[arm]], ["mcp", "remove", NAME, *scope])


def codex_session(cli, demo):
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

    args = ["--no-daemon", "app-server", "--stdio"]
    with subprocess.Popen(cli + args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as proc:
        info = dict(name="fixture", version="1.0.0")
        send("initialize", dict(clientInfo=info, capabilities={"experimentalApi": True}), 1)["result"]
        send("initialized", {})
        opened = send("thread/start", dict(cwd="/work", ephemeral=True, sandbox="read-only",
                                            approvalPolicy="never"), 2)["result"]
        thread = opened["thread"]["id"]
        details = dict(threadId=thread, serverName=NAME, detail="full")
        item, = send("mcpServerStatus/list", details, 3)["result"]["data"]
        require(item["name"] == NAME and set(item["tools"]) == demo["TOOLS"], "Wrong NymCode tools")
        ids = iter((4, 5, 6))

        def call(tool, **arguments):
            params = dict(threadId=thread, server=NAME, tool=tool, arguments=arguments)
            result = send("mcpServer/tool/call", params, next(ids))["result"]
            require(not result.get("isError"), "NymCode call failed")
            text, = result["content"]
            return json.loads(text["text"])["events"]

        receipt = demo["exercise"](call)
        ack = send("thread/unsubscribe", dict(threadId=thread), 7)
        require(ack["result"]["status"] == "unsubscribed", "Thread was not released")
        proc.stdin.close()
        # The app-server may spend several seconds releasing its helpers.
        require(proc.wait(timeout=10) == 0, "RPC server did not exit cleanly")
    return receipt


def quickstart(arm, cli):
    signal.alarm(20)

    def run(*args):
        with tempfile.TemporaryFile() as output:
            subprocess.run([*cli, *args], stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL,
                           check=True, timeout=8)
            require(output.tell() <= 131072, "Excess CLI output")
            output.seek(0)
            return output.read(131072).decode()

    demo = runpy.run_path(DEMO)
    server = demo["definition"](BINARY)
    require(str(demo["CHECKOUT"]) == EXAMPLE, "Unexpected checkout path")
    answered = dict(outcome="answered", citation="shop/pricing.py:7", receipt_match=True)
    if arm == "nymcode":
        demo["run"](server)
        return [dict(operation="stdio", **answered)]

    args = [server["command"], *server["args"]]
    add, check, remove = commands(arm, server)
    run(*add)
    text = run(*check)
    rows = [dict(operation="mcp add", outcome="registered")]
    if arm == "codex":
        item = json.loads(text)
        require(item["name"] == NAME and item["enabled"] and item["transport"]["type"] == "stdio"
                and all(item["transport"][k] == v for k, v in server.items()), "Missing NymCode config")
        rows.append(dict(operation="mcp get --json", outcome="enabled"))
        receipt = codex_session(cli, demo)
        demo["review"](BINARY, receipt)
        rows.append(dict(operation="app-server", tools=sorted(demo["TOOLS"]), **answered))
    elif arm == "pi":
        result = json.loads(text)
        item, = result["servers"]
        require(not result["errors"] and item["name"] == NAME and item["state"] == "connected"
                and item["exposure"] == "direct" and item["transport"] == " ".join(args)
                and sorted(item["tools"]) == sorted(demo["TOOLS"]), "Missing Pi tools")
        rows.append(dict(operation="mcp list --json", outcome="connected", tools=sorted(item["tools"])))
    elif arm == "claude":
        require(NAME + ":" in text and "✔ Connected" in text and "Command: " + BINARY in text
                and "Args: " + " ".join(args[1:]) in text, "Missing NymCode health result")
        rows.append(dict(operation="mcp get", outcome="connected"))
    elif arm == "agy":
        require(re.search(r"(?m)^nymcode-demo\s+stdio\s+enabled\s+", text)
                and " ".join(args) in text, "Missing NymCode config")
        rows.append(dict(operation="mcp list", outcome="enabled"))
    else:
        raise ValueError("Unsupported client")
    if arm in {"claude", "pi"}:
        result, receipt = runpy.run_path("/mcp-messages.py")["invoke"](arm, demo, run)
        demo["review"](BINARY, receipt)
        rows.append(dict(**result, **answered))
    run(*remove)
    require(NAME not in run("mcp", "list"), "Registration still present")
    return [*rows, dict(operation="mcp remove", outcome="removed")]


def main():
    import bench_cli as bench
    parser = argparse.ArgumentParser(description=__doc__)
    for name in (*bench.ARMS, "node"):
        parser.add_argument("--nymcode" if name == "bolt" else "--" + name, type=Path, required=name == "bolt")
    args = parser.parse_args()
    if bool(args.pi) != bool(args.node):
        parser.error("Pair --pi with --node")
    bench.subreaper()
    for arm in bench.ARMS:
        path = args.nymcode if arm == "bolt" else getattr(args, arm)
        if not path:
            continue
        argv = bench.sandbox(arm, path, node=args.node if arm == "pi" else None)
        status, out, err = bench.isolated([*argv, "--version"])
        require(status == 0, f"{arm} version failed")
        if arm == "bolt":
            arm = "nymcode"
            version = out.decode().strip()
            require(not err and re.fullmatch("nymcode " + bench.SEMVER, version), "Unexpected NymCode version")
        else:
            _, version = bench.response(arm, "--version", out, err)
        row = dict(schema="bolt.mcp-quickstart/1", arm=arm, version=version, sha256=bench.digest(path),
                   driver_sha256=bench.digest(Path(__file__)))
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
        root = Path(__file__).resolve().parents[1]
        demo = root / "integrations/mcp/checkout.py"
        selected = root / "examples/checkout/shop/pricing.py"
        guest.extend(["--ro-bind", str(args.nymcode.resolve(strict=True)), BINARY,
                      "--ro-bind", str(demo), DEMO, "--ro-bind", str(selected), EXAMPLE + "/shop/pricing.py"])
        row.update(server_sha256=bench.digest(args.nymcode), demo_sha256=bench.digest(demo),
                   pricing_sha256=bench.digest(selected))
        if arm in {"claude", "pi"}:
            import bench_read_task
            messages = root / "scripts/mcp_messages.py"
            peer = root / "scripts/read_task_peer.py"
            guest.extend(["--ro-bind", str(messages), "/mcp-messages.py",
                          "--ro-bind", str(peer), "/read-task-peer.py"])
            for lib in bench_read_task.LIBS:
                path = "/lib/x86_64-linux-gnu/" + lib
                guest.extend(["--ro-bind", path, path])
            row.update(messages_sha256=bench.digest(messages), peer_sha256=bench.digest(peer))
        status, out, err = bench.isolated([*guest, "--", PYTHON, "-ISB", SCRIPT, arm, *argv[sep+1:]])
        if status != 0 or err:
            lines = [n.decode() for n in re.findall(rb'File "/mcp-quickstart.py", line (\d+)', err)]
            raise ValueError(f"{arm} check failed at lines {lines} (exit {status}, {len(err)} diagnostic bytes)")
        print(json.dumps(dict(**row, checks=json.loads(out)), separators=(",", ":")), flush=True)


if __name__ == "__main__":
    if __file__ != SCRIPT:
        main()
    else:
        print(json.dumps(quickstart(sys.argv[1], sys.argv[2:])))
