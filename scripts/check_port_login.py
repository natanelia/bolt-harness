#!/usr/bin/env python3
"""Feed the CleverLang foreground CLI the Rust harness's synthetic account cases.

Each child gets an empty path, a new PTY and an anonymous socket pair.
Only the loopback browser callback uses TCP. The fixture executable is
linked without the HTTPS transport and cannot be a distribution binary.
"""
import argparse
from email.message import Message
import errno
import io
import json
import os
from pathlib import Path
import pty
import re
import secrets
import select
import signal
import socket
import struct
import subprocess
import tempfile
import termios
import time
from types import SimpleNamespace
from urllib.parse import urlsplit

from check_login import (ASK, AUTH, FIX, ISSUER, KEYS_PATH, LOGIN, MODEL, MODELS,
                         RESOURCE, RESPONSES, REVOKE, SECRET, TOKEN_PATH, Service,
                         callback, controlling_terminal, require, sha)
from chatgpt_server import Handler, encode

HEADER = struct.Struct("<4I")
REPLY = struct.Struct("<2I")
LINK = rb"https://auth\.openai\.com/api/accounts/authorize\?[^\r\n]+\r?\n"
PROMPTS = (b"New Bolt vault passphrase", b"Repeat vault passphrase", b"Unlock Bolt vault")


def take(sock, n):
    data = bytearray()
    while len(data) < n:
        block = sock.recv(n - len(data))
        if not block and not data:
            raise EOFError
        require(block, "Test transport ended inside a frame")
        data += block
    return bytes(data)


def dispatch(sock, server):
    url_size, bearer_size, size, media = HEADER.unpack(take(sock, HEADER.size))
    require(url_size <= 1024 and bearer_size <= 32768 and size <= 131072, "Overlong request")
    url = take(sock, url_size).decode("ascii")
    bearer = take(sock, bearer_size).decode("ascii")
    body = take(sock, size)
    path = urlsplit(url).path
    expected = {ISSUER + p for p in (KEYS_PATH, TOKEN_PATH, REVOKE)}
    expected |= {RESOURCE + p for p in ("/models", "/responses")}
    require(url in expected and media == (2 if path in (TOKEN_PATH, REVOKE) else 0),
            "Unexpected endpoint or input media type")
    server.calls.append(path)
    if path == RESPONSES:
        # Rust's fixture checks the original key set exactly. Independently
        # validate the new bound, then let the original fixture grade the rest.
        data = json.loads(body)
        require(data.pop("max_output_tokens", None) == 4096, "Missing response budget")
        body = encode(data)
    headers = Message()
    headers["Content-Length"] = str(len(body))
    headers["Content-Type"] = "application/x-www-form-urlencoded" if media == 2 else "application/json"
    if bearer:
        headers["Authorization"] = "Bearer " + bearer

    def respond(code, obj, stream=False):
        del stream
        data = obj if isinstance(obj, bytes) else encode(obj)
        sock.sendall(REPLY.pack(code, len(data)) + data)

    handler = SimpleNamespace(path=path, server=server, headers=headers,
                              command="POST" if body else "GET", rfile=io.BytesIO(body),
                              reply=respond, client_address=("127.0.0.1", 0))
    Handler.handle_call(handler)


