#!/usr/bin/env python3
"""Run a two-decision investigation and review in Bolt's native terminal.

    python3 -EsB scripts/check_chat_agent_addons.py /path/to/bh

Requires Python 3.11+ and Unix sockets. Only synthetic data and local peers
are used. No provider account, guest or installed model is required.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import pty
import secrets
import socket
import subprocess
import tempfile
import termios
import time

import check_agent_addons as demo
from audit_offline import references
from check_chat import PROMPT, receive
from check_chat_addons import snapshot
from check_evidence import digest, require

READY = PROMPT + "› \r\x1b[6C".encode()


def conversation(command, project, env, hidden):
    master, slave = pty.openpty()
    try:
        termios.tcsetwinsize(slave, (24, 90))
        saved = termios.tcgetattr(slave)

        def read():
            try:
                data = receive(master, READY, timeout=15)
            except TimeoutError:
                raise TimeoutError("Missing chat prompt") from None
            require(not any(word in data for word in hidden), "Private content reached chat")
            return data

        def submit(line):
            data = (line + "\r").encode()
            require(os.write(master, data) == len(data), "Short terminal submission")

        with subprocess.Popen(command, cwd=project, env=env, pass_fds=(int(env["BOLT_MCP_FD"]),),
                              stdin=slave, stdout=slave, stderr=slave) as proc:
            try:
                greeting = read()
                submit("/tools")
                tools = read()
                require(b"one read-only call" in tools and b"source.definition" in tools,
                        "Missing launcher connection or selected extension")
                submit(demo.GOAL)
                result = read()
                submit("/tools")
                tools = read()
                require(b"connection used or closed" in tools and b"one read-only call" not in tools,
                        "A spent launcher connection was shown as available")
                submit("/review")
                review = read()
                submit("/exit")
                require(proc.wait(timeout=5) == 0, "Chat exited abnormally")
            finally:
                if proc.poll() is None:
                    proc.kill()
        require(termios.tcgetattr(slave) == saved, "Terminal settings changed after exit")
        return greeting, result, review
    finally:
        os.close(master)
        os.close(slave)


def check_delivery(binary, state, root, env, policy, sent, hidden, transcript):
    journal, = state.glob("*.bolt")
    require(journal.stat().st_size <= 4 * 1024 * 1024, "Unexpected journal size")
    raw = journal.read_bytes()
    require(not any(word in raw for word in hidden), "Private data reached the journal")
    # Detached review gets no launcher descriptor, peer key or live service.
    command = [binary, "--state", state, "--json", "review", journal.stem]
    end, = demo.invoke(command, root, env, 0, hidden)
    r = end["receipt"]
    refs, selection = references(), demo.bindings()
    require(r["schema"] == "bolt.receipt/1" and r["task"] == journal.stem
            and end["status"] == r["status"] == "answered" and r["answer"] == demo.ANSWER
            and r["references"] == refs and r["base"] == refs[0]["revision"]
            and r["provider"] == "local" and r["local"]["model"] == demo.peer.FIXTURE
            and r["local"]["fixture"] is True and r["addons"] == selection
            and r["limits"]["policy_id"] == digest("bolt.managed-policy/1", os.fsencode(policy), policy.read_bytes())
            and r["host_changes"] is False and r["candidate"] is None and not r["unresolved_effects"]
            and journal.read_bytes() == raw, "Review, pins or receipt differ from the chat investigation")
    usage = r["usage"]
    require(len(sent) == usage["local_requests"] == usage["decisions"] == usage["reported_turns"] == 2
            and usage["mcp_requests"] == 1 and all(usage[k] == 0 for k in (
                "api_key_calls", "codex_invocations", "chatgpt_requests", "guest_attempts", "checks", "edits")),
            "Unexpected cost or execution")
    endpoint = r["local"]["endpoint"].encode()
    requests = [("local", digest("bolt.local.request/1", endpoint, req)) for req in sent]
    # The request digest covers the declared field order, which JSON review may reorder.
    call = demo.compact([r["task"], r["base"], selection["mcp"]])
    requests.insert(1, ("mcp", digest("bolt.mcp.request/1", call)))
    demo.audit_journal(raw, r, requests)

    welcome, answer, review = transcript
    visible = [b"review-pricing", b"Extensions read-only", b"Code Mode  read-only", b"handbook.lookup as demo"]
    require(all(part in welcome for part in visible + [b"read       shop/pricing.py", b"0 edits"]),
            "Missing initial grants")
    require(answer.count(b"bytes to authenticated local peer") == 2
            and answer.count(b"Answered") == review.count(b"Answered") == 1
            and answer.partition(b"Answered")[2] == review.partition(b"Answered")[2],
            "Missing model turn or different /review contents")
    cited = [f'{ref["path"]} · line {ref["line"]} · {r["base"][:12]}'.encode() for ref in refs]
    require(all(part in review for part in visible + cited + [r["task"].encode(), demo.ANSWER.encode()]),
            "Missing task, citations or answer in interactive review")


def run(binary, root):
    project, state = root / "project", root / "state"
    source = (demo.EXAMPLE / demo.PRICING).read_bytes()
    path = project / demo.PRICING
    path.parent.mkdir(parents=True)
    path.write_bytes(source)
    original = snapshot(project)
    key = secrets.token_bytes(32)
    hidden = [key.hex().encode(), demo.RULE.encode(), b"Identify which amount each discount applies to.",
              b"const rule = await tools.mcp(", demo.compact({"topic": "shipping"})]
    clean = dict(HOME=str(root), PATH="", LANG="C.UTF-8", TERM="xterm-256color")
    policy = root / "policy.json"
    policy.write_bytes(demo.compact(dict(schema="bolt.policy/1", version=1, projects=[str(project)],
                                         allow=["read", "local", "skills", "code_mode", "extensions", "mcp"],
                                         require_contract=True, seconds=30, memory_mib=1024, max_decisions=2,
                                         max_edits=0, expires_ms=int(time.time()*1000)+120000)))
    env = dict(clean, BOLT_MANAGED_POLICY=str(policy))
    profile, sock = root / "profile.json", root / "peer.sock"
    config = dict(schema="bolt.local/1", model_sha256=demo.peer.FIXTURE, socket=str(sock), memory_mib=128)
    profile.write_bytes(demo.compact(config))
    args = [binary, "--state", state, "chat", "--read", demo.PRICING, "--max-decisions", "2",
            "--provider", "local", "--local-profile", profile, "--skill", demo.SKILL,
            "--code-mode", "--extension", demo.EXTENSION, "--mcp-server", demo.PROFILE]
    sent = []

    def respond(request, _checkpoint):
        action = demo.decide(request, True, len(sent), source)
        sent.append(demo.compact(request))
        return dict(action=action, input_tokens=0, output_tokens=0)

    def serve():
        for _ in range(2):
            conn, _ = listener.accept()
            with conn:
                demo.peer.handle(conn, config, key, respond)

    with socket.socket(socket.AF_UNIX) as listener, demo.handbook(True, clean, root) as fd:
        listener.bind(str(sock))
        listener.listen(1)
        listener.settimeout(6)
        with ThreadPoolExecutor(max_workers=1) as worker:
            future = worker.submit(serve)
            transcript = conversation(args, project, dict(env, **fd, BOLT_LOCAL_SECRET=key.hex()), hidden)
            future.result()
    check_delivery(binary, state, root, env, policy, sent, hidden, transcript)
    require(snapshot(project) == original and path.read_bytes() == source, "Checkout changed")
    print("Chat and review agreed on shop/pricing.py lines 4 and 7")
    print("Two scripted local decisions, one MCP call, selected skill and extension in Code Mode")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="bolt chat ") as tmp:
        run(args.binary.resolve(strict=True), Path(tmp).resolve())


if __name__ == "__main__":
    main()
