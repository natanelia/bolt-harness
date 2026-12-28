#!/usr/bin/env python3
"""Exercise two saved chats, historical review and fresh authority in one Linux PTY."""
import argparse
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import check_sandbox as case
from check_sandbox import START, authorize, lines, records, require, terminal
from check_sandbox_session import audit


def check(binary, root, env, _guest):
    state = root / "state"
    turns, keys = {}, []

    def menu(line):
        before = len(records(root))
        frame = window.step(b"\x15" + line.encode() + b"\r", START)
        require(len(records(root)) == before, f"Local navigation made model requests for {line}")
        return "\n".join(lines(frame))

    def create():
        reply = menu("/session new")
        match = re.search(r"New session ([0-9a-f]{32})", reply)
        require(match and match[1] not in turns, "Missing fresh checkpoint")
        turns[match[1]] = []
        return match[1]

    def ask(sid, goal, message, expected):
        prior = set(state.glob("*.bolt"))
        n = len(records(root))
        window.prompt(goal, None, message)
        created, = set(state.glob("*.bolt")) - prior
        code, item, _ = case.receipt(binary, root, created.stem)
        turns[sid].append(created.stem)
        require(item["session"] == {"id": sid, "turn": len(turns[sid])}
                and code == item["exit"] == expected and not item["unresolved_effects"]
                and item["host_changes"] is False, "Incorrect session, verdict or checkout effect")
        scope, = {r["key"] for r in records(root)[n:]}
        keys.append(scope)
        return item["sandboxed"]

    with terminal(binary, root, env) as window:
        require("No session open" in menu("/session"), "Unexpected initial session")
        first = create()
        authorize(window, "s")
        patch = ask(first, "Adjust both", "Two private edits ready.", 5)
        require(patch["changed_files"] == 2 and not patch["verified"], "Missing two-file draft")
        require("+RATE = 60" in menu("/review"), "No private fee")
        # A typo must not reset the active draft, attached checkpoint or cache.
        bad = menu("/session open " + "e"*32)
        require("Opened session" not in bad and first in menu("/show"), "Invalid session replaced the chat")
        require("+RATE = 60" in menu("/review"), "Invalid selection cleared the draft")
        prior = ask(first, "/ask Which private rate", "Private rate is sixty.", 0)
        require(prior["prior"]["task"] == turns[first][0] and keys[0] == keys[1],
                "Failed selection reset the draft or prefix")
        second = create()
        require("Which private rate" not in menu("/edit"), "Editor leaked recalled input")
        require("No source files selected" in menu("/view ../other/rate.py"),
                "New session carried over file access")
        authorize(window, "s")
        require(ask(second, "Expect disk", "Disk data.", 0)["prior"] is None, "New session reused a draft")
        require("Session closed" in menu("/session close"), "Could not detach")
        require("No session open" in menu("/session"), "Close did not detach")
        page = menu("/sessions")
        row = re.search(r"(?m)^\s*(\d+)\s+" + first + r"\s+2\s+Answered", page)
        require(row and second in page, "Expected both sessions in the list")
        require(turns[first][0] in menu("/session " + row[1]), "Missing historical reference")
        require("No session open" in menu("/session"), "Preview attached to the session")
        require("Opened session " + first in menu("/session open " + row[1]), "Wrong session opened")
        require("+RATE = 60" in menu("/review " + turns[first][0]), "Historical patch was lost")
        dest = root / "refused"
        require("Choose Sandboxed" in menu(f"/export {dest}") and not dest.exists(),
                "Opening history granted export access")
        authorize(window, "s")
        require(ask(first, "Expect disk", "Disk data.", 0)["prior"] is None, "Reopened stale private draft")

    require(len(set(keys)) == 3, "A prefix namespace crossed a saved chat boundary")
    counts = [audit(binary, root, sid, entries) for sid, entries in turns.items()]
    require((root/"project/total.py").read_text() == case.ENTRY and
            (root/"other/rate.py").read_text() == case.SOURCE, "Original edited")
    return dict(checked_turns=counts, local_requests=len(records(root)), navigation_requests=0,
                drafts_restored=False, export_without_grant=False, originals_unchanged=True,
                failed_open_preserved_context=True, scopes=len(set(keys)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    binary = parser.parse_args().binary.resolve(strict=True)
    data = case.run(binary, False, check=check)
    data["driver_peer"] = data["driver"]
    data["driver"] = case.sha(HERE)
    data["audit_driver"] = case.sha(HERE.with_name("check_sandbox_session.py"))
    print(json.dumps(data, indent=2, sort_keys=True))
