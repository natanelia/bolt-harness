#!/usr/bin/env python3
"""Check one file through a trusted nymcode mcp binary before registering a client.

Run with Python 3.9+ using -IS from a trusted installation. On success stdout
contains a reusable stdio server definition. No client profile is accessed.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Timer

VERSION = "2025-11-25"
TOOLS = {"nymcode_start", "nymcode_inspect", "nymcode_discover", "nymcode_finish"}
ANSWER = "The selected line was readable."


class Rejected(ValueError):
    pass


def require(ok, reason):
    if not ok:
        raise Rejected(reason)


def unique(pairs):
    obj = dict(pairs)
    require(len(pairs) == len(obj), "Duplicate response field.")
    return obj


def connect(proc, path, line):
    def rpc(ident, method, **params):
        request = dict(jsonrpc="2.0", method=method, params=params)
        if ident is not None:
            request["id"] = ident
        data = json.dumps(request).encode() + b"\n"
        require(len(data) <= 48*1024, "Request exceeds the MCP size limit.")
        proc.stdin.write(data)
        proc.stdin.flush()
        if ident is None:
            return
        raw = proc.stdout.readline(150*1024 + 1)
        require(raw.endswith(b"\n") and len(raw) <= 150*1024, "Missing or oversized MCP response.")
        reply = json.loads(raw, object_pairs_hook=unique)
        require(reply["jsonrpc"] == "2.0" and type(reply["id"]) is int
                and reply["id"] == ident and "error" not in reply, "Unexpected MCP response.")
        return reply["result"]

    def call(ident, name, **args):
        out = rpc(ident, "tools/call", name=name, arguments=args)
        require(out["isError"] is False, {
            3: "Task refused. Check the project, exact file and managed policy.",
            4: "Line unavailable. Check the line number, file limits and disclosure policy.",
            5: "Citation refused. Check whether the file changed during inspection.",
        }[ident])
        item, = out["content"]
        require(item["type"] == "text", "Unexpected MCP content type.")
        return json.loads(item["text"], object_pairs_hook=unique)["events"]

    info = rpc(1, "initialize", protocolVersion=VERSION, capabilities={},
               clientInfo=dict(name="nymcode-preflight", version="1.0.0"))
    require(info["protocolVersion"] == VERSION and info["serverInfo"]["name"] == "nymcode",
            "Unexpected MCP server or protocol.")
    rpc(None, "notifications/initialized")
    tools = rpc(2, "tools/list")["tools"]
    require(len(tools) == 4 and {t["name"] for t in tools} == TOOLS,
            "Expected exactly four read-only tools.")
    plan, first = call(3, "nymcode_start", goal="Confirm the selected line is readable.", mode="ask")
    only, = plan["selection"]
    require(plan["event"] == "plan" and plan["intent"] == "ask" and plan["limits"]["bare"] is True
            and only["path"] == path and only["editable"] is False and type(only["bytes"]) is int
            and first["event"] == "decision_required",
            "Unexpected source selection.")
    seen, second = call(4, "nymcode_inspect", path=path, query="", start=line, end=line)
    span = seen["result"]
    require(seen["event"] == "observation" and seen["op"] == "inspect" and span["path"] == path
            and span["editable"] is False and type(span["start"]) is int and type(span["end"]) is int
            and span["start"] == span["end"] == line
            and second["event"] == "decision_required", "NymCode did not return the selected line.")
    data = span["text"].encode()
    require(data and b"\n" not in data[:-1], "Expected a single nonempty span.")
    done, = call(5, "nymcode_finish", answer=ANSWER, refs=[span["span"]])

    receipt = done["receipt"]
    ref, = receipt["references"]
    blocked = ("edits", "checks", "guest_attempts", "api_key_calls", "chatgpt_requests", "codex_invocations")
    usage = receipt["usage"]
    digest = hashlib.sha256()
    for part in (b"bolt.span/1", data):
        digest.update(len(part).to_bytes(8, "little"))
        digest.update(part)
    events = (plan, first, seen, second, done)
    require(all(type(e["seq"]) is int and e["seq"] == n and e["task"] == receipt["task"]
                for n, e in enumerate(events, 1))
            and type(usage["decisions"]) is int and usage["decisions"] == 2
            and all(type(usage[k]) is int and usage[k] == 0 for k in blocked)
            and done["event"] == "terminal" and type(done["exit"]) is int and done["exit"] == 0
            and receipt["provider"] == "session"
            and done["status"] == receipt["status"] == "answered" and receipt["answer"] == ANSWER
            and receipt["host_changes"] is False and receipt["unresolved_effects"] == []
            and receipt["base"] == plan["base"] == ref["revision"]
            and ref["path"] == path and ref["line"] == line and ref["content"] == digest.hexdigest()
            and all(type(ref[k]) is int for k in ("line", "from", "to"))
            and 0 <= ref["from"] and ref["to"] - ref["from"] == len(data) and ref["to"] <= only["bytes"],
            "Mismatched citation or receipt.")


def check(binary, base, path, line):
    require(binary.is_absolute() and binary.is_file() and (os.name != "nt" or binary.suffix.lower() == ".exe"),
            "Choose a trusted absolute path to nymcode or nymcode.exe.")
    require(base.is_absolute() and ".." not in base.parts, "Choose an absolute project root.")
    require(path and not path.startswith("-") and "\\" not in path and ":" not in path
            and all(p not in ("", ".", "..") for p in path.split("/")) and line > 0,
            "Select one project-relative path with forward slashes and a positive line number.")
    require(not Path(tempfile.gettempdir()).resolve().is_relative_to(base.resolve(strict=True)),
            "Choose a temporary directory outside the project.")
    args = ["mcp", "--bare", "--base", str(base), "--read", path]
    with tempfile.TemporaryDirectory(prefix="nymcode-mcp-") as folder:
        home = Path(folder).resolve()
        env = {k: os.environ[k] for k in ("NYMCODE_MANAGED_POLICY", "SystemRoot") if k in os.environ}
        env.update(HOME=str(home), LOCALAPPDATA=str(home), PATH="", TERM="dumb")
        with subprocess.Popen([binary, "--state", home/"state", *args], cwd=home, env=env,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            deadline = Timer(15, proc.kill)
            deadline.start()
            try:
                connect(proc, path, line)
                proc.stdin.close()
                require(proc.wait(timeout=3) == 0, "NymCode did not exit cleanly.")
            finally:
                deadline.cancel()
                if proc.poll() is None:
                    proc.kill()
    return dict(command=str(binary), args=args)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--read", required=True)
    parser.add_argument("--line", type=int, default=1)
    opts = parser.parse_args()
    try:
        server = check(opts.binary, opts.base, opts.read, opts.line)
    except Rejected as err:
        raise SystemExit(f"Preflight failed. {err}") from None
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError, subprocess.TimeoutExpired):
        raise SystemExit("Preflight failed. Check the executable, policy, file and selected line.") from None
    print(json.dumps(server, indent=2))


if __name__ == "__main__":
    main()
