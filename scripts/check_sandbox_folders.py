#!/usr/bin/env python3
"""Pin cross-folder results and omissions through chat, an edit and concurrent source saves."""
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import check_sandbox as case
from check_sandbox import START, authorize, lines, records, reply, require, terminal, tool

BASE = "../Billing Kit"
PATH = BASE + "/lib/rate.py"
BODY = "# café\nRATE = 41\n"
SIDE = "export const label = 'public';\n"
FIND = "Find the sibling rate"
EDIT = "Edit and search again"
FOLLOW = "Find my pending rate"
GUEST = "Search alone cannot run"
ABSENCE = "Check for an absent label"
CHANGE = "Change an unmentioned file"
MASK = "OMITTED_SOURCE"


def inspect(path, word):
    return dict(op="inspect", path=path, start=0, end=0, query=word)


def results(result, value=None):
    require(result["folder"] == BASE and result["files"] == 2 and result["omitted"] >= 4
            and "span" not in result and MASK not in json.dumps(result), "Unexpected search scope")
    found, = result["results"]
    expected = [] if value is None else [
        dict(path="lib/rate.py", byte=len("# café\n".encode()), line=2, excerpt=f"RATE = {value}")]
    require(found["hits"] == expected and found["matches"] == len(expected)
            and not found["truncated"], "Wrong hit or private contents")


def decide(ctx, root):
    goal, events = ctx["goal"], ctx["recent"]
    require(ctx["permissions"].get("sandboxed") and not ctx["permissions"]["host_commands"]
            and MASK not in json.dumps(ctx), "Input boundary changed")
    if not events:
        return inspect(BASE + "/**", "notYet" if goal in {ABSENCE, CHANGE} else "RATE =")
    last = events[-1]["result"]
    if goal == GUEST:
        require(not ctx["files"], "Directory scan opened files for the guest")
        if len(events) == 1:
            results(last, 41)
        else:
            require(len(events) == 2 and last.get("rejected"), "An unopened script ran")
        return tool("sandbox", BASE, "python3", "lib/rate.py")
    if len(events) == 1:
        results(last, None if goal in {ABSENCE, CHANGE} else 43 if goal == FOLLOW else 41)
        require(not any(f["opened"] for f in ctx["files"]), "A scan opened an input")
        return inspect(PATH, "RATE =")
    if goal == EDIT and events[-1]["op"] == "change":
        require(ctx["base"] == "r1", "Expected the edited generation")
        return inspect(BASE + "/**", "RATE =")
    if goal == EDIT and last.get("folder"):
        results(last, 43)
        require(last["base"] == "r1", "Wrong search generation")
        return reply("Private search returned 43.")
    line = last["citation"]
    n = 43 if goal == FOLLOW else 41
    require(line["text"] == f"RATE = {n}\n" and line["path"] == str(root/"Billing Kit/lib/rate.py"),
            "A search result could not be reopened")
    if goal == EDIT:
        return dict(op="change", base=ctx["base"], edits=[dict(span=line["span"], old="41", new="43")])
    if goal in {ABSENCE, CHANGE}:
        if goal == ABSENCE:
            (root/"Billing Kit/new.ts").write_text("const notYet = 0;\n")
        else:
            side = root / "Billing Kit/side.ts"
            old = side.stat()
            side.write_text(SIDE.replace("public", "notYet"))
            os.utime(side, ns=(old.st_atime_ns, old.st_mtime_ns))
        return reply("STALE SEARCH ANSWER", line["span"])
    return reply(f"Found rate {n}.", line["span"])


