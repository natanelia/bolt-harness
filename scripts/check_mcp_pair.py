#!/usr/bin/env python3
"""Test a read-only Bolt MCP client against a second copy of the same trusted binary.

Linux or macOS, Python 3.11+. Run python3 -ISB scripts/check_mcp_pair.py /absolute/path/to/bh [--out pair.json].
The attached client receives fixed decisions over stdin. Neither side runs a
model, calls a network service, executes project files or has an edit grant.
A one-call client can request a focused preview. It cannot finish the
server's own task. Check that cancellation separately from the local answer.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile

LOCAL = ("invoice.py", "subtotal_cents = 2400\n")
REMOTE = ("fees.py", "delivery_cents = 550\n")
TOOLS = ("bolt_start", "bolt_inspect", "bolt_discover", "bolt_finish")
FOCUS = dict(goal="Where is the delivery fee?", mode="ask", focus="fees.py:1")
ANSWER = "The subtotal is in subtotal_cents."
ACTIONS = (dict(op="run", name="mcp", input='{"name":"fees"}'),
           dict(op="inspect", path=LOCAL[0], start=1, end=1),
           dict(op="finish", answer=ANSWER, refs=["s1"]))
STATUS = {0: "answered", 2: "blocked", 130: "cancelled"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def compact(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True).encode()


def digest(domain, data):
    h = hashlib.sha256()
    for chunk in (domain.encode(), data):
        h.update(len(chunk).to_bytes(8, "little"))
        h.update(chunk)
    return h.hexdigest()


def events(rows, kinds):
    require([r["event"] for r in rows] == kinds and all(
        r["schema"] == "bolt.event/1" and r["seq"] == i and r.get("task") == rows[0].get("task")
        for i, r in enumerate(rows, 1)), "Unexpected event sequence")


def result(child, code):
    require(child.returncode == code and not child.stderr and child.stdout.endswith(b"\n")
            and len(child.stdout) <= 256 * 1024, f"Unexpected client exit {child.returncode}, expected {code}")
    rows = [json.loads(line) for line in child.stdout.splitlines()]
    last = rows[-1]
    require(last["event"] == "terminal" and last["exit"] == code and last["status"] == STATUS[code],
            "Inconsistent terminal status")
    return rows


def exchange(bh, root, env, name, profile=None):
    peer, project = root / "service", root / "client"
    ss, cs = root / (name + "-service"), root / (name + "-client")
    server = [bh, "mcp", "--bare", "--state", ss, "--base", peer, "--read", REMOTE[0]]
    client = [bh, "--bare", "--state", cs, "--json"]
    payload = b""
    if profile is None:
        client += ["mcp-probe", "--base", project]
    else:
        client += ["ask", "Where is the subtotal?", "--base", project, "--read", LOCAL[0],
                   "--provider", "session", "--mcp-server", profile, "--max-decisions", "3"]
        payload = b"".join(compact(a) + b"\n" for a in ACTIONS)

    left, right = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    with left, right:
        service = subprocess.Popen(server, env=env, cwd=peer, stdin=left, stdout=left, stderr=subprocess.PIPE)
        try:
            left.close()
            fd = right.fileno()
            with subprocess.Popen(client, pass_fds=(fd,), env=dict(env, BOLT_MCP_FD=str(fd)),
                                  cwd=project, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE) as process:
                right.close()
                try:
                    out, err = process.communicate(payload, timeout=10)
                except BaseException:
                    process.kill()
                    process.communicate()
                    raise
                reply = subprocess.CompletedProcess(client, process.returncode, out, err)
            diagnostics = service.communicate(timeout=5)[1]
            require(service.returncode == 0 and not diagnostics, "MCP server did not close cleanly")
        finally:
            if service.poll() is None:
                service.kill()
                service.communicate()
    for folder, (path, body) in [(peer, REMOTE), (project, LOCAL)]:
        require({p.name: p.read_bytes() for p in folder.iterdir()} == {path: body.encode()},
                "A fixture changed")
    return reply, ss, cs


def review(bh, root, env, state, code, task, requests):
    require(re.fullmatch(r"[0-9a-f]{32}", task) and
            list(state.glob("*.bolt")) == [state / (task + ".bolt")], "Unexpected task inventory")
    child = subprocess.run([bh, "--state", state, "--bare", "review", task, "--json"],
                           cwd=root, env=env, input=b"", capture_output=True, timeout=5)
    terminal = result(child, code)[-1]
    rec = terminal["receipt"]
    usage = rec["usage"]
    require(terminal["task"] == task == rec["task"] and rec["status"] == STATUS[code]
            and rec["schema"] == "bolt.receipt/1" and rec["provider"] == "session"
            and rec["host_changes"] is False and rec["candidate"] is None and not rec["unresolved_effects"]
            and usage.get("mcp_requests", 0) == requests and usage.get("local_requests", 0) == 0
            and all(usage[k] == 0 for k in ("api_key_calls", "chatgpt_requests", "codex_invocations",
                                            "guest_attempts", "checks", "edits")),
            "Unexpected task, effects or usage")
    return rec


def check_line(entry, fixture):
    path, text = fixture
    require(entry["result"] == dict(base="r0", editable=False, end=1, more=False, new_file=False,
                                    path=path, span="s1", start=1, text=text), "Unexpected source line")


def summary(receipt):
    # Exclude task IDs, paths, source, arguments and service output.
    return dict(status=receipt["status"], host_changes=receipt["host_changes"],
                unresolved=len(receipt["unresolved_effects"]),
                mcp_requests=receipt["usage"].get("mcp_requests", 0),
                citations=[r["content"] for r in receipt["references"]])


def exercise(bh, root):
    env = dict(HOME=str(root), PATH="", LANG="C.UTF-8", TERM="dumb", TMPDIR=str(root))
    if "BOLT_MANAGED_POLICY" in os.environ:
        env["BOLT_MANAGED_POLICY"] = os.environ["BOLT_MANAGED_POLICY"]
    for folder, (name, source) in [("service", REMOTE), ("client", LOCAL)]:
        (root / folder).mkdir()
        (root / folder / name).write_bytes(source.encode())

    probe, ss, cs = exchange(bh, root, env, "probe")
    rows = result(probe, 0)
    events(rows, ["terminal"])
    inventory = rows[0]["result"]
    pin = inventory["inventory"]
    require(inventory["server"] == "bolt" and inventory["protocol"] == "2025-11-25"
            and re.fullmatch(r"[0-9a-f]{64}", pin)
            and tuple(t["name"] for t in inventory["tools"]) == TOOLS
            and inventory["tools"][0]["input_schema"]["properties"]["mode"]["enum"] == ["ask"]
            and not ss.exists() and not cs.exists(), "Unexpected discovery, capabilities or task state")

    # Only this synthetic test derives a selection from the same trusted
    # binary. A real external service needs an independently reviewed pin.
    changed = ("0" if pin[0] != "0" else "1") + pin[1:]
    cases = {}
    for label, selected, code in [("mismatch", changed, 2), ("selected", pin, 0)]:
        profile = root / (label + ".json")
        profile.write_bytes(compact(dict(schema="bolt.mcp/1", name="fees", principal="developer",
                                         inventory=selected, tool="bolt_start", arguments=FOCUS,
                                         description="Look up the delivery fee.", read_only=True)))
        profile.chmod(0o600)
        child, ss, cs = exchange(bh, root, env, label, profile)
        rows = result(child, code)
        events(rows, ["plan", "decision_required"] + ["observation", "decision_required"] *
               (0 if code else 2) + ["terminal"])
        rec = review(bh, root, env, cs, code, rows[0]["task"], 1)
        binding = rec["addons"]["mcp"]
        require(rec == rows[-1]["receipt"] and binding["inventory"] == selected
                and binding["id"] == digest("bolt.mcp.selection/1", profile.read_bytes())
                and binding["tool"] == "bolt_start" and binding["name"] == "fees"
                and binding["arguments_id"] == digest("bolt.mcp.arguments/1", compact(FOCUS)),
                "Changed receipt or binding")
        saved = (cs / (rec["task"] + ".bolt")).read_bytes()
        require(all(marker not in saved and marker not in compact(rec)
                    for marker in (b"delivery_cents", b"fees.py", b"Where is the delivery fee?")),
                "Client retained advisory bytes or raw peer arguments")
        cases[label] = dict(client=summary(rec), exit=child.returncode, selection=binding["id"],
                            service=None, preview_calls=0)
        if code:
            require(not ss.exists() and not rec["references"] and not rec["answer"]
                    and any("inventory changed" in item["reason"] for item in rec["reasons"]),
                    "Changed inventory launched a task or gave the wrong rejection")
            continue

        advisory = rows[2]["result"]
        require(advisory["advisory"] is True and advisory["tool"] == "mcp" and advisory["calls"] == 1,
                "Unexpected MCP result")
        nested = json.loads(advisory["value"])["events"]
        events(nested, ["plan", "observation", "decision_required"])
        check_line(nested[1], REMOTE)
        check_line(rows[4], LOCAL)
        require(nested[0]["task"] != rec["task"] and nested[0]["base"] != rec["base"]
                and nested[0]["intent"] == "ask" and nested[-1]["allowed"] == ["inspect", "discover", "finish"],
                "Unexpected service task or grants")
        remote = review(bh, root, env, ss, 130, nested[0]["task"], 0)
        cases[label].update(service=summary(remote), preview_calls=advisory["calls"])
        require(remote["base"] == nested[0]["base"] and not remote["answer"] and not remote["references"],
                "The advisory preview became a completed service answer")
        # Both tasks issued s1. The client must cite its own approved bytes.
        data = LOCAL[1].encode()
        require(rec["answer"] == ANSWER and rec["references"] == [{
            "path": LOCAL[0], "line": 1, "revision": rec["base"], "from": 0, "to": len(data),
            "content": digest("bolt.span/1", data)}], "Client cited the wrong scope")
    print(f"bolt {inventory['version']} | MCP {inventory['protocol']} | {', '.join(TOOLS)}")
    print("Mismatched inventory blocked before a server task. Selected preview returned fees.py:1.")
    print("Client answered from invoice.py:1. Service task cancelled on close. Both projects unchanged.")
    return dict(schema="bolt.mcp-pair-fixture/1", platform=sys.platform, cases=cases,
                inventory=pin, protocol=inventory["protocol"], version=inventory["version"],
                tools=list(TOOLS), projects_unchanged=True)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("bh", type=Path, help="Path to the single trusted Bolt executable")
    cli.add_argument("--out", type=Path, help="Write a new sanitized local report")
    args = cli.parse_args()
    binary, driver = args.bh.resolve(strict=True), Path(__file__).resolve()
    if args.out:
        os.umask(0o077)
        before = sha(binary), sha(driver)
    with tempfile.TemporaryDirectory(prefix="bolt-pair-") as tmp:
        record = exercise(binary, Path(tmp).resolve())
    if args.out:
        require(before == (sha(binary), sha(driver)), "Executable or driver changed during capture")
        record.update(binary=before[0], driver=before[1])
        with args.out.open("x") as stream:
            json.dump(record, stream, sort_keys=True, indent=2)
            stream.write("\n")
