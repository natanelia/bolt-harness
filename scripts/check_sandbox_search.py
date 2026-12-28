#!/usr/bin/env python3
"""Match private search citations to exact files, bytes and edit epochs using real PTYs."""
import argparse
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import check_sandbox as case
from check_sandbox import START, authorize, lines, records, reply, require, terminal

# These files share a name, an opening line, and each private workspace's first local ID.
LOCAL = "rate.py"
OUTSIDE = "../other/rate.py"
PREFIX = "# résumé\n"
BODIES = {LOCAL: PREFIX + "RATE = 25\n", OUTSIDE: PREFIX + "RATE = 40\n"}
CASES = {
    "Local rate": (LOCAL, "RATE", 1),
    "Sibling rate": (OUTSIDE, "RATE", 1),
    "Exactly one KiB": ("edge.py", "edge", 1),
    "No automatic line with two hits": ("twice.py", "repeated", 2),
    "No automatic line with overlap": ("overlap.py", "aba", 1),
    "No automatic line over one KiB": ("long.py", "edge", 1),
    "No automatic line without a match": ("empty.py", "absent", 0),
}
BODIES.update({
    "edge.py": PREFIX + "# edge " + "a " * 508 + "\n",
    "long.py": PREFIX + "# edge " + "a " * 508 + "b\n",
    "twice.py": PREFIX + "print('repeated repeated')\n",
    "overlap.py": PREFIX + "print('ababa')\n",
    "empty.py": PREFIX + "pass\n",
})
UNIQUE = {"Local rate", "Sibling rate", "Exactly one KiB"}


def lookup(path, query="RATE"):
    return dict(op="inspect", path=path, start=0, end=0, query=query)


def line(path):
    return dict(op="inspect", path=path, start=2, end=2, query="")


def cite(result, root, path, text, base, write):
    hit = result.get("citation", result)
    full = str((root / "project" / path).resolve(strict=True))
    require(hit.get("base") == base and hit.get("path") == full and hit.get("start") == hit.get("end") == 2
            and hit.get("editable") is write and hit.get("text") == text and hit.get("span"),
            f"Wrong private line for {path} at {base}")
    if "citation" in result:
        require(result["matches"] == 1 and result["base"] == base and result["path"] == full
                and not result["truncated"] and (write or result["edit"] == "read only"),
                "Incorrect enclosing result")
    return hit["span"]


def decide(ctx, root):
    msg = ctx["goal"]
    rows = [i["result"] for i in ctx["recent"]]
    write = ctx["mode"] == "chat"
    require(ctx["permissions"].get("sandboxed") and not ctx["permissions"]["host_commands"]
            and ctx["permissions"]["private_edits"] == write and ctx["project"] == str(root/"project"),
            "Unbound search")
    if msg in CASES:
        path, word, count = CASES[msg]
        if not rows:
            return lookup(path, word)
        require(rows[0]["matches"] == count and "span" not in rows[0], "Bad occurrence count")
        if "citation" not in rows[0] and len(rows) == 1:
            return line(path)
        require(msg in UNIQUE or "citation" not in rows[0], "Ambiguous or unsupported line cited")
        key = cite(rows[-1], root, path, BODIES[path][len(PREFIX):], "r0", write)
        return reply("Read the second line.", key)
    if msg == "Raise the sibling rate" or msg == "Private follow up":
        if not rows:
            return lookup(OUTSIDE)
        if "changed" in rows[-1]:
            require(rows[-1]["changed"] == ["folder1/rate.py"], "Edited the wrong rate")
            return reply("Private sibling updated.")
        if "citation" not in rows[0] and len(rows) == 1:
            return line(OUTSIDE)
        expected = "RATE = 40\n" if write else "RATE = 42\n"
        key = cite(rows[-1], root, OUTSIDE, expected, ctx["base"], write)
        if write:
            return dict(op="change", base=ctx["base"], edits=[dict(span=key, old="40", new="42")])
        return reply("Draft has 42.", key)
    if msg == "Two file edit":
        if not rows:
            return lookup(LOCAL)
        if len(rows) == 1:
            return lookup(OUTSIDE)
        if len(rows) == 2:
            left = cite(rows[0], root, LOCAL, "RATE = 25\n", "r0", True)
            right = cite(rows[1], root, OUTSIDE, "RATE = 40\n", "r0", True)
            require(left != right, "Same-name searches returned the same handle")
            return dict(op="change", base="r0", edits=[dict(span=right, old="40", new="43")])
        if "rejected" in rows[-1]:
            require(ctx["base"] == "r1", "A stale citation installed an extra change")
            return lookup(LOCAL)
        if "changed" in rows[-1]:
            if ctx["base"] == "r1":
                # The other file still has identical bytes, but its old span
                # must have expired when the sibling changed.
                old = rows[0]["citation"]["span"]
                return dict(op="change", base="r1", edits=[dict(span=old, old="25", new="91")])
            require(ctx["base"] == "r2" and set(rows[-1]["changed"]) == {"project/rate.py"},
                    "Second edit used the wrong generation")
            return reply("Changed each rate once.")
        key = cite(rows[-1], root, LOCAL, "RATE = 25\n", "r1", True)
        return dict(op="change", base="r1", edits=[dict(span=key, old="25", new="27")])
    if msg == "Stale sibling":
        if not rows:
            return lookup(OUTSIDE)
        key = cite(rows[-1], root, OUTSIDE, "RATE = 40\n", "r0", False)
        path = root / "other/rate.py"
        before = path.stat()
        path.write_text(PREFIX + "RATE = 99\n")
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        return reply("OBSOLETE VALUE", key)
    raise ValueError("Unexpected operation")


