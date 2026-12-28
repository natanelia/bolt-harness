#!/usr/bin/env python3
"""Run a real checkpointed terminal chat across access changes and restart with a scripted peer."""
import argparse
import json
from contextlib import suppress
import os
import select
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import check_sandbox as case
from check_sandbox import authorize, records, require, terminal, START, lines


def audit(binary, root, sid, turns):
    p = subprocess.run([binary, "--state", root / "state", "--json", "session", sid, "--audit"],
                       cwd=root / "project", env=dict(PATH="", HOME=str(root)), capture_output=True, timeout=10)
    require(p.returncode == 0, f"Session audit failed {p.stdout[-230:]!r}")
    data = json.loads(p.stdout.splitlines()[-1])["result"]
    require(data["schema"] == "bolt.session/1" and data["session"] == sid and data["replay"] == "all"
            and data["turns"] == data["journals_checked"] == len(turns)
            and data["entries"] == [{"turn": n, "task": task} for n, task in enumerate(turns, 1)]
            and data["latest"] == turns[-1] and data["context_restored"] is False,
            "History replay does not match the completed chat")
    return data["journals_checked"]


class Withheld(Exception):
    """The control controller terminated with recovery required."""


def verify(binary, root, env, control):
    turns = []
    exits = []
    sid = None
    state = root / "state"

    def send(chat, goal, message, status):
        nonlocal sid
        previous = set(state.glob("*.bolt"))
        if control:
            os.write(chat.fd, (goal + "\r").encode())
            require(chat.child.wait(timeout=8) == 6, "Expected recovery status from the control")
            data = bytearray()
            while select.select([chat.fd], [], [], 0)[0]:
                chunk = os.read(chat.fd, 4096)
                if not chunk:
                    break
                data.extend(chunk)
                require(len(data) <= 65536, "Unexpectedly long control response")
            output = "\n".join(lines(data))
        else:
            output = "\n".join(lines(chat.step(b"\x15" + goal.encode() + b"\r", START)))
        created = set(state.glob("*.bolt")) - previous
        require(len(created) == 1, "Expected a single task")
        if control:
            require("Delivery could not be persisted" in output and message not in output
                    and len(records(root)) == 5, "Control must reproduce the post-dispatch delivery failure")
            raise Withheld
        require(message in output, f"Missing {message!r} in {output[-490:]}")
        task = created.pop().stem
        code, record, _ = case.receipt(binary, root, task)
        turns.append(task)
        exits.append(code)
        sid = sid or record["session"]["id"]
        require(record["task"] == task and code == record["exit"] == status and not record["unresolved_effects"]
                and record["host_changes"] is False and record["session"] == {"id": sid, "turn": len(turns)},
                "Wrong session identity, outcome or host effect")
        return record.get("sandboxed")

    with suppress(Withheld), terminal(binary, root, env, "--session", "new") as chat:
        authorize(chat, "s")
        private = send(chat, "Adjust both", "Two private edits ready.", 5)
        if not control:
            require(private["changed_files"] == 2 and private["verified"] is False,
                    "Two-file draft missing or incorrectly verified")
            chat.prompt("/review", None, "+RATE = 60")
            question = send(chat, "/ask Which private rate", "Private rate is sixty.", 0)
            require(question["prior"]["task"] == turns[0], "Live draft not bound to its parent")
            authorize(chat, "r")
            require(send(chat, "Probe permission", "File inspected.", 0) is None, "Access survived a downgrade")
            authorize(chat, "s")
            require(send(chat, "Expect disk", "Disk data.", 0)["prior"] is None, "Stale draft after regrant")
            send(chat, "Adjust both", "Two private edits ready.", 5)

    def unchanged():
        require((root / "other/rate.py").read_text() == case.SOURCE and
                (root / "project/total.py").read_text() == case.ENTRY, "Original source changed")

    unchanged()
    if control:
        return dict(control=True, delivery_blocked=True, host_changes=False, decisions=len(records(root)))
    calls = len(records(root))
    before = audit(binary, root, sid, turns)
    with terminal(binary, root, env, "--session", sid) as chat:
        chat.prompt("/review", None, "+RATE = 60")
        chat.prompt(f"/export {root / 'refused'}", None, "Choose Sandboxed")
        require(not (root / "refused").exists() and len(records(root)) == calls,
                "Restart silently restored export authority or replayed a model request")
        authorize(chat, "s")
        require(send(chat, "Expect disk", "Disk data.", 0)["prior"] is None, "Restart reattached a draft")
    unchanged()
    after = audit(binary, root, sid, turns)
    return dict(control=False, exits=exits, decisions=len(records(root)), host_changes=False,
                replayed=[before, after], export_without_grant=False, draft_restored=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--control", action="store_true", help="Require the older post-dispatch refusal")
    args = parser.parse_args()
    report = case.run(args.binary.resolve(strict=True), args.control, check=verify)
    print(json.dumps(dict(report, observer=case.sha(HERE)), indent=2, sort_keys=True))
