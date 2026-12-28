#!/usr/bin/env python3
"""Test explicit cross-folder references before the first local model decision."""
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import check_sandbox as case
from check_sandbox import START, authorize, lines, records, reply, require, terminal

ASK = "Compare @../other/tax.py:2 with @./total.py:1-2 and @../other/tax.py:2."
QUOTED = 'Inspect @"../Cart Library/fees.mjs":1 and @../other/tax.py:3'
DRAFT = "Make the rate 42 in @../other/tax.py:2"
FOLLOW = "Check @../other/tax.py"
STALE = "Check @../other/volatile.py:1"
DISK = "Read @../other/tax.py:2-2"
SOURCE = "TRAP = 'keep-this-line-local'\nRATE = 40\nOTHER = 7\n"
AFTER = SOURCE.replace("40", "42")
BLOCKED = [
    'See @./total.py:1 and @"../Cart Library/fees.mjs:1',
    "See @./total.py:1 and @../other/tax.py:3-6",
    "See @./total.py:1 and @../other/tax.py:02",
    "See @../other/tax.py @../other/.env",
    "Check @../other/key.pem", "Check @../other/gone.py", "Check @../other/link.py",
    "Check @../other", "Check @../third/large.ts:1-2", "Check @../third/large.ts:1 @../third/large.ts:2",
    "See @../third/../other/tax.py", "See @../other/tax.py:1-201",
]


def decide(ctx, root):
    goal = ctx["goal"]
    recent = ctx["recent"]
    if goal == "Probe permission":
        require(all(token not in json.dumps(ctx) for token in
                    (str(root/"other/tax.py"), "../other/tax.py", "RATE = 42", "keep-this-line-local")),
                "A sibling reference survived narrower permissions")
        return case_decide(ctx, root)
    require(ctx["permissions"].get("sandboxed") and not ctx["permissions"]["host_commands"]
            and ctx["project"] == str(root/"project"), "Unexpected authority")
    with (root / "delivered").open("a") as f:
        print("frame", file=f)
    require(recent and recent[0]["op"] == "inspect", "The first observation must be the selected file")
    head = recent[0]["result"]
    if goal == STALE:
        item = root / "other/volatile.py"
        require(head["text"] == "BEFORE = 1\n", "No original selection")
        stat = item.stat()
        item.write_text("BEFORE = 2\n")
        os.utime(item, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        return reply("obsolete answer", head["span"])
    if goal == ASK:
        first, second = head["ranges"]
        require(first["text"] == "RATE = 40\n" and first["path"] == str(root/"other/tax.py")
                and first["start"] == first["end"] == 2 and second["text"] == case.ENTRY
                and second["path"] == str(root/"project/total.py")
                and first["span"] != second["span"] and "keep-this-line-local" not in json.dumps(ctx),
                "Wrong first-turn selection")
        return reply("Compared both definitions.", first["span"], second["span"])
    if goal == QUOTED:
        first, second = head["ranges"]
        require(first["text"] == case.JS_SOURCE and first["path"] == str(root/"Cart Library/fees.mjs")
                and second["text"] == "OTHER = 7\n", "Wrong quoted reference")
        return reply("Both inspected.", first["span"], second["span"])
    if goal == DRAFT:
        if len(recent) == 1:
            require(head["text"] == "RATE = 40\n" and head["editable"], "Wrong private preimage")
            return dict(op="change", base=ctx["base"], edits=[dict(span=head["span"], old="40", new="42")])
        require(len(recent) == 2 and recent[-1]["op"] == "change" and ctx["base"] == "r1",
                "A selected line was not privately changed")
        return reply("Private rate changed.")
    if goal == FOLLOW:
        require(head["text"] == AFTER, "An explicit follow-up ignored the active private draft")
        return reply("Private value is 42.", head["span"])
    if goal == DISK:
        require(head["text"] == "RATE = 40\n", "An explicit disk reference reused stale content")
        return reply("Disk value is 40.", head["span"])
    if goal.startswith("Absolute "):
        require(head["text"] == "OTHER = 7\n" and head["start"] == 3, "Wrong absolute reference")
        return reply("Third line.", head["span"])
    raise AssertionError("An unauthorized selection was delivered")


def verify(binary, root, env, guest):
    del guest
    sibling = root / "other/tax.py"
    sibling.write_text(SOURCE)
    decoy = root/"project/tax.py"
    decoy.write_text("RATE = 9000\n")
    (root/"other/link.py").symlink_to(sibling)
    (root/"third/large.ts").write_text(("a" * 6800 + "\n") * 2)
    sources = [sibling, decoy, root/"project/total.py", root/"other/.env", root/"third/large.ts", root/"Cart Library/fees.mjs"]
    def original():
        return [(p.read_bytes(), p.stat().st_ino, p.stat().st_mtime_ns, p.stat().st_mode) for p in sources]
    pinned = original()
    (root/"delivered").touch()
    state = root/"state"

    def send(chat, goal, expected, ops):
        known = set(state.glob("*.bolt"))
        calls = len(records(root))
        os.write(chat.fd, b"\x15"+os.fsencode(goal)+b"\r")
        out = "\n".join(lines(chat.step(b"", START)))
        tasks = set(state.glob("*.bolt")) - known
        require(len(tasks) == 1, f"Expected one receipt for {goal!r} {out[-540:]}")
        rc, record, _ = case.receipt(binary, root, tasks.pop().stem)
        require(rc in expected and rc == record["exit"] and not record["host_changes"]
                and not record["unresolved_effects"] and [r["operation"] for r in records(root)[calls:]] == ops,
                f"Wrong terminal result for {goal!r} {rc} {out[-540:]}")
        require(original() == pinned and "obsolete answer" not in out
                and "obsolete answer" not in json.dumps(record), "Unexpected change or stale answer")
        return record

    with terminal(binary, root, env) as chat:
        authorize(chat, "s")
        send(chat, ASK, [0], ["finish"])
        send(chat, QUOTED, [0], ["finish"])
        send(chat, f"Absolute @{sibling}:3", [0], ["finish"])
        reached = (root/"delivered").read_bytes()
        for example in BLOCKED:
            send(chat, example, [2, 5], [])
        require((root/"delivered").read_bytes() == reached, "A rejected request reached the model")
        report = send(chat, DRAFT, [5], ["change", "finish"])
        require(report["sandboxed"]["private_edits"] == 1, "Private edit missing")
        send(chat, FOLLOW, [0], ["finish"])
        chat.prompt("/base", None, "Starting from disk")
        send(chat, DISK, [0], ["finish"])
        (root/"other/volatile.py").write_text("BEFORE = 1\n")
        send(chat, STALE, [5], ["finish"])
        require((root/"other/volatile.py").read_text() == "BEFORE = 2\n", "External change lost")
        authorize(chat, "r")
        count = len(records(root))
        chat.prompt(ASK, None, "exact approved project file")
        require(len(records(root)) == count, "A revoked reference reached the model")
        send(chat, "Probe permission", [0], ["inspect", "finish"])
        keys = {(item["key"], item["prefix"]) for item in records(root)}
        require(len(keys) == 1, "The decoder prefix or routing key changed")
    return dict(refused=len(BLOCKED)+1, stale=1, decisions=len(records(root)), grants=2, private_edits=1, host_changes=False)


if __name__ == "__main__":
    case.HERE = HERE
    if sys.argv[1:2] == ["--fixture"]:
        case_decide = case.decide
        case.decide = decide
        case.fixture(Path(sys.argv[2]))
    else:
        print(json.dumps(case.run(Path(sys.argv[1]).resolve(strict=True), False, check=verify),
                         indent=2, sort_keys=True))
