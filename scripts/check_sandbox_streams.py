#!/usr/bin/env python3
"""Verify the script-output boundary using actual Sandboxed chat and a scripted peer."""
import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import select
import sys
import time

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import check_sandbox as chat
from check_sandbox import AT_INPUT, START, require

LIMIT = 4096
MESSAGE = "Sandbox output exceeded 4 KiB per stream."


@dataclass(frozen=True)
class Probe:
    name: str
    program: str
    out: bytes = b""
    err: bytes = b""
    code: int = 0
    withheld: bool = False

    @property
    def over(self):
        return max(len(self.out), len(self.err)) > LIMIT

    @property
    def goal(self):
        return "Run @../other/" + self.name

    def observation(self):
        require(not self.over, "Oversized output must never reach a later decision")
        return dict(sandboxed=True, verified=False, withheld=self.withheld, code=self.code,
                    stdout="" if self.withheld else self.out.decode(),
                    stderr="" if self.withheld else self.err.decode())


# Each program runs in a fresh guest. Keep the same live chat across errors.
CASES = (
    Probe("pair.py", "import os\nfor _ in range(16):\n    os.write(1, b'a ' * 128)\n"
          "    os.write(2, b'b ' * 128)\nraise SystemExit(7)\n", b"a " * 2048, b"b " * 2048, 7),
    Probe("extra.py", "import os\nos.write(1, b'prefix')\nos.write(2, b'x ' * 2048 + b'!')\n",
          b"prefix", b"x " * 2048 + b"!"),
    Probe("accent.mjs", "import {writeSync} from 'node:fs';\nwriteSync(1, 'é'.repeat(2048));\n"
          "writeSync(2, 'ok');\n", "é".encode() * 2048, b"ok"),
    Probe("extra.ts", "import {writeSync} from 'node:fs';\nconst n: number = 2048;\n"
          "writeSync(1, 'é'.repeat(n) + '!');\n", "é".encode() * 2048 + b"!"),
    Probe("binary.py", "import os\nos.write(2, bytes([255]))\nos.write(1, b'public')\n",
          b"public", b"\xff", withheld=True),
    Probe("control.ts", "import {writeSync} from 'node:fs';\nconst n: number = 27;\n"
          "writeSync(2, 'public');\nwriteSync(1, Buffer.from([n]));\n", b"\x1b", b"public", withheld=True),
    Probe("marker.py", "import os\nos.write(2, b'Set-')\nos.write(1, b'public')\n"
          "os.write(2, b'Cookie:')\n", b"public", b"Set-Cookie:", withheld=True),
    Probe("split.py", "import os\nos.write(1, b'x ' * 2046 + bytes([226]))\n"
          "os.write(2, b'fine')\nos.write(1, bytes([130, 172, 10]))\n",
          b"x " * 2046 + "€\n".encode(), b"fine"),
    Probe("again.py", "print(6 * 7)\n", b"42\n"),
)
BY_GOAL = {p.goal: p for p in CASES}


def decide(context, root):
    access, recent = context["permissions"], context["recent"]
    require(access.get("sandboxed") is True and access["private_edits"] is True
            and access["host_commands"] is False and access["project_edits"] is False
            and context["project"] == str(root / "project") and len(recent) in (1, 2)
            and recent[0]["op"] == "inspect", "Missing private inspection")
    probe = BY_GOAL[context["goal"]]
    item = recent[0]["result"]
    require(item["text"] == probe.program and item["copy"] == "folder1/" + probe.name,
            "Wrong private source")
    if len(recent) == 1:
        return chat.tool("sandbox", "../other", "python3" if probe.name.endswith(".py") else "node", probe.name)
    require(recent[-1]["op"] == "run"
            and chat.canonical(recent[-1]["result"]) == chat.canonical(probe.observation()),
            "Script result, per-stream limits or disclosure differ")
    return chat.reply("Output withheld." if probe.withheld else f"Observed exit {probe.code}.")


def submit(terminal, goal):
    keys = b"\x15" + goal.encode() + b"\r"
    require(os.write(terminal.fd, keys) == len(keys), "Short terminal input")
    data = bytearray()
    deadline = time.monotonic() + 150
    while not (START in data and AT_INPUT.search(data)):
        require(len(data) < 128 * 1024 and
                select.select([terminal.fd], [], [], max(0, deadline - time.monotonic()))[0],
                f"Timed out waiting for {goal}")
        block = os.read(terminal.fd, 8192)
        require(block, "Terminal closed")
        data.extend(block)
    return "\n".join(chat.lines(data))


def verify(binary, root, env, guest):
    require(guest, "A real offline guest is required")
    state = root / "state"
    for probe in CASES:
        (root / "other" / probe.name).write_text(probe.program)

    def snapshot():
        return {name: (chat.sha(name), name.stat().st_ino, name.stat().st_mtime_ns, name.stat().st_mode)
                for folder in ("project", "other") for name in (root / folder).rglob("*") if name.is_file()}

    initial = snapshot()
    results = []
    with chat.terminal(binary, root, env) as terminal:
        chat.authorize(terminal, "s")
        for probe in CASES:
            old, n = set(state.glob("*.bolt")), len(chat.records(root))
            text = submit(terminal, probe.goal)
            task, = set(state.glob("*.bolt")) - old
            rc, item, _ = chat.receipt(binary, root, task.stem)
            report = item["sandboxed"]
            require("Set-Cookie:" not in text and b"Set-Cookie:" not in task.read_bytes(),
                    "Suppressed marker leaked to display or journal")
            ops = [r["operation"] for r in chat.records(root)[n:]]
            require(rc == item["exit"] and item["host_changes"] is False and not item["unresolved_effects"]
                    and report["verified"] is False and report["guest_attempts"] == 1 and not report["private_edits"]
                    and item["usage"]["checks"] == 0 and item["runner"] and snapshot() == initial,
                    f"Unsettled operation or changed source for {probe.name}, exit {rc}, actions {ops}, {text[-215:]!r}")
            if probe.over:
                good = rc == 3 and MESSAGE in text and report["script_exits"] == [None] and ops == ["run"]
                result = "over-limit"
            else:
                answer = "Output withheld." if probe.withheld else f"Observed exit {probe.code}."
                good = rc == 5 and answer in text and report["script_exits"] == [probe.code] and ops == ["run", "finish"]
                result = "withheld" if probe.withheld else "visible"
            require(good, f"Unexpected observation for {probe.name}, exit {rc}, actions {ops}, exits {report['script_exits']}, {text[-740:]!r}")
            results.append(dict(name=probe.name, stdout=len(probe.out), stderr=len(probe.err), outcome=result,
                                actions=ops, exit=rc, script_exits=report["script_exits"], image=item["runner"],
                                verified=False, host_changes=False, guest_profile=item["guest_profile"]))
    require(snapshot() == initial, "Script source changed during shutdown")
    require(len({r["key"] for r in chat.records(root)}) == 1, "Scope changed during a failed script")
    return dict(cases=results, driver_peer=chat.sha(HERE.with_name("check_sandbox.py")), checker=item["checker"],
                tasks=len(results), guest=True, decisions=len(chat.records(root)))


if __name__ == "__main__":
    chat.HERE = HERE
    if sys.argv[1:2] == ["--fixture"]:
        chat.decide = decide
        chat.fixture(Path(sys.argv[2]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("binary", type=Path)
        parser.add_argument("--guest", required=True, action="store_true")
        args = parser.parse_args()
        data = chat.run(args.binary.resolve(strict=True), args.guest, check=verify)
        print(json.dumps(data, indent=2, sort_keys=True))
