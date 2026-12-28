#!/usr/bin/env python3
"""Exercise the Rust terminal and authenticated local transport using synthetic counters.

Only a Linux test process can opt in to the retained-prefix socket protocol.
The peer here is an instrumented double. This suite measures controller behavior,
never performance or real model reuse.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import pty
import re
import secrets
import select
import subprocess
import sys
import tempfile
import termios
import time

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
from check_chat_export import type_code
from check_statusline import Chat, START
from compare import require

QUESTION = "Where is the price calculated?"
ANSWER = "The price is in cart.py."
BODY = b"def price(items, tax):\n    return sum(items) + tax\n"
FILE = "cart.py"
DETAIL = "Which term handles the tax?"
STALE = "Explain the revised function"
FIX = "Fix it and preserve my comment"
AFTER_SAVE = "Where was that change?"
STALE_SAVE = "Check the edit after my changes"
CLEAR = "What can you see here?"
SAVED = b"# user change\n"



def fixture(directory):
    sys.path.insert(0, str(HERE.parents[1] / "integrations" / "local"))
    import peer

    original_exchange = peer.exchange

    def simulate_editor(*args):
        # Trigger after the controller has built its request, while it is
        # waiting for a local peer. Reuse length and mtime intentionally.
        trigger = directory / "save-during-setup"
        if trigger.exists():
            source = directory.parent / "project" / FILE
            before = source.stat()
            value = source.read_bytes()
            newer = value.replace(b"return", b"RETURN", 1)
            require(value != newer and len(value)==len(newer), "Invalid mutation")
            source.write_bytes(newer)
            os.utime(source, ns=(before.st_atime_ns, before.st_mtime_ns))
            trigger.unlink()
        return original_exchange(*args)

    peer.exchange = simulate_editor

    class Instrumented(peer.PrefixSession):
        def __init__(self):
            self.key = self.expiry = None
            self.previous = None

        def clear(self):
            self.key = None
            self.previous = None

        def retain(self):
            pass

        def remaining(self):
            return None

        def infer(self, request, checkpoint, pid, profile, key):
            scope = request.pop("cache_scope")
            require(re.fullmatch("[a-f0-9]{32}", scope) and scope not in str(request),
                    "Cache namespace entered the prompt")
            prefix, data = request["prompt"].removesuffix("\n").rsplit("\n", 1)
            ctx = peer.strict_object(data)
            cached = 75 if self.key == scope else 0
            comparison = None
            if ctx["goal"].startswith("Look up the price"):
                ordered = request["prompt"].encode()
                old = (prefix + "\n" + json.dumps(ctx, ensure_ascii=False, sort_keys=True,
                                                   separators=(",", ":")) + "\n").encode()
                require(len(ordered) == len(old), "New fields or padding on the wire")
                if self.previous is not None and cached:
                    prev, original = self.previous
                    comparison = dict(current=len(ordered), common=len(os.path.commonprefix([ordered, prev])),
                                      original_common=len(os.path.commonprefix([old, original])))
                self.previous = (ordered, old)
            self.key = scope
            if ctx["goal"] == "Wait for another profile":
                # Simulate a picker in a second terminal switching to another
                # approved model after dispatch, before the first proposal.
                (directory / "profile.json").write_text(json.dumps(dict(profile, model_sha256="b"*64)))
            if ctx["goal"] == "Report invalid counters":
                cached = 101
            prior = ctx.get("conversation", {}).get("previous", [])
            require(len(prior) <= 2, "Unbounded import of earlier requests")
            goal = ctx["goal"]
            if goal == DETAIL:
                require(prior[-1] == {"request": QUESTION, "reply": ANSWER, "outcome": "answered",
                                      "previous_locations": [{"path": FILE, "line": 1}]},
                        "Missing follow-up context")
            if goal == STALE:
                require(len(prior) == 2 and all("reply" not in turn and "previous_locations" not in turn for turn in prior),
                        "Answer repeated after a source change")
            if goal == AFTER_SAVE:
                require(not ctx["permissions"]["project_edits"] and prior[-1] == {
                    "request": FIX, "outcome": "saved without checks",
                    "saved_locations": [{"path": FILE, "line": 2}]},
                    "Postimage hints were lost on downgrade or carried stale source")
            if goal == STALE_SAVE:
                require(prior[0] == {"request": FIX, "outcome": "saved without checks"}
                        and "reply" not in prior[-1] and "previous_locations" not in prior[-1],
                        "A stale saved line or answer survived")
            if goal == FIX:
                require([turn["request"] for turn in prior] == [DETAIL, STALE]
                        and prior[-1]["previous_locations"] == [{"path": FILE, "line": 1}],
                        "Changing permission lost the requested follow-up")
                require(ctx["permissions"]["project_edits"], "Missing authority for follow-up")
            if goal == CLEAR:
                require(not prior, "History survived /forget or a new session")
            recent = ctx["recent"]
            if goal.startswith("Describe the function") and recent and recent[0]["result"]["end"] == 1:
                first = recent[0]["result"]
                require(first["path"] == FILE and first["start"] == 1 and first["text"] == BODY.decode().splitlines(True)[0]
                        and first["span"] in ctx["response"] and first["editable"] == ctx["permissions"]["project_edits"],
                        "Guided opening failed to bind the current definition or permissions")
            if goal.startswith("Guide me through @"):
                require(len(recent) == 1, "The named span needs one fresh opening")
                item = recent[0]["result"]
                response = ctx.get("response", "")
                examples = [peer.strict_object(s)["action"] for s in re.findall(r'({"action":.*?}})(?=\.)', response)]
                write = ctx["permissions"]["project_edits"]
                expect = ["finish", "change"] if write else ["finish"]
                require([e["op"] for e in examples] == expect and examples[0]["refs"] == [item["span"]],
                        "Example mismatched the current permission or citation")
                if write:
                    require(examples[1]["base"] == ctx["base"] and item["editable"] and
                            examples[1]["edits"][0]["span"] == item["span"], "Stale edit example")
            if goal in ("Read cart.py and find the price.", "Explain @cart.py:1"):
                require(len(recent) == 1 and recent[0]["op"] == "inspect", "Missing initial file")
                view = recent[0]["result"]
                require(view["path"] == FILE and view["span"] == "s1"
                        and view["start"] == 1 and view["editable"] is False,
                        "Missing current citation or incorrect permission")
                if "@" in goal:
                    require(view["end"] == 1 and view["text"] == BODY.decode().splitlines(True)[0],
                            "Requested line was not exact")
            if goal == "Delay this answer" and not recent:
                ready = directory / "running"
                ready.touch(exist_ok=False)
                deadline = time.monotonic()+6
                while ready.exists():
                    require(time.monotonic() < deadline, "Missed the in-flight draft deadline")
                    time.sleep(.01)
                require("next unsent" not in data, "Draft appeared in a provider request")
            if goal == "Delay this answer":
                require("next unsent" not in data, "Draft appeared in a provider request")
            if goal.startswith("Locate "):
                if not recent:
                    action = dict(op="inspect", path=FILE if goal.endswith("here") else "",
                                  start=0, end=0, query="price")
                else:
                    result = recent[0]["result"]
                    require(len(recent) == 1 and recent[0]["op"] == "inspect"
                            and result["matches"] == 1 and not result["truncated"]
                            and result["citation"]["path"] == FILE
                            and result["citation"]["start"] == result["citation"]["end"] == 1
                            and result["citation"]["text"] == BODY.decode().splitlines(True)[0]
                            and result["citation"]["editable"] is False,
                            "An earlier answer or a narrower read replaced the fresh search")
                    action = dict(op="finish", answer=ANSWER, refs=[result["citation"]["span"]])
            elif goal in ("Cite both lines", "Only cite one", "Two overlapping ranges", "Expensive repeat"):
                if recent and "ranges" in recent[0]["result"]:
                    first, second = recent[0]["result"]["ranges"]
                    require(len(recent)==1 and goal in ("Cite both lines", "Expensive repeat")
                            and first["path"] == second["path"] == FILE
                            and (first["start"], first["end"], second["start"], second["end"]) == (1,1,2,2)
                            and first["span"] != second["span"]
                            and all(not r["editable"] for r in (first,second)),
                            "Learned group drift, excess rights or unsafe shortcut")
                    action = dict(op="finish", answer=ANSWER, refs=[second["span"],first["span"]])
                elif not recent:
                    action = dict(op="inspect", path=FILE, start=1,
                                  end=2 if goal == "Two overlapping ranges" else 1, query="")
                elif len(recent) == 1:
                    action = dict(op="inspect", path=FILE, start=2, end=2, query="")
                else:
                    refs = [item["result"]["span"] for item in reversed(recent)]
                    action = dict(op="finish", answer=ANSWER,
                                  refs=refs[:1] if goal == "Only cite one" else refs)
            elif goal == "Retry a fruitless search for `price`":
                if recent and "span" in recent[-1]["result"]:
                    last = recent[-1]["result"]
                    require(len(recent) == 2 and recent[0]["result"]["matches"] == 0
                            and last["path"] == FILE and last["start"] == last["end"] == 1
                            and last["text"] == BODY.decode().splitlines(True)[0]
                            and last["span"] in ctx["response"], "Repeated search lost the live recovery")
                    action = dict(op="finish", answer=ANSWER, refs=[last["span"]])
                else:
                    action = dict(op="inspect", path="", start=0, end=0, query="nosuchname")
            elif goal.startswith("Recover lookup"):
                if not recent:
                    require("guidance" not in ctx and "response" not in ctx,
                            "The first request must stay lean")
                    action = dict(op="no-such-action")
                elif len(recent) == 1:
                    require("rejected" in recent[0]["result"], "Missing rejection before retry")
                    action = dict(op="inspect", path=FILE, start=1, end=2, query="")
                else:
                    last = recent[-1]["result"]
                    require("rejected" in recent[0]["result"] and last["path"] == FILE
                            and last["start"] == 1 and last["editable"] == ctx["permissions"]["project_edits"],
                            "Wrong source or access on recovery")
                    if last["end"] == 1:
                        require(last["text"] == BODY.decode().splitlines(True)[0]
                                and last["span"] in ctx["response"], "Recovery lacked current span")
                    action = dict(op="finish", answer=ANSWER, refs=[last["span"]])
            elif goal == "Recover from invalid action" and not recent:
                require("guidance" not in ctx and "response" not in ctx, "Extra first-turn help")
                action = dict(op="no-such-action")
            elif goal == "Recover from invalid action" and len(recent) == 1:
                require("rejected" in recent[0]["result"] and "guidance" in ctx
                        and "inspect" in ctx["response"], "Missing targeted intervention")
                action = dict(op="inspect", path=FILE, start=1, end=2, query="")
            elif goal == "Read the price twice" and recent:
                require(len(recent) == 1, "An identical span was sent twice")
                if ctx.get("unchanged_read"):
                    action = dict(op="finish", answer=ANSWER, refs=[recent[0]["result"]["span"]])
                else:
                    action = dict(op="inspect", path=FILE, start=1, end=2, query="")
            elif goal == FIX and recent:
                if recent[-1]["op"] == "change":
                    action = dict(op="finish", answer="Updated the tax expression.", refs=[])
                else:
                    span = recent[-1]["result"]
                    require(span["text"].encode() == BODY, "The agent received stale evidence")
                    action = dict(op="change", base=ctx["base"],
                                  edits=[dict(span=span["span"], old="+ tax", new="+ max(0, tax)")])
            elif not recent:
                action = dict(op="inspect", path=FILE, start=1, end=2, query="")
            else:
                action = dict(op="finish", answer=ANSWER, refs=[recent[-1]["result"]["span"]])
            if (directory / "diverge").exists() and action["op"] == "finish":
                action["answer"] = "A different answer."
            if goal in ("Trial more help", "Guided question", "No carryover"):
                require(("response" in ctx) == (not recent and goal != "No carryover"),
                        "Temporary help was duplicated or lost")
                if not recent and goal != "No carryover":
                    require(FILE in ctx["response"], "Example used a stale file")
            static = json.dumps([prefix, request["response_schema"]], ensure_ascii=False)
            with (directory / "records").open("a") as stream:
                # Synthetic test only. The controller must never persist this namespace.
                print(json.dumps(dict(key=scope, prefix=hashlib.sha256(static.encode()).hexdigest(),
                                      operation=action["op"], cached=cached, pid=pid, prefix_bytes=comparison)), file=stream)
            if (goal == "Incomplete counters" and not recent
                    or goal == "Counters lost" and (directory / "omit-cache").exists()):
                return dict(input_tokens=100, output_tokens=4, action=action)
            if goal == "Expensive repeat" and recent and "ranges" in recent[0]["result"]:
                return dict(input_tokens=200, cached_input_tokens=0, output_tokens=4, action=action)
            return dict(input_tokens=100, cached_input_tokens=cached, output_tokens=4, action=action)

    peer.serve(directory, 128, peer.FIXTURE, Instrumented(), bytes.fromhex(os.environ["BOLT_LOCAL_SECRET"]))


@contextmanager
def terminal(binary, root, env, *extra):
    options = [binary, "chat", "--state", root / "state", "--provider", "local",
               "--local-profile", root / "model/profile.json", "--help-level", "minimal", *extra]
    master, slave = pty.openpty()
    try:
        termios.tcsetwinsize(slave, (28, 114))
        attrs = termios.tcgetattr(slave)
        with subprocess.Popen(options, cwd=root / "project", env=env,
                              stdin=slave, stdout=slave, stderr=slave) as proc:
            try:
                chat = Chat(master, proc, False)
                chat.prompt(b"", None)
                chat.prompt("/statusline requests cached cache-share", None)
                yield chat
                os.write(master, b"\x15/exit\r")
                require(proc.wait(timeout=6) == 0 and attrs == termios.tcgetattr(slave),
                        "Terminal failed to restore")
            finally:
                if proc.poll() is None:
                    proc.kill()
    finally:
        os.close(master)
        os.close(slave)


def authorize(chat, choice):
    chat.step(b"\x15/permissions\r", b"then Enter")
    type_code(chat.child, chat.fd, choice.encode())
    return chat.prompt(b"", None)[-1]


def records(root):
    path = root / "model/records"
    return list(map(json.loads, path.read_text().splitlines())) if path.exists() else []


def drafts(binary, root, env):
    marker = root / "model/running"
    with terminal(binary, root, env) as chat:
        authorize(chat, "r")
        chat.prompt("/learning off", None)
        def begin():
            chat.step(b"\x15Delay this answer\r", b"[?2004h")
            deadline = time.monotonic()+4
            while not marker.exists():
                require(time.monotonic()<deadline, "No model dispatch")
                time.sleep(.01)
            require(not termios.tcgetattr(chat.fd)[3] & (termios.ECHO | termios.ICANON),
                    "The editor is unavailable while the agent is working")

        def finish(message):
            marker.unlink()
            return chat.prompt(b"", None, message)

        n = len(records(root))
        begin()
        chat.step(b"next unsent", b"next unsent")
        chat.step(b"\r/permissions\rf\r", b"Unsent")
        rows = finish("Draft ready")
        require(any("next unsent" in row for row in rows)
                and not any("/permissions" in row for row in rows),
                "Buffered command affected draft or follow-up disappeared")
        require(len(records(root)) == n+2, "A buffered draft dispatched model work")
        response = chat.step(b"\r", START)
        require(ANSWER.encode() in response, "Missing answer to the newly submitted draft")
        require(len(records(root)) == n+4, "The newly confirmed follow-up did not run once")
        chat.prompt("/forget", None, "cleared")
        begin()
        chat.step(b"\x1b[200~/stop\r\x1b[201~\r", b"Unsent")
        finish("Type commands at the prompt")
        require(len(records(root)) == n+6, f"Pasted stop changed the task: {len(records(root))-n} requests")
        begin()
        chat.step("next unsent 修复".encode(), "修复".encode())
        marker.unlink()
        rows = chat.prompt(b"", None, "Draft ready")
        require(any("next unsent 修复" in row for row in rows), "Lost a Unicode draft")
        chat.prompt(b"\x15/forget\r", None, "cleared")
        begin()
        try:
            chat.prompt(b"/stop\r/exit\r", None, "Cancelled")
        finally:
            marker.unlink(missing_ok=True)
        chat.prompt(b"\x15/status\r", None)


def local_tools(binary, root, env):
    before = len(records(root))
    with terminal(binary, root, env) as chat:
        authorize(chat, "r")
        chat.prompt("/files", None, "cart.py")
        chat.prompt("/view cart.py:1", None, "def price(items, tax)")
        chat.prompt("/find price", None, "cart.py:1")
        chat.prompt('/find-all --parallel ["price","unlisted"]', None, "ordinary reader")
        chat.prompt("/forget", None)
        chat.prompt("/view cart.py:1", None, "def price(items, tax)")
        chat.prompt("/view .env", None, "eligible source")
        # A second terminal replacing even an identical project grant
        # cannot authorize the first terminal to reuse its remembered choice.
        with terminal(binary, root, env) as second:
            authorize(second, "r")
            second.prompt("/view cart.py:1", None, "def price(items, tax)")
            chat.prompt(b"\x15/view cart.py:1\r", None, "Project access changed")
            chat.prompt(b"\x15/files\r", None, "Project access changed")
        authorize(chat, "y")
        chat.prompt("/find price", None, "cart.py:1")
        chat.prompt("/read unrelated.py", None, "unrelated.py")
        chat.prompt("/find price", None, "0 matches")
    require(len(records(root)) == before, "A local tool dispatched a model request")


def verify(binary, root, env):
    with terminal(binary, root, env) as chat:
        for index, opt in enumerate("ryfr"):
            n = index * 2
            footer = authorize(chat, opt)
            require(len(records(root)) == n, "Changing permissions spent a request")
            if n:
                require(footer.startswith(f"{n} requests · {75*(n-1)} cached · "),
                        f"Lost counters on permission switch: {footer}")
            if opt == "f":
                osize = termios.tcgetwinsize(chat.fd)
                termios.tcsetwinsize(chat.fd, (osize[0], 32))
                try:
                    short = chat.prompt("/statusline reset", None)
                    require(short[-1].startswith("Full access"), "Full access hidden in narrow default bar")
                finally:
                    termios.tcsetwinsize(chat.fd, osize)
                chat.prompt("/statusline requests cached cache-share", None)
            n += 2
            chat.prompt(QUESTION, f"{n} requests · {75*(n-1)} cached · {75*(n-1)//n}% cached", ANSWER)
        chat.prompt("/statusline cache-hits cache-coverage new-input cache-writes",
                    "7/8 hits · 8/8 reports · 275 new · written —")
        chat.prompt("/status", None, "8 of 8 requests reported · 7 with a hit")
        rows = records(root)
        require(len(rows) == 8 and len({r["key"] for r in rows}) == 1
                and len({r["prefix"] for r in rows}) == 1,
                "Permissions changed the stable prompt or transport namespace")
        chat.prompt("/forget", None)
        chat.prompt(QUESTION, None, ANSWER)
        new = records(root)
        require(len(new) == 10 and new[8]["key"] != new[7]["key"] and new[8]["cached"] == 0
                and new[9]["cached"] == 75, "Forgetting revived a namespace")
        with terminal(binary, root, env) as other:
            authorize(other, "r")
        chat.prompt(QUESTION, None, ANSWER)
        require(records(root)[-2]["cached"] == 0, "Unobserved regrant reused a namespace")
    with terminal(binary, root, env) as new_chat:
        new_chat.prompt(QUESTION, None, ANSWER)
        require(records(root)[-2]["cached"] == 0, "Session restart reused a namespace")
    profile = root / "model/profile.json"
    args = [binary, "--json", "--state", root / "state", "ask", QUESTION, "--read", FILE,
            "--provider", "local", "--local-profile", profile]
    for i in range(3):
        if i == 2:
            args[5] = "Report invalid counters"
        reply = subprocess.run(args, cwd=root / "project", capture_output=True, timeout=10, env=env)
        terminal_event = json.loads(reply.stdout.splitlines()[-1])
        require(terminal_event["event"] == "terminal", "Incomplete request")
        receipt = terminal_event["receipt"]
        usage = receipt["usage"]
        if i < 2:
            require(reply.returncode == 0 and records(root)[-2]["cached"] == 0
                    and usage["cached_input_tokens"] == 75 and usage["cache"]["coverage"] == 1
                    and usage["cache"]["observed_share"] == .375
                    and usage["cache"]["observed_hit_rate"] == .5
                    and usage["cache"]["eligible_hit_rate"] is None, "Incorrect cache arithmetic")
        else:
            require(reply.returncode == 4 and receipt["status"] == "provider"
                    and usage["cached_input_tokens"] is None and usage["local_requests"] == 1,
                    f"Impossible cache usage admitted, exit {reply.returncode}")
    original = profile.read_bytes()
    before = len(records(root))
    with terminal(binary, root, env) as chat:
        chat.prompt("Wait for another profile", None, "model or account changed")
        require(len(records(root)) == before + 1, "Dispatched after profile change")
    profile.write_bytes(original)
    bodies = [p.read_bytes() for p in (root / "state").rglob("*") if p.is_file()]
    for row in records(root):
        require(all(row["key"].encode() not in b for b in bodies), "Persisted namespace")
    require((root / "project" / FILE).read_bytes() == BODY, "User work changed")
    source = root / "project" / FILE
    with terminal(binary, root, env) as chat:
        authorize(chat, "r")

        def mentioned(calls, goal="Describe the function `price`", reset=True):
            if reset:
                chat.prompt("/forget", None)
            n = len(records(root))
            chat.prompt(goal, None, ANSWER)
            require([a["operation"] for a in records(root)[n:]] == ["inspect"] * (calls-1) + ["finish"],
                    f"Unexpected guided calls for {goal}")

        chat.prompt("/help-level minimal", None)
        mentioned(2)
        chat.prompt("/help-level auto", None)
        mentioned(2)
        chat.prompt("/help-level guided", None)
        mentioned(1)
        chat.prompt("/why", None, "opened the named symbol's line")
        mentioned(2, "Describe the function `price` again", reset=False)
        mentioned(2, "Describe the function `price` and `tax`")
        mentioned(2, "Describe the function `tax`")
        duplicate = root / "project" / "duplicate.py"
        duplicate.write_bytes(b"from cart import price\n")
        mentioned(2)
        chat.prompt("/why", None, "no single matching line")
        duplicate.unlink()
        authorize(chat, "y")
        mentioned(1)
        authorize(chat, "r")
    with terminal(binary, root, env) as chat:
        def recover(expected, goal="Recover lookup for `price`"):
            chat.prompt("/forget", None)
            before = len(records(root))
            chat.prompt(goal, None, ANSWER)
            ops = [r["operation"] for r in records(root)[before:]]
            middle = [] if expected else ["inspect"]
            require(ops == ["no-such-action", *middle, "finish"],
                    f"Unexpected recovery for {goal}, got {ops}")
            if expected:
                chat.prompt("/why", None, "Recovery lookup · opened the named symbol's line")

        chat.prompt("/help-level minimal", None)
        recover(False)
        chat.prompt("/help-level auto", None)
        recover(True)
        recover(False, "Recover lookup for `price` and `tax`")
        duplicate = root / "project" / "duplicate.py"
        duplicate.write_bytes(b"from cart import price\n")
        recover(False)
        chat.prompt("/why", None, "no single matching line")
        duplicate.unlink()
        chat.prompt("/learning off", None)
        recover(False)
        chat.prompt("/learning auto", None)
        authorize(chat, "y")
        recover(True)
        authorize(chat, "r")
        chat.prompt("/forget", None)
        before = len(records(root))
        chat.prompt("Retry a fruitless search for `price`", None, ANSWER)
        require([r["operation"] for r in records(root)[before:]] == ["inspect", "inspect", "finish"],
                "Repeated search did not recover in one existing decision")
        chat.prompt("/why", None, "Recovery lookup · opened the named symbol's line")
    with terminal(binary, root, env, "--max-decisions", "1") as chat:
        chat.prompt("/help-level auto", None)
        before = len(records(root))
        chat.prompt("Recover lookup for `price`", None, "decision limit")
        response = chat.step(b"\x15/why\r", START)
        require(len(records(root)) == before + 1 and b"Recovery lookup" not in response,
                "A rescue ran beyond the decision budget")
    with terminal(binary, root, env) as chat:
        chat.prompt(QUESTION, None, ANSWER)
        chat.prompt(DETAIL, None, ANSWER)
        source.write_bytes(BODY + SAVED)
        chat.prompt(STALE, None, ANSWER)
        authorize(chat, "y")
        chat.prompt(FIX, None)
        require(source.read_bytes() == BODY.replace(b"+ tax", b"+ max(0, tax)") + SAVED,
                "Follow-up failed or discarded user changes")
        require([row["operation"] for row in records(root)[-3:]] == ["inspect", "change", "finish"],
                "Follow-up edited without a fresh read")
        scope = records(root)[-1]["key"]
        authorize(chat, "r")
        chat.prompt(AFTER_SAVE, None, ANSWER)
        require(records(root)[-1]["key"] == scope, "Reading after saving lost the cache namespace")
        source.write_bytes(source.read_bytes() + SAVED)
        chat.prompt(STALE_SAVE, None, ANSWER)
        chat.prompt("/forget", None)
        chat.prompt(CLEAR, None, ANSWER)
    with terminal(binary, root, env) as chat:
        chat.prompt(CLEAR, None, ANSWER)
    for path in (root / "state").rglob("*"):
        if path.is_file():
            raw = path.read_bytes()
            require(all(text.encode() not in raw for text in (QUESTION, DETAIL, STALE, FIX, AFTER_SAVE, STALE_SAVE)),
                    "Prior request text persisted")
    with terminal(binary, root, env) as chat:
        authorize(chat, "r")
        chat.prompt("/help-level auto", None)

        def expect(actions, answer=ANSWER):
            before = len(records(root))
            chat.prompt(QUESTION, None, answer)
            seen = [row["operation"] for row in records(root)[before:]]
            require(seen == actions, f"Expected {actions}, got {seen}")

        both = ["inspect", "finish"]
        one = ["finish"]
        expect(both)
        chat.prompt("/learning", None, "One cited read matched")
        for _ in range(3):
            expect(one)
        chat.prompt("/learning", None, "3 fewer decisions")
        chat.prompt("/why", None, "opened the previously cited range again")
        expect(both)  # periodically withhold the learned opening read
        chat.prompt("/learning", None, "Control completed")
        expect(one)
        flag = root / "model/diverge"
        flag.touch()
        expect(one, "A different answer.")
        flag.unlink()
        chat.prompt("/learning", None, "Routine retired")
        expect(both)
        expect(both)
        chat.prompt("/learning reset", None)
        expect(both)
        expect(one)
        source.write_bytes(source.read_bytes() + b"# invalidate\n")
        expect(both)
        expect(one)
        authorize(chat, "r")
        expect(both)
        expect(one)
        chat.prompt("/learning off", None, "Learning off")
        expect(both)
        chat.prompt("/forget", None)
        expect(both)
        chat.prompt("/learning", None, "Learning off")
        chat.prompt("/learning auto", None)
        expect(both)
        expect(one)
        chat.prompt("/help-level minimal", None)
        expect(both)
    with terminal(binary, root, env) as chat:
        chat.prompt("/help-level auto", None)
        before = len(records(root))
        chat.prompt("Recover from invalid action", None, ANSWER)
        chat.prompt("/why", None, "inspect example for turn 2")
        chat.prompt("Trial more help", None, ANSWER)
        chat.prompt("/why", None, "earlier task in this chat")
        chat.prompt("No carryover", None, ANSWER)
        require(len({row["prefix"] for row in records(root)[before:]}) == 1,
                "Targeted help invalidated the stable prefix")
        chat.prompt("/help-level guided", None)
        chat.prompt("Guided question", None, ANSWER)
        chat.prompt("/why", None, "Guided help")
        require(len(records(root)) - before == 9, "Intervention added an inference")
        guided = len(records(root))
        for opt in "ryr":
            authorize(chat, opt)
            chat.prompt("Guide me through @cart.py:1-2", None, ANSWER)
            shape = "answer or edit" if opt == "y" else "finish"
            chat.prompt("/why", None, shape + " example for turn 1")
        recent = records(root)[guided:]
        require([r["operation"] for r in recent] == ["finish"]*3
                and len({r["prefix"] for r in recent}) == 1,
                "Changing access or adding a scoped example cost a turn or reset the prefix")
    with terminal(binary, root, env) as chat:
        authorize(chat, "r")
        chat.prompt("/help-level auto", None)
        def paired(goal, n):
            before = len(records(root))
            chat.prompt(goal, None, ANSWER)
            seen = [row["operation"] for row in records(root)[before:]]
            require(seen == ["inspect"]*(n-1)+["finish"], (goal, n, seen))

        for count in (3,1,1,1,3,1):
            paired("Cite both lines", count)
        chat.prompt("/learning", None, "8 fewer decisions")
        chat.prompt("/learning", None, "832 fewer reported tokens")
        chat.prompt("/why", None, "opened the previously cited ranges together")
        for case in ("Only cite one", "Two overlapping ranges"):
            chat.prompt("/forget", None)
            paired(case,3)
            paired(case,3)
        chat.prompt("/forget", None)
        paired("Expensive repeat",3)
        paired("Expensive repeat",1)
        chat.prompt("/learning", None, "Routine retired")
        paired("Expensive repeat",3)
        chat.prompt("/forget", None)
        paired("Incomplete counters", 2)
        paired("Incomplete counters", 2)
        chat.prompt("/forget", None)
        paired("Counters lost", 2)
        omitted = root / "model/omit-cache"
        omitted.touch()
        paired("Counters lost", 1)
        omitted.unlink()
        chat.prompt("/learning", None, "Routine retired")
        paired("Counters lost", 2)
        chat.prompt("/forget", None)
        named = "Locate `price`"
        paired(named, 2)
        chat.prompt("/learning", None, "One named search matched")
        for count in (1, 1, 1, 2, 1):
            paired(named, count)
        chat.prompt("/why", None, "searched the approved project again")
        chat.prompt("/learning", None, "4 fewer decisions")
        changed = root / "project/unrelated.py"
        changed.write_bytes(b"number = 1\n")
        paired(named, 2)  # invalidated by any change in the search scope
        paired(named, 1)
        chat.prompt("/forget", None)
        paired(named, 2)
        chat.prompt("/learning off", None)
        paired(named, 2)
        chat.prompt("/learning auto", None)
        for case in ("Locate price", "Locate `total`", "Locate `price` here",
                     "Locate `price` and `tax`", "Locate `price"):
            chat.prompt("/forget", None)
            paired(case, 2)
            paired(case, 2)
    local_tools(binary, root, env)
    drafts(binary, root, env)
    with terminal(binary, root, env) as chat:
        authorize(chat, "r")
        before = len(records(root))
        chat.prompt("Read cart.py and find the price.", None, ANSWER)
        chat.prompt("Explain @cart.py:1", None, ANSWER)
        require([row["operation"] for row in records(root)[before:]] == ["finish", "finish"],
                "Chooser was not eliminated")
        chat.prompt("Explain @./missing.py", None, "exact approved project file")
        chat.prompt(b"\x15Explain @../outside.py\r", None, "exact approved project file")
        require(len(records(root)) == before+2, "Unknown explicit file dispatched")
        chat.prompt("Read the price twice", None, ANSWER)
        require([row["operation"] for row in records(root)[-3:]] == ["inspect", "inspect", "finish"],
                "Repeated read was skipped, counted as progress or sent twice")
    with terminal(binary, root, env) as chat:
        authorize(chat, "r")
        count = len(records(root))
        original = source.read_bytes()
        trigger = root / "model/save-during-setup"
        trigger.touch()
        chat.prompt("Explain @cart.py:1", None, "Selected source")
        require(not trigger.exists() and len(records(root))==count and source.read_bytes()!=original,
                "Source changed during preparation but a request escaped or an edit was lost")
    for index in range(48):
        (root/"project"/f"item_{index:03}.py").write_text(f"item = {index}\n")
    with terminal(binary, root, env) as chat:
        authorize(chat, "r")
        n = len(records(root))
        for i in range(8):
            chat.prompt(f"Look up the price for option {i}", None, ANSWER)
        projected = records(root)[n:]
        require(len(projected)==16 and projected[0]["prefix_bytes"] is None,
                "Missing requests or cross-session prefix")
        pairs = [row["prefix_bytes"] for row in projected[1:]]
        require(all(x["common"] >= x["original_common"] for x in pairs)
                and all(x["common"] >= x["original_common"]+1000 for x in pairs[1::2]),
                "A new question displaced identical project metadata")
        stats = {field: sum(row[field] for row in pairs) for field in pairs[0]}
    return dict(requests=len(records(root)), common_prefix_bytes=stats, dispatch_guard="passed", repeated_read="passed", references="passed", drafts="passed", cache_reports="synthetic", follow_up="passed", learning="passed", learned_search="passed", local_tools="passed", coaching="passed", recovery_lookup="passed",
                permissions="stable", invalid_counter="rejected", scope_rotation="passed")


def run(binary, root):
    env = dict(PATH=os.defpath, HOME=str(root), BOLT_LOCAL_SECRET=secrets.token_hex(32),
               LANG="C.UTF-8", TERM="xterm-256color")
    (root / "project").mkdir()
    (root / "project" / FILE).write_bytes(BODY)
    with subprocess.Popen([sys.executable, "-ISB", HERE, "--fixture", root / "model"],
                          cwd=root, stdout=subprocess.PIPE, env=env) as proc:
        try:
            require(select.select([proc.stdout], [], [], 5)[0] and
                    proc.stdout.readline().strip() == os.fsencode(root / "model/profile.json"),
                    "Synthetic model fixture failed")
            return verify(binary, root, env)
        finally:
            proc.terminate()
            proc.wait(timeout=5)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--fixture"]:
        fixture(Path(sys.argv[2]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("binary", type=Path)
        args = parser.parse_args()
        if not sys.platform.startswith("linux"):
            parser.error("The prefix cache pilot currently requires Linux.")
        with tempfile.TemporaryDirectory(prefix="conv-") as tmp:
            print(json.dumps(run(args.binary.resolve(strict=True), Path(tmp))))
