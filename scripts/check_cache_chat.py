#!/usr/bin/env python3
"""Run the project cache preference through a real PTY and synthetic issuer.

The isolated test binary only accepts these fixtures from a private directory.
No real credentials, endpoint, provider usage or inference are involved.
"""
import argparse
import json
import os
from pathlib import Path
import pty
import select
import signal
import subprocess
import tempfile
import termios
import threading
import time

from check_chat_export import type_code
from check_login import (AUTH, LOGIN, MARK, MODEL, PASSPHRASE, RESPONSES, SECRET,
                         Service, controlling_terminal, interact)
from compare import require, tree

SOL = "gpt-6.2-sol"
BP = {"mode": "explicit"}
PROMPT = b"nymcode> "
UNLOCK = b"Unlock the local NymCode vault: "


class CacheService(Service):
    def __init__(self):
        super().__init__()
        self.history = []
        self.policies = []

    def response(self, request):
        # Validate actual bytes before adapting the selected model and content
        # to the existing loopback fixture's string-only response generator.
        require(request["model"] == SOL and len(request["input"]) == 2, "Route drift")
        head, user = request["input"]
        require(head["role"] == "developer" and user["role"] == "user", "Changed authority")
        enabled = "prompt_cache_options" in request
        stable = None
        if enabled:
            require(request.pop("prompt_cache_options") == BP, "Cache options drift")
            policy, = head["content"]
            fixed, tail = user["content"]
            for part, end in ((policy, True), (fixed, True), (tail, False)):
                expected = dict(type="input_text", text=part["text"])
                if end:
                    expected["prompt_cache_breakpoint"] = BP
                require(expected == part and isinstance(part["text"], str), "Wrong breakpoint")
            stable = fixed["text"]
            require(stable.endswith(",") and tail["text"].startswith('"base":'),
                    "Boundary must precede the mutable base")
            head["content"] = policy["text"]
            user["content"] = stable + tail["text"]
        require(isinstance(head["content"], str) and isinstance(user["content"], str),
                "Unrecognized message format")
        ctx = json.loads(user["content"])
        require("cache-sample" not in head["content"] and "names.ts" not in head["content"],
                "User data crossed into policy")
        access = ctx["permissions"]
        sandbox = "cache-sample 6 " in ctx["goal"]
        require("cache-sample" in ctx["goal"] and access["live"] == sandbox
                and access.get("sandboxed", False) == sandbox and not access["host_commands"]
                and access.get("private_edits", False) == sandbox, "Wrong project scope")
        self.policies.append((head["content"], request["text"]))
        self.history.append((enabled, stable, ctx["permissions"]["project_edits"]))
        request["model"] = MODEL
        return super().response(request)

    def decision(self, context):
        if not context["recent"]:
            return dict(op="inspect", path="names.ts", start=1, end=1, query="")
        return dict(op="finish", answer="The label is Grey.", refs=["s1"])


