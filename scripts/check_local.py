#!/usr/bin/env python3
"""Verify local peer authentication and dispatch without loading model weights."""
import argparse
import contextlib
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import select
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

LOCAL = Path(__file__).resolve().parents[1] / "integrations" / "local"
sys.path.insert(0, str(LOCAL))
import peer


def suite(exe, path):
    work = path / "work"
    state = path / "tasks"
    work.mkdir()
    label = work / "label.ts"
    original = b"const color = 'Grey';\n"
    label.write_bytes(original)
    (path / "check.json").write_text(json.dumps({"kind": "text", "cases": [
        {"name": "new", "path": "label.ts", "literal": "Gray", "before": 0, "after": 1},
        {"name": "old", "path": "label.ts", "literal": "Grey", "before": 1, "after": 0},
        {"name": "keep", "path": "label.ts", "literal": "const color", "before": 1, "after": 1},
    ]}))
    secret = secrets.token_hex(32)
    env = dict(PATH=os.defpath, HOME=str(path), NYMCODE_LOCAL_SECRET=secret)
    profile = path / "server" / "profile.json"
    start = [exe, "--json", "--state", state]
    checks = []

    def run(name, args, expected, key=secret):
        result = subprocess.run(start + args, cwd=work, env=dict(env, NYMCODE_LOCAL_SECRET=key),
                                capture_output=True, timeout=8, text=True)
        assert result.returncode == expected, (name, result.returncode, result.stdout[-1000:], result.stderr[:200])
        assert secret not in result.stdout + result.stderr
        events = [json.loads(row) for row in result.stdout.splitlines()]
        assert [e["event"] for e in events].count("terminal") == 1
        assert events[-1]["event"] == "terminal" and events[-1]["exit"] == expected
        assert label.read_bytes() == original
        checks.append(name)
        return events[-1]

    def ask(where):
        return ["ask", "Identify this label", "--read", "label.ts", "--provider", "local", "--local-profile", where]

    proc = subprocess.Popen([sys.executable, "-I", LOCAL / "serve.py", path / "server", "--memory-mib", "128", "--fixture"],
                            cwd=path, env=env, stdout=subprocess.PIPE, text=True)
    try:
        assert select.select([proc.stdout], [], [], 5)[0]
        assert proc.stdout.readline().strip() == str(profile)
        status = run("non-inference probe", ["doctor", "--live", "--probe-local", profile], 0)
        assert status["result"]["authenticated"] and not status["result"]["inference"]
        run("bad secret", ask(profile), 4, secrets.token_hex(32))
        run("missing secret", ask(profile), 2, "")
        run("memory denial", ask(profile) + ["--memory-mib", "240"], 3)
        run("missing local profile", ["ask", "question", "--read", "label.ts", "--provider", "local"], 2)
        config = json.loads(profile.read_text())
        (work / "malicious.json").write_bytes(profile.read_bytes())
        run("project profile denied", ask(work / "malicious.json"), 2)
        other = path / "wrong.json"
        other.write_text(json.dumps(dict(config, model_sha256="a" * 64)))
        run("model mismatch", ask(other), 4)
        other.write_text(json.dumps(dict(config, memory_mib=64)))
        run("peer memory mismatch", ask(other), 4)
        answer = run("investigation", ask(profile), 0)["receipt"]
        assert answer["provider"] == "local" and answer["status"] == "answered"
        assert answer["local"]["fixture"] is True
        assert answer["usage"]["local_requests"] == 2 and answer["usage"]["api_key_calls"] == 0
        result = run("private fix", ["fix", "Correct label", "--file", "label.ts", "--provider", "local",
                                     "--local-profile", profile, "--contract", "../check.json"], 0)["receipt"]
        assert result["status"] == "verified" and result["usage"]["checks"] == 2
        assert result["usage"]["local_requests"] == 2
        reviewed = run("replay", ["review", result["task"]], 0)["receipt"]
        assert reviewed["local"] == result["local"] and reviewed["after"] == result["after"]
    finally:
        proc.terminate()
        proc.wait(5)

    key = bytes.fromhex(secret)
    directory = path / "bad"
    directory.mkdir(mode=0o700)
    sockpath = directory / "bad.sock"
    config = dict(config, socket=str(sockpath))
    other.write_text(json.dumps(config))
    seen = []
    ready = threading.Event()
    with contextlib.closing(socket.socket(socket.AF_UNIX)) as listener:
        listener.bind(str(sockpath))
        sockpath.chmod(0o600)
        listener.listen(1)
        listener.settimeout(8)

        def serve():
            for mode in ["unauthenticated", "invalid-tag", "oversized", "torn", "cancel"]:
                conn, _ = listener.accept()
                with conn:
                    conn.settimeout(5)
                    challenge = peer.exact(conn, 32)
                    server = secrets.token_bytes(32)
                    binding = config["model_sha256"].encode("ascii") + struct.pack(">Q", config["memory_mib"])
                    tag = hmac.digest(key, peer.HELLO + challenge + server + binding, "sha256")
                    if mode == "unauthenticated":
                        conn.sendall(server + bytes(32))
                        assert conn.recv(1) == b""
                    else:
                        conn.sendall(server + tag)
                        n, = struct.unpack(">I", peer.exact(conn, 4))
                        peer.exact(conn, n + 32)
                        if mode == "cancel":
                            ready.set()
                            assert conn.recv(1) == b""
                        elif mode == "oversized":
                            conn.sendall(struct.pack(">I", 65537))
                        elif mode == "torn":
                            conn.sendall(struct.pack(">I", 512) + b"torn")
                        else:
                            conn.sendall(struct.pack(">I", 2) + bytes(32) + b"{}")
                    seen.append(mode)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        for name in ["unauthenticated", "invalid-tag", "oversized", "torn"]:
            r = run(name, ask(other), 4)["receipt"]
            assert not r["unresolved_effects"] and r["usage"]["edits"] == 0
        proc = subprocess.Popen(start + ask(other), cwd=work, env=env, stdout=subprocess.PIPE)
        try:
            assert ready.wait(6)
            before = time.monotonic()
            proc.send_signal(signal.SIGINT)
            out = proc.communicate(timeout=2)[0]
            assert proc.returncode == 130 and json.loads(out.splitlines()[-1])["status"] == "cancelled"
            checks.append("cancel")
            print(f"Cancellation to exit took {(time.monotonic() - before)*1000:.1f} ms")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        thread.join(3)
        assert len(seen) == 5
    for file in state.glob("*.nymcode"):
        assert secret.encode() not in file.read_bytes()
    return checks


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    exe = args.binary.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="nymcode-peer-") as tmp:
        checks = suite(exe, Path(tmp))
    print(f"{len(checks)} offline peer checks passed")
    if args.out:
        with args.out.open("x") as f:
            json.dump({"binary": hashlib.sha256(exe.read_bytes()).hexdigest(), "mode": "fixture", "checks": checks}, f)


if __name__ == "__main__":
    main()