def verify(binary, root, env, _guest):
    kit, state = root / "Billing Kit", root / "state"
    library = kit / "lib"
    library.mkdir(parents=True)
    rate, side = library / "rate.py", kit / "side.ts"
    rate.write_text(BODY)
    side.write_text(SIDE)
    for name in ["lib/.hidden.py", "lib/secret_label.py", "lib/token.ts", "blind.txt", "vendor/rate.py"]:
        path = kit / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("RATE = 999 # " + MASK + "\n")
    scans, tasks = 0, []

    def local(cmd, *need, forbid=()):
        nonlocal scans
        start = len(records(root))
        output = "\n".join(lines(chat.step(("\x15"+cmd+"\r").encode(), START)))
        require(all(t in output for t in need) and all(t not in output for t in (*forbid, MASK, "RATE = 999"))
                and len(records(root)) == start, f"Wrong local result for {cmd} {output[-520:]!r}")
        scans += 1

    def run(goal, exits, actions):
        start, before = len(records(root)), set(state.glob("*.bolt"))
        os.write(chat.fd, b"\x15" + os.fsencode(goal) + b"\r")
        text = "\n".join(lines(chat.step(b"", START)))
        task, = set(state.glob("*.bolt")) - before
        rc, receipt, _ = case.receipt(binary, root, task.stem)
        ops = [r["operation"] for r in records(root)[start:]]
        report = receipt["sandboxed"]
        require(rc in exits and receipt["exit"] == rc and not receipt["unresolved_effects"]
                and not receipt["host_changes"] and not report["guest_attempts"] and not report["verified"]
                and ops == actions.split() and rate.read_text() == BODY,
                f"Wrong result for {goal} {rc} {ops} {text[-540:]!r}")
        if rc == 0:
            cite, = receipt["references"]
            require(cite["path"] == str(rate) and cite["line"] == 2 and cite["sandboxed"],
                    "Wrong source in final receipt")
        elif goal == EDIT:
            require(report["private_edits"] == 1 and report["changed_files"] == 1
                    and "Private search returned 43." in text, "Missing edited view")
        else:
            require("STALE SEARCH ANSWER" not in text and not receipt["answer"] and not receipt["references"],
                    "An obsolete answer escaped")
        tasks.append(dict(task=goal, operations=ops, exit=rc, host_changes=False, guest_runs=0))

    with terminal(binary, root, env) as chat:
        authorize(chat, "s")
        local('/find @"../Billing Kit" RATE =', 'lib/rate.py:2', 'RATE = 41', '2 files', '1 match')
        local('/find-all @"../Billing Kit" ["RATE =", "notYet"]', '1 match', '0 matches', 'lib/rate.py:2')
        local('/find @../other RATE', 'rate.py:1', 'RATE = 40')
        local(f'/find @"{kit}" RATE', 'lib/rate.py:2', 'RATE = 41')
        local('/find @../state RATE', 'outside system and private storage', forbid=('matches',))
        local('/find @../other/rate.py RATE', 'Choose a folder', forbid=('RATE = 40',))
        local('/find @../other', 'Use a folder and search term')
        local('/find @../Billing RATE', 'outside system', forbid=('RATE = 41',))
        local('/find @"../Billing Kit"RATE', 'Use a folder and search term')
        local('/find-all @"../Billing Kit" ["RATE","RATE"]', 'distinct', forbid=('RATE = 41',))
        dense = root / "dense"
        dense.mkdir()
        page = dense / "a.py"
        page.write_text("".join(f"HIT{n:02}\n" for n in range(23)))
        local('/find-all @../dense ["HIT","HIT22","never"]', '23 matches', 'Showing the first 8',
              '0 matches', 'HIT07', 'HIT22', forbid=('HIT08', 'HIT21'))
        # A rejected last file must withhold earlier hits too.
        broken = dense / "z.py"
        for content, diagnostic in [
            (b"\xff", 'complete UTF-8'),
            (b"a" * (128 * 1024 + 1), 'exceeds its byte limit'),
            (b"# -----BEGIN PRIVATE KEY-----\n", 'Withheld potential credentials'),
        ]:
            broken.write_bytes(content)
            local('/find @../dense HIT', diagnostic, forbid=('HIT00', '23 matches'))
        broken.unlink()
        alias = dense / "A.py"
        if not alias.exists():
            alias.write_text("HIT99\n")
            local('/find @../dense HIT', 'Case-aliased', forbid=('HIT00', 'HIT99'))
            alias.unlink()
        local('/find @../dense HIT', '23 matches', 'HIT00', forbid=('HIT08',))
        run('/ask ' + FIND, [0], 'inspect inspect finish')
        run(GUEST, [5], 'inspect run run')
        run(EDIT, [5], 'inspect inspect change inspect finish')
        local('/find @"../Billing Kit" RATE', 'RATE = 41', forbid=('RATE = 43',))
        run('/ask ' + FOLLOW, [0], 'inspect inspect finish')
        chat.prompt("/base", None, "Starting from disk")
        run('/ask ' + ABSENCE, [2, 5], 'inspect inspect finish')
        require((kit/"new.ts").read_text() == "const notYet = 0;\n", "New save disappeared")
        (kit/"new.ts").unlink()
        run('/ask ' + CHANGE, [2, 5], 'inspect inspect finish')
        require(side.read_text() == SIDE.replace("public", "notYet"), "Concurrent save lost")
        authorize(chat, "r")
        local('/find @"../Billing Kit" RATE', 'Choose Sandboxed', forbid=('RATE = 41',))
    return dict(local=scans, tasks=tasks, decisions=len(records(root)), peer=case.sha(HERE.parent/"check_sandbox.py"))


if __name__ == "__main__":
    case.HERE = HERE
    if sys.argv[1:2] == ["--fixture"]:
        case.decide = decide
        case.fixture(Path(sys.argv[2]))
    else:
        print(json.dumps(case.run(Path(sys.argv[1]).resolve(strict=True), False, check=verify),
                         sort_keys=True, indent=2))