def exercise(root, peer, unit):
    work, home, state = root/"checkout", root/"home", root/"state"
    for d in (work, home, root/"empty"):
        d.mkdir(mode=0o700)
    (root/"temporary-fixture").touch()
    (work/"names.ts").write_text('export const label = "Grey";\n', encoding="utf-8")
    initial = tree(work)
    cmd = [unit, "--ignored", "--exact", MARK, "--nocapture"]

    def environment(flags):
        return dict(HOME=str(home), PATH=str(root/"empty"), LANG="C.UTF-8",
                    NYMCODE_UNIT_ARGS=json.dumps(["nymcode", "--state", str(state), *flags]),
                    NYMCODE_UNIT_PORT=str(peer.server_port))

    peer.mode = "login"
    code, _, _ = interact(cmd, environment(LOGIN), work, peer, "login", False, True, False)
    require(code == 0 and not peer.failed and peer.calls == AUTH, "Fixture sign-in")
    peer.mode = "normal"
    master, slave = pty.openpty()
    proc = subprocess.Popen(cmd, cwd=work, env=environment(["chat", "--print", "--model", SOL]),
                            stdin=slave, stdout=slave, stderr=slave, preexec_fn=controlling_terminal)
    os.close(slave)

    def step(line=None, marker=PROMPT):
        if line is not None:
            os.write(master, line + b"\r")
        data = bytearray()
        unlocks = 0
        end = time.monotonic() + 30
        while marker not in data:
            delay = max(0, end - time.monotonic())
            require(delay and select.select([master], [], [], delay)[0], "Stalled chat")
            chunk = os.read(master, 8192)
            require(chunk and len(data) < 131072, "Invalid terminal output")
            data.extend(chunk)
            if data.count(UNLOCK) > unlocks:
                # Only the isolated test process receives this fixture input.
                require(unlocks < 2, "Repeated unlock")
                while termios.tcgetattr(master)[3] & termios.ECHO:
                    require(time.monotonic() < end, "Echo enabled during fixture input")
                    time.sleep(.001)
                os.write(master, PASSPHRASE + b"\n")
                unlocks += 1
        require(PASSPHRASE not in data and SECRET.encode() not in data and not peer.failed,
                "Fixture error or private fixture data in output")
        return bytes(data)

    receipts = []

    def request(index, prefix, edit):
        prior = set(state.glob("*.nymcode"))
        before = len(peer.history)
        text = f'cache-sample {index} "base" What is the label?'.encode()
        result = step(text)
        require(b"The label is Grey." in result, f"No answer on sample {index}")
        group = peer.history[before:]
        require(len(group) == 2 and all(row[0] == prefix and row[2] == edit for row in group),
                f"Unexpected cache setting or rights on sample {index}")
        require(group[0][1] == group[1][1], "Observations or quotas moved the breakpoint")
        journal, = set(state.glob("*.nymcode")) - prior
        receipts.append((journal.stem, prefix))
        return group[0][1]

    try:
        step()
        step(b"/permissions", b"then Enter")
        type_code(proc, master, b"r")
        require(b"Read only" in step(), "Read-only project")
        request(1, False, False)
        require(b"writes can cost more" in step(b"/cache prefix").lower(), "Missing disclosure")
        first = request(2, True, False)
        step(b"/permissions", b"then Enter")
        type_code(proc, master, b"y")
        require(b"Trusted" in step(), "Trusted project")
        second = request(3, True, True)
        require(first != second and "cache-sample 3" in second, "Stale prefix")
        require(b"6/6 reports" in step(b"/cache"), "Cache telemetry missing")
        step(b"/permissions", b"then Enter")
        type_code(proc, master, b"s")
        require(b"Sandboxed" in step(), "Did not enter the sandbox")
        request(6, True, False)
        step(b"/permissions", b"then Enter")
        type_code(proc, master, b"y")
        require(b"Trusted" in step(), "Did not return to the project")
        request(7, True, True)
        require(b"10/10 reports" in step(b"/cache"), "Sandbox permission lost usage or disabled caching")
        step(b"/cache auto")
        request(4, False, True)
        step(b"/cache prefix")
        step(b"/forget")
        require(b"project chat" in step(b"/cache"), "No cache controls")
        request(5, False, True)
        os.write(master, b"/exit\r")
        require(proc.wait(timeout=8) == 0, "Failed to exit")
        for task, prefix in receipts:
            code, events, _ = interact(cmd, environment(["review", task, "--json"]),
                                       work, peer, "review", False, False, False)
            expected = dict(profile="default", model=SOL)
            if prefix:
                expected["prefix_cache"] = True
            require(code == 0 and events[-1]["receipt"]["chatgpt"] == expected,
                    "Wrong cache choice on receipt replay")
        require(peer.calls == [*AUTH, *([RESPONSES] * 14)] and tree(work) == initial,
                "Unexpected request, source change or repeated sign-in")
        require(all(item == peer.policies[0] for item in peer.policies),
                "Permission switch changed the policy or schema")
        return dict(tasks=7, calls=14, explicit=8, policy_variants=1,
                    replays=len(receipts), remote_calls=0)
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
        os.close(master)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--unit", required=True, type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    with CacheService() as peer, tempfile.TemporaryDirectory(prefix="nymcode-login-test-") as root:
        thread = threading.Thread(target=peer.serve_forever, daemon=True)
        thread.start()
        try:
            print(json.dumps(exercise(Path(root).resolve(), peer, args.unit.resolve(strict=True))))
        finally:
            peer.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