def interact(binary, args, root, service, mode, returning, phrase, ci=False):
    home, checkout = root/"home", root/"work"
    output = bytearray()
    host, child = socket.socketpair()
    with host, child:
        host.settimeout(5)
        env = dict(HOME=str(home), PATH=str(root/"empty"), TERM="dumb", LANG="C", LC_ALL="C",
                   CODEX_HOME=str(checkout/".codex"), OPENAI_API_KEY=SECRET+"unused",
                   CODEX_API_KEY=SECRET+"unused", BOLT_TEST_CHANNEL=str(child.fileno()))
        if ci:
            env["CI"] = "true"
        master, slave = pty.openpty()
        try:
            command = [binary, "--state", root/"state", *args]
            proc = subprocess.Popen(command, stdin=slave, stdout=slave, stderr=slave, env=env,
                                    cwd=checkout, pass_fds=(child.fileno(),),
                                    preexec_fn=controlling_terminal)
        except BaseException:
            os.close(master)
            raise
        finally:
            os.close(slave)
        child.close()
        connected = True
        sent = 0
        browser = False
        deadline = time.monotonic() + 40
        try:
            while True:
                readers = [master, host] if connected else [master]
                ready, _, _ = select.select(readers, [], [], max(0, deadline - time.monotonic()))
                require(ready and time.monotonic() < deadline, "Stalled account trial")
                if host in ready:
                    try:
                        dispatch(host, service)
                    except EOFError:
                        connected = False
                if master not in ready:
                    continue
                try:
                    data = os.read(master, 4096)
                except OSError as e:
                    if e.errno == errno.EIO:
                        break
                    raise
                if not data:
                    break
                output.extend(data)
                require(len(output) <= 256 * 1024, "Unexpected terminal volume")
                link = re.search(LINK, output)
                if link and not browser:
                    require("login" in args and "status" not in args and not ci, "Unexpected link")
                    browser = True
                    callback(service, link[0].strip().decode("ascii"), mode, returning)
                prompts = sum(output.count(p) for p in PROMPTS)
                if prompts > sent:
                    require(not ci and sent < 2 and not (termios.tcgetattr(master)[3] & termios.ECHO),
                            "Passphrase request outside a private terminal")
                    os.write(master, phrase + b"\n")
                    sent += 1
            code = proc.wait(timeout=4)
            if sent:
                require(termios.tcgetattr(master)[3] & termios.ECHO, "Terminal echo was not restored")
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
            os.close(master)
    for value in (phrase, SECRET.encode(), b"fixture-authorization-code-", b"secret-fixture"):
        require(value not in output, "Disclosed a private field")
    events = [json.loads(line) for line in output.splitlines() if line.startswith(b'{"')]
    require(events and all(row["schema"] == "bolt.event/1" and row["seq"] == i
                           for i, row in enumerate(events, 1)), "Missing or unordered events")
    require(events[-1]["exit"] == code and events[-1]["event"] == "terminal" and
            sum(row["event"] == "terminal" for row in events) == 1, "Invalid terminal event")
    return code, browser, sent, events[-1]


