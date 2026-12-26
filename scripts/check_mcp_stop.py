#!/usr/bin/env python3
"""Stop real bh sessions on either side of tools/call, then inspect their journals.

Run python3 -EsB scripts/check_mcp_stop.py /path/to/bh [--out report.json].
Linux or macOS. Only local socketpairs and the scripted session provider.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import signal
import socket
import struct
import subprocess
import tempfile
import time
import zlib

import check_mcp_client as m
from check_evidence import require

STATUS = {**m.STATUS, 130: "cancelled"}
# Stop at tools/list while the inventory is withheld, or at tools/call before
# acknowledging it. The same pending intent survives a crash at either point.
# (intervention, observed call, process return code, durable settlement)
CASES = [
    ("interrupt", False, 130, "Cancelled"),
    ("interrupt", True, 6, None),
    ("code-interrupt", True, 6, None),
    ("kill", False, -signal.SIGKILL, None),
    ("kill", True, -signal.SIGKILL, None),
    ("revoke", False, 2, "Blocked"),
    ("revoke", True, 2, "observed"),
    ("revoke-lost", True, 6, None),
]


@contextmanager
def launch(command, env, project):
    child, peer = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    with child, peer, tempfile.TemporaryFile() as output:
        peer.settimeout(7)
        fd = child.fileno()
        with subprocess.Popen(command, cwd=project, pass_fds=(fd,), stdin=subprocess.PIPE,
                              stdout=output, stderr=subprocess.PIPE,
                              env=dict(env, BOLT_MCP_FD=str(fd))) as proc:
            child.close()
            try:
                with peer.makefile("rb") as incoming:
                    yield proc, incoming, peer, output
                    require(incoming.read(1) == b"", "Unexpected extra MCP traffic or retry")
            finally:
                if proc.poll() is None:
                    proc.kill()


def stop(proc, incoming, peer, state, policy, action, called):
    mode = "code" if action == "code-interrupt" else "direct"
    proc.stdin.write(m.compact(m.actions(mode)[0]) + b"\n")
    proc.stdin.flush()
    boundary = 3 if called else 2
    for i in range(boundary + 1):
        line = incoming.readline(65537)
        require(len(line) <= 65536 and line.endswith(b"\n"), "Missing or incomplete MCP frame")
        req = json.loads(line, object_pairs_hook=m.unique)
        require(req["jsonrpc"] == "2.0" and req["method"] == m.METHODS[i]
                and req.get("id") == m.IDS[i], "Unexpected MCP dispatch sequence")
        if i == 0:
            effect = m.visible_intent(state, set())
            result = m.INITIALIZE
        elif i == 1:
            continue
        elif i == 2:
            result = {"tools": [m.tool()]}
        else:
            require(req["params"] == {"name": "lookup", "arguments": m.ARGS}, "Wrong tool invocation")
            result = {"content": [{"type": "text", "text": m.ADVICE}], "isError": False}
        if i == boundary:
            if not action.startswith("revoke"):
                proc.send_signal(signal.SIGKILL if action == "kill" else signal.SIGINT)
                break
            rules = json.loads(policy.read_bytes())
            rules["allow"].remove("mcp")
            policy.write_bytes(m.compact(rules))
            if action == "revoke-lost":
                peer.shutdown(socket.SHUT_WR)
                break
        peer.sendall(m.compact(dict(jsonrpc="2.0", id=req["id"], result=result)) + b"\n")
    return effect


def finish(proc, output, task, code):
    _, err = proc.communicate(timeout=3)
    output.seek(0)
    return parse(output.read(1024 * 1024 + 1), err, proc.returncode, task, code)


def parse(data, err, actual, task, code):
    require(actual == code and not err and len(data) <= 1024 * 1024,
            f"Expected exit {code}, got {actual} or unexpected output")
    require(m.ADVICE.encode() not in data and m.INSTRUCTIONS.encode() not in data, "Peer data released")
    events = [json.loads(row, object_pairs_hook=m.unique) for row in data.splitlines()]
    require(events and all(e["schema"] == "bolt.event/1" and e.get("task") == task and e["seq"] == i
                           and (e["event"] == "terminal") == (code >= 0 and i == len(events))
                           for i, e in enumerate(events, 1)), "Missing, reordered or spurious terminal")
    if code >= 0:
        require(events[-1]["exit"] == code and events[-1]["status"] == STATUS[code], "Wrong verdict")
    return events


def audit(raw, effect, settlement, killed):
    # Revoked tasks withhold their receipts and recovery projections. Check the
    # private ledger independently without restoring the revoked permission.
    require(all(text not in raw for text in (m.ADVICE.encode(), m.INSTRUCTIONS.encode(), m.compact(m.ARGS))),
            "Journal retained private peer data")
    rows, previous = [], bytes(32)
    while raw:
        magic, seq, size, link = struct.unpack_from("<4sII32s", raw)
        frame, raw = raw[:size+48], raw[size+48:]
        require(magic == b"BH3\0" and link == previous and seq == len(rows)+1 and len(frame) == size+48
                and zlib.crc32(frame[:-4]) == int.from_bytes(frame[-4:], "little"), "Broken journal chain")
        rows.append(json.loads(frame[44:-4], object_pairs_hook=m.unique))
        previous = hashlib.sha256(frame).digest()
    expected = ["start", "intent"]
    if settlement:
        expected.append("settled")
    if not killed:
        expected.extend(["prepared", "delivery"])
    require([row["event"] for row in rows] == expected and rows[1]["effect"] == effect,
            "Missing or repeated intent, incorrect settlement or unexpected delivery")
    if settlement:
        require(rows[2]["effect"] == effect and rows[2]["outcome"] == settlement, "Wrong effect settlement")
    return expected


def exercise(binary, root, action, called, code, settlement):
    project, state = root / m.CHECKOUT, root / "state"
    project.mkdir()
    (project / "a.py").write_bytes(m.SOURCE)
    profile, policy = root / "profile.json", root / "managed.json"
    profile.write_bytes(m.selection(m.probe_result()["inventory"]))
    profile.chmod(0o600)
    env = dict(HOME=str(root), PATH="", LANG="C.UTF-8", TERM="dumb")
    revoked, killed, pending = action.startswith("revoke"), action == "kill", settlement is None
    if revoked:
        rules = dict(schema="bolt.policy/1", version=1, expires_ms=int(time.time()*1000)+300000,
                     projects=[str(project)], require_contract=True, allow=["read", "session", "mcp"],
                     seconds=30, memory_mib=1024, max_edits=0, max_decisions=4)
        policy.write_bytes(m.compact(rules))
        policy.chmod(0o600)
        env["BOLT_MANAGED_POLICY"] = str(policy)
    cmd = [binary, "--state", state, "--json"]
    ask = [*cmd, "ask", "Where is the price defined?", "--base", project, "--read", "a.py",
           "--provider", "session", "--mcp-server", profile]
    if action == "code-interrupt":
        ask.append("--code-mode")
    with launch(ask, env, project) as (proc, incoming, peer, output):
        effect = stop(proc, incoming, peer, state, policy, action, called)
        journal, = state.glob("*.bolt")
        task = journal.stem
        events = finish(proc, output, task, code)
    require([e["event"] for e in events] == ["plan", "decision_required"] + ([] if killed else ["terminal"]),
            "Interrupted exchange advanced the session")
    last = events[-1]
    if revoked:
        require("Managed policy" in last["reason"] and "receipt" not in last and "result" not in last,
                "Revoked result disclosed")
    elif not killed:
        require(m.check_receipt(last, pending) == ([effect] if pending else [])
                and any(r["status"] == "cancelled" for r in last["receipt"]["reasons"]),
                "Lost cancellation or pending effect")
    raw = journal.read_bytes()
    kinds = audit(raw, effect, settlement, killed)
    target = root / "export"
    codes = dict(review=130, recover=0, export=2) if not pending else dict(review=6, recover=6, export=6)
    if revoked:
        codes = dict(review=2, recover=2, export=2)
    for op, expected in codes.items():
        args = [*cmd, op, task] + (["--out", target] if op == "export" else [])
        # Replay commands reject even a fresh descriptor before opening a task.
        # Check the peer saw zero bytes, then restart normally without a peer.
        with launch(args, env, project) as (proc, _, _, output):
            denied = finish(proc, output, None, 2)[-1]
            require("inherited MCP connection" in denied["reason"], "Wrong reason for replay denial")
        run = subprocess.run(args, cwd=project, env=env, stdin=subprocess.DEVNULL,
                             capture_output=True, timeout=3)
        saved = parse(run.stdout, run.stderr, run.returncode, task, expected)[-1]
        if revoked:
            require("policy" in saved["reason"] and "receipt" not in saved and "result" not in saved,
                    "Restart revived a revoked permission")
        elif op == "review":
            if killed:
                require(effect in saved["reason"] and "receipt" not in saved, "Review lost the open intent")
            else:
                require(saved["receipt"] == last["receipt"], "Review changed the receipt")
        elif op == "recover":
            result = saved["result"]
            outstanding = dict(effect=effect, operation="mcp", reserved_microusd=None) if pending else None
            require(result["schema"] == "bolt.recovery/1" and result["task"] == task and not result["current"]
                    and result["effects_replayed"] == result["grants_restored"] == 0
                    and result["pending"] == outstanding and result["recorded"] == last.get("status")
                    and result["state"] == ("incomplete" if killed else "complete")
                    and [e["kind"] for e in result["events"]] == kinds, "Recovery lost or replayed an effect")
        require(not target.exists() and journal.read_bytes() == raw and list(state.glob("*.bolt")) == [journal],
                "Restart wrote an artifact or changed task history")
    require(list(project.iterdir()) == [project / "a.py"] and (project / "a.py").read_bytes() == m.SOURCE,
            "Project changed")
    return dict(exit=code, status=last.get("status"), tool_calls=int(called), pending=pending,
                settlement=settlement, restart_exits=codes, restart_messages=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--out", type=Path, help="Optional new JSON report path")
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    cases = {}
    for action, called, code, settlement in CASES:
        name = action + ("-after-call" if called else "-before-call")
        print(name, end=" ", flush=True)
        with tempfile.TemporaryDirectory(prefix="bolt-mcp-stop-") as tmp:
            row = exercise(binary, Path(tmp).resolve(), action, called, code, settlement)
        print(row["status"] or "no terminal", "pending" if row["pending"] else "settled")
        cases[name] = row
    if args.out:
        identity = hashlib.sha256()
        with binary.open("rb") as stream:
            while chunk := stream.read(65536):
                identity.update(chunk)
        report = dict(schema="bolt.mcp-stop/1", binary=identity.hexdigest(), cases=cases,
                      driver=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                      fixture=hashlib.sha256(Path(m.__file__).read_bytes()).hexdigest(),
                      scope="Scripted session and local Unix socketpairs. No model or network service.")
        with args.out.open("x") as out:
            json.dump(report, out, indent=2)
            out.write("\n")


if __name__ == "__main__":
    main()