def check(binary, root, env, control):
    for name, text in BODIES.items():
        (root / "project" / name).write_text(text)
    require(len(BODIES["edge.py"].splitlines(keepends=True)[1]) == 1024, "Wrong boundary")
    state, rows = root / "state", []

    def send(chat, goal, expected, actions, ref=None):
        start, before = len(records(root)), set(state.glob("*.bolt"))
        os.write(chat.fd, b"\x15" + os.fsencode(goal) + b"\r")
        text = "\n".join(lines(chat.step(b"", START)))
        new = set(state.glob("*.bolt")) - before
        require(len(new) == 1, f"Missing receipt {text[-450:]}")
        rc, r, events = case.receipt(binary, root, new.pop().stem)
        ops = [d["operation"] for d in records(root)[start:]]
        report = r["sandboxed"]
        require(rc in expected and r["exit"] == rc and ops == actions and not r["unresolved_effects"]
                and r["host_changes"] is False and report["verified"] is False and report["guest_attempts"] == 0,
                f"Wrong result {goal!r} {rc} {ops} {text[-500:]}")
        if ref:
            item, = r["references"]
            require(item["path"] == str((root/"project"/ref).resolve(strict=True)) and item["line"] == 2
                    and item["from"] == len(PREFIX.encode()) and item["to"] == len(BODIES[ref].encode())
                    and item["sandboxed"], "Wrong receipt citation")
        if goal.endswith("Stale sibling"):
            require("OBSOLETE VALUE" not in text and not r["references"] and not r["answer"],
                    "Stale answer released")
        else:
            require(r["answer"] and r["answer"] in text, "Missing terminal answer")
        rows.append(dict(goal=goal, actions=ops, exit=rc, edits=report["private_edits"],
                         changed=report["changed_files"], refs=len(r["references"])))
        return r, events

    def actions(*tail, unique=True):
        return ["inspect"] * (1 if unique and not control else 2) + list(tail)

    with terminal(binary, root, env) as chat:
        authorize(chat, "s")
        for name, (path, _, _) in CASES.items():
            send(chat, "/ask " + name, [0], actions("finish", unique=name in UNIQUE), path)
        draft, _ = send(chat, "Raise the sibling rate", [5], actions("change", "finish"))
        require(draft["sandboxed"]["changed_files"] == 1, "Missing draft")
        send(chat, "/ask Private follow up", [0], actions("finish"), OUTSIDE)
        chat.prompt("/base", None, "Starting from disk")
        if not control:
            both, _ = send(chat, "Two file edit", [5],
                           ["inspect", "inspect", "change", "change", "inspect", "change", "finish"])
            require(both["sandboxed"]["private_edits"] == both["sandboxed"]["changed_files"] == 2, "Missing second draft change")
            chat.prompt("/base", None, "Starting from disk")
            send(chat, "/ask Stale sibling", [2, 5], ["inspect", "finish"])
    for path, body in BODIES.items():
        expected = PREFIX + "RATE = 99\n" if not control and path == OUTSIDE else body
        require((root / "project" / path).read_text() == expected, "Host change or missing editor save")
    return dict(control=control, decisions=len(records(root)), cases=rows, host_changes=False,
                stale_checked=not control, peer=case.sha(HERE.parent/"check_sandbox.py"))


if __name__ == "__main__":
    case.HERE = HERE
    if sys.argv[1:2] == ["--fixture"]:
        case.decide = decide
        case.fixture(Path(sys.argv[2]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("binary", type=Path)
        parser.add_argument("--control", action="store_true", help="Prior reference without automatic lines")
        args = parser.parse_args()
        print(json.dumps(case.run(args.binary.resolve(strict=True), args.control, check=check),
                         indent=2, sort_keys=True))