def exercise(binary, root, server, short):
    phrase = secrets.token_hex(20).encode()
    for name in ("work", "empty", "home"):
        (root/name).mkdir(mode=0o700)
    work, results = root/"work", {}
    src = b'export const label = "Grey";\nexport const saved = 42;\n'
    (work/"names.ts").write_bytes(src)
    (work/"excluded.ts").write_text("secret-fixture")
    cases = [dict(name=k, path="names.ts", literal=t, before=b, after=a) for k, t, b, a in
             (("old", "Grey", 1, 0), ("new", "Gray", 0, 1), ("keep", "saved", 1, 1))]
    (work/"cases.json").write_text(json.dumps(dict(kind="text", cases=cases)))
    original = {p.name: p.read_bytes() for p in work.iterdir()}

    def case(name, args, expected, calls=(), *, returning=False, ci=False):
        require(name not in results, "Duplicate trial")
        server.calls.clear()
        server.mode = name
        if "--json" not in args:
            args = [*args, "--json"]
        code, browser, sent, event = interact(binary, args, root, server, name, returning, phrase, ci)
        require(code == expected and list(calls) == server.calls,
                f"{name} expected {expected}, observed {code} with calls {server.calls}")
        require(original == {p.name: p.read_bytes() for p in work.iterdir()}, "Source changed")
        row = dict(exit=code, status=event["status"], calls=server.calls.copy(),
                   prompts=sent, browser=browser)
        results[name] = row
        if "receipt" in event:
            receipt = event["receipt"]
            row["pending"] = len(receipt.get("unresolved_effects", []))
            row["usage"] = {k: receipt["usage"].get(k) for k in
                            ("provider_attempts", "input_tokens", "output_tokens",
                             "cached_input_tokens", "reasoning_tokens")}
            if calls and calls[-1] == RESPONSES and code == 0:
                count = len(calls)
                require(row["usage"] == dict(provider_attempts=count, input_tokens=84*count,
                        output_tokens=12*count, cached_input_tokens=None if name=="no_details" else 5*count,
                        reasoning_tokens=None if name=="no_details" else 3*count),
                        "Usage did not survive the provider boundary")
            if code == 6:
                require(row["pending"] == 1, "Lost unresolved effect")
        print(name, code, len(calls), "fixture requests", flush=True)
        return event

    ready = case("doctor", ["doctor"], 0)["result"]
    require(ready["chatgpt_direct"] and not ready["codex_required"], "CLI dependency")
    first = case("status", ["login", "status"], 4)["result"]
    require(first["login"] == first["state"] == "signed_out" and first["direct"]
            and first["credential_owner"] == "bolt" and all(first[k] is False for k in
            ("inference", "codex_cli", "api_key_route", "mcp")), "Unexpected account")
    case("ci", LOGIN, 2, ci=True)
    require(not (root/"home"/".bolt-clever-auth").exists(), "A probe made a registration")
    case("first", LOGIN, 0, AUTH)
    case("models", ["models"], 0, [MODELS])
    ask = case("grouped", ASK, 0, [RESPONSES, RESPONSES])
    require(ask["status"] == "answered" and ask.get("receipt"), "No grounded answer")
    fix = case("fix", FIX, 0, [RESPONSES])
    require(fix["status"] == "verified" and fix.get("receipt"), "No accepted private patch")
    case("lost", FIX, 6, [RESPONSES])
    if not short:
        case("offline_hint", ["login", "status"], 0)
        case("reenable", [*LOGIN, "--reauthorize"], 0, AUTH, returning=True)
        for mode in ("duplicate_models", "ambiguous_catalog", "unsafe_catalog", "disconnected"):
            case(mode, ["models"], 4, [MODELS])
        case("single", ASK, 0, [RESPONSES, RESPONSES])
        for mode in ("done", "no_details"):
            case(mode, FIX, 0, [RESPONSES])
        for mode in ("changed_final", "different_text", "bad_usage", "bad_reasoning",
                     "missing_end", "premature_done", "wrong_id", "bad_final_id",
                     "sequence_gap", "duplicate", "tool", "repeated_item", "redirect"):
            case(mode, FIX, 6, [RESPONSES])
        case("refusal", FIX, 4, [RESPONSES])
    case("logout", ["logout"], 0, [REVOKE])
    require(case("signed_out", ["login", "status"], 4)["result"]["state"] == "signed_out",
            "Local registration stayed active")
    for p in root.rglob("*"):
        if p.is_file():
            data = p.read_bytes()
            for value in (phrase, SECRET.encode(), b"fixture-authorization-code-"):
                require(value not in data, "Credential persisted unencrypted")
    return results


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("binary", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--short", action="store_true")
    args = ap.parse_args()
    binary = args.binary.resolve(strict=True)
    symbols = subprocess.check_output(["nm", "-g", binary], timeout=10)
    require(b" T bolt_offline_fixture_only\n" in symbols and binary.name == "bh-test-provider",
            "Only the test transport executable is permitted")
    with tempfile.TemporaryDirectory(prefix="bolt-provider-trial-", dir="/tmp") as d:
        with Service() as server:
            results = exercise(binary, Path(d), server, args.short)
    doc = dict(schema="bolt.port-accounts/1", binary_sha256=sha(binary),
               offline=True, https=False, short=args.short, results=results)
    with args.out.open("x") as f:
        json.dump(doc, f, indent=2, sort_keys=True)
        f.write("\n")


if __name__ == "__main__":
    main()
