#!/usr/bin/env python3
"""Drive Sandboxed chat over a real terminal with a synthetic local peer.

Never relies on developer credentials, files or host commands. With --guest,
the sealed Linux profile is required. Otherwise there is no process execution
on behalf of the peer. Cache counters are simulated, not performance data.
"""
import argparse
from collections import Counter
import hashlib
import json
import os
import platform
from pathlib import Path
import re
import secrets
import select
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
from check_chat import receive
from check_evidence import digest
from check_upgrade10 import canonical, parse
from check_chat_export import type_code
from check_conversation import authorize, records, terminal
from check_statusline import START, AT_INPUT, lines
from compare import require

ENTRY = "from folder1.rate import RATE\nprint('result', RATE + 2)\n"
SOURCE = "RATE = 40\n"
SENTINEL = "private sibling reference"
JS_SOURCE = "export const fee = 550;\n"
JS_ENTRY = (
    "import {fee} from '../folder1/fees.mjs';\n"
    "import {existsSync, writeFileSync} from 'node:fs';\n"
    "const scratch = '/tmp/bolt-cart-probe';\n"
    "if (existsSync(scratch) || existsSync('./total.py')) process.exit(9);\n"
    "writeFileSync(scratch, String(fee));\n"
    "console.log(process.argv[2], 2400 + fee);\n"
)


def read(path):
    return dict(op="inspect", path=str(path), start=1, end=0, query="")


def reply(text, *refs):
    return dict(op="finish", refs=list(refs), answer=text)


def tool(name, cwd, *argv):
    return dict(op="run", name=name, cwd=cwd, argv=list(argv))


def decide(ctx, root):
    """Drive the exported schema using only current paths, spans and epochs."""
    recent = ctx["recent"]
    goal = ctx["goal"]
    info = ctx["permissions"]
    items = [obs["result"] for obs in recent]
    fresh = [item for item in items if "span" in item]
    if goal == "Probe permission":
        if not info.get("sandboxed"):
            require(SENTINEL not in json.dumps(ctx), "Private evidence survived a narrower grant")
        return (reply("File inspected.", fresh[0]["span"]) if fresh else read("total.py"))
    if goal == "Unknown command under full":
        require(info["host_commands"], "Expected Full access")
        return tool("sandbox", "project", "python3", "total.py")
    require(info.get("sandboxed") and not info["host_commands"] and not info["project_edits"]
            and info["private_edits"] == (ctx["mode"] == "chat"), f"Wrong sandbox scope {info}")
    require(ctx["project"] == str(root / "project"), "Project anchor moved")
    if goal == "Missing runner":
        if not items:
            return read("would_run.py")
        require(len(items) == 1 and fresh[0]["copy"] == "project/would_run.py",
                "Unexpected dispatch after isolation failed")
        return tool("sandbox", "project", "python3", "would_run.py")
    if goal == "Forbidden command":
        return tool("host", str(root / "project"), "/bin/false")
    if goal == "Wrong guest program":
        return tool("sandbox", "project", "/bin/false", "total.py")
    if goal == "No guest on a question":
        return tool("sandbox", "project", "python3", "total.py")
    if goal in {"Which private rate", "Increase private rate", "Conflict in follow up",
                "Test both carried changes", "Expect disk", "Check sparse folder"}:
        if not fresh and goal != "Expect disk":
            require(len(ctx["files"]) > 0 and all(not f["opened"] and f["private"] for f in ctx["files"]),
                    "Old capabilities or previously opened files entered the next message")
            require(all(f["editable"] == info["private_edits"] for f in ctx["files"]),
                    "Stale private edit authority")
        if not fresh:
            if goal == "Expect disk":
                require(not ctx["files"], "A released private draft survived")
            return read("../other/rate.py")
        if goal == "Expect disk":
            require(fresh[0]["text"] == SOURCE, "Draft data survived a return to disk")
            return reply("Disk data.", fresh[0]["span"])
        if goal == "Check sparse folder":
            require(fresh[0]["copy"] == "folder2/rate.py", "Lost virtual name")
            if len(fresh) == 1:
                return read("../third/more.py")
            require(fresh[-1]["copy"] == "folder1/more.py", "Missing fresh folder number")
            return reply("Names preserved.", fresh[-1]["span"])
        if goal == "Which private rate":
            require(fresh[0]["text"] == "RATE = 60\n" and not fresh[0]["editable"],
                    "Fresh question lost the private draft or retained edit rights")
            return reply("Private rate is sixty.", fresh[0]["span"])
        if goal == "Test both carried changes":
            if len(fresh) == 1:
                return read("total.py")
            if len(items) == 2:
                return tool("sandbox", "project", "python3", "total.py")
            require(items[-1]["code"] == 0 and items[-1]["stdout"] == "result 70\n",
                    f"Guest lost the follow-up diff {items[-1]}")
            return reply("Current draft returned seventy.")
        if len(items) == 1:
            return dict(op="change", base=ctx["base"], edits=[
                dict(span=fresh[0]["span"], old="missing" if goal.startswith("Conflict") else "60", new="67")
            ])
        if "rejected" in items[-1]:
            return reply("Stayed on the earlier draft.", fresh[0]["span"])
        return reply("Rate increased privately.")
    if goal == "Seed sparse folder":
        if not fresh:
            return read("../third/more.py")
        if len(fresh) == 1:
            return read("../other/rate.py")
        if len(items) == 2:
            return dict(op="change", base=ctx["base"],
                        edits=[dict(span=fresh[-1]["span"], old="40", new="66")])
        return reply("Saved only in folder two.")
    if goal == "Test both JavaScript files":
        if not items:
            return read("cart.mjs")
        if len(items) == 1:
            return read("../Cart Library/fees.mjs")
        if len(items) == 2:
            require(fresh[0]["text"] == JS_ENTRY and fresh[1]["text"] == JS_SOURCE
                    and fresh[1]["copy"] == "folder1/fees.mjs", "Wrong JavaScript inputs")
            return dict(op="change", base=ctx["base"], edits=[
                dict(span=fresh[1]["span"], old="550", new="600"),
                dict(span=fresh[0]["span"], old="2400", new="2500")])
        if len(items) == 3:
            require(set(items[-1]["changed"]) == {"project/cart.mjs", "folder1/fees.mjs"},
                    "Missing JavaScript change")
            return tool("sandbox", "project", "node", "cart.mjs", "first cart")
        value = items[-1]
        label = "first cart" if len(items) == 4 else "second cart"
        require(value["code"] == 0 and value["stdout"] == label+" 3100\n" and not value["verified"],
                "JavaScript lost a draft, argument or clean scratch")
        if len(items) == 4:
            return tool("sandbox", "project", "node", "cart.mjs", "second cart")
        return reply("The edited cart total is 3100.")
    if goal == "Test both script failure":
        if not items:
            return read("stop.ts")
        if len(items) == 1:
            return tool("sandbox", "project", "node", "stop.ts")
        require(items[-1]["code"] == 7 and items[-1]["stderr"] == "stopped 7\n"
                and items[-1]["verified"] is False, "Guest lost the real exit code")
        return reply("Program exited with 7.")
    if goal == "Inspect sibling":
        if not items:
            return read("../other")
        if len(items) == 1:
            require(items[0].get("directory") and items[0]["text"] == "rate.py\n",
                    f"Unexpected listing {items}")
            return read(root / "other" / "rate.py")
        require(len(items) == 2 and items[1]["text"] == SOURCE, "Sibling source unavailable")
        return reply(SENTINEL, fresh[-1]["span"])
    if goal.startswith("Reject file "):
        return read(goal.split(" ", 2)[-1])
    if goal == "Refuse new content":
        if not fresh:
            return read("../other/rate.py")
        target = root / "other" / "rate.py"
        before = target.stat()
        target.write_text("RATE = 41\n")
        os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns))
        return reply("obsolete answer", fresh[-1]["span"])
    if goal == "Refuse revoked grant":
        if not fresh:
            return read("../other/rate.py")
        grant, = (root / "state").glob("trust-*")
        grant.unlink()
        return reply("obsolete answer", fresh[-1]["span"])
    if goal == "Read shadowed spelling":
        if not fresh:
            return read("total.py")
        if len(fresh) == 1:
            return read("project/total.py")
        require(fresh[-1]["text"] == "VALUE = 3\n" and fresh[-1]["copy"] == "project/project/total.py",
                "A virtual copy name shadowed a real relative path")
        return reply("No alias.", fresh[-1]["span"])
    require(goal in {"Adjust both", "Test both", "Late conflict", "Stale span",
                     "Do not change", "Limit edits"}, f"Unexpected goal {goal}")
    if not items:
        return read("total.py")
    if "rejected" in items[-1]:
        return reply("Could not edit.", *[f["span"] for f in fresh if f["base"] == ctx["base"]])
    if len(fresh) == 1:
        return read("../other/rate.py")
    if len(items) == 2:
        a, b = fresh
        require(a["text"] == ENTRY and a["copy"] == "project/total.py" and b["text"] == SOURCE
                and b["copy"] == "folder1/rate.py" and a["span"] != b["span"], "Bad copy IDs")
        return dict(op="change", base=ctx["base"], edits=[
            dict(span=b["span"], old="40", new="60"),
            dict(span=a["span"], old="wrong" if goal == "Late conflict" else "+ 2", new="+ 3"),
        ])
    require(ctx["base"] == "r1" and recent[-1]["base"] == "r1", f"Stale epoch {recent[-1]}")
    if goal == "Stale span":
        return dict(op="change", base="r1", edits=[dict(span=fresh[0]["span"], old="+ 3", new="+ 9")])
    if len(items) == 3:
        require(set(items[-1]["changed"]) == {"project/total.py", "folder1/rate.py"}, "Incomplete change")
        return read("../other/rate.py")
    newest = fresh[-1]
    require(newest["text"] == "RATE = 60\n" and newest["span"] != fresh[1]["span"], "Lost private bytes")
    if goal == "Limit edits":
        return dict(op="change", base="r1", edits=[dict(span=newest["span"], old="60", new="61")])
    if goal == "Test both":
        if len(items) == 4:
            return tool("sandbox", "project", "python3", "total.py")
        result = items[-1]
        require(result["code"] == 0 and result["stdout"] == "result 63\n" and not result["verified"],
                f"Guest did not see both private changes {result}")
    return reply("Two private edits ready.", newest["span"])


def fixture(directory):
    sys.path.insert(0, str(HERE.parents[1] / "integrations" / "local"))
    import peer

    class Script(peer.PrefixSession):
        def __init__(self):
            self.key = self.expiry = None

        def clear(self):
            self.key = None

        def retain(self):
            pass

        def remaining(self):
            return None

        def infer(self, request, checkpoint, pid, profile, key):
            prefix, data = request["prompt"].removesuffix("\n").rsplit("\n", 1)
            scope = request["cache_scope"]
            static = json.dumps([prefix, request["response_schema"]], ensure_ascii=False)
            ctx = peer.strict_object(data)
            action = decide(ctx, directory.parent)
            with (directory / "records").open("a") as stream:
                print(json.dumps(dict(key=scope, prefix=hashlib.sha256(static.encode()).hexdigest(),
                                      operation=action["op"], goal=ctx["goal"])), file=stream)
            cached = 75 if self.key == scope else 0
            self.key = scope
            return dict(input_tokens=100, cached_input_tokens=cached, output_tokens=4, action=action)

    peer.serve(directory, 128, peer.FIXTURE, Script(), bytes.fromhex(os.environ["BOLT_LOCAL_SECRET"]))


def receipt(binary, root, task):
    child = subprocess.run([binary, "explain", task, "--state", root / "state", "--json"],
                           cwd=root / "project", capture_output=True, timeout=10,
                           env=dict(HOME=str(root), PATH=""))
    events = list(map(json.loads, child.stdout.splitlines()))
    last = events[-1]
    require("receipt" in last, f"Cannot replay {task} {str(last)[:400]}")
    return child.returncode, last["receipt"], events


def check_package(target, root, preview, task_id, record):
    """Reconstruct both manifest revisions and the exported envelope independently."""
    require({file.name for file in target.iterdir()} == {"change.patch", "sandbox.json", "COMPLETE"},
            "Unexpected package inventory")
    patch = (target / "change.patch").read_bytes()
    data = (target / "sandbox.json").read_bytes()
    seal = digest("bolt.sandbox.export/1", patch, data).encode()
    require((target / "COMPLETE").read_bytes() == seal and seal in preview,
            "Package differs from the approved digest")
    encoded = json.dumps(patch.decode(), ensure_ascii=False).encode()
    mapping = parse(data)
    expected = dict(schema="bolt.sandbox.export/1", task=task_id, verified=False, host_changes=False,
                    paths="private copies", changes=mapping["changes"], patch_digest=digest("bolt.patch/1", encoded),
                    report_digest=record["sandboxed"]["digest"])
    require(canonical(mapping) == canonical(expected), "Inconsistent sandbox manifest")
    expected = {"project/total.py": (root / "project/total.py", ENTRY, ENTRY.replace("+ 2", "+ 3")),
                "folder1/rate.py": (root / "other/rate.py", SOURCE, "RATE = 60\n")}
    require(len(mapping["changes"]) == 2 and str(root).encode() not in patch, "Private path or file count")
    tail = patch
    for item in mapping["changes"]:
        name = item["name"]
        require(name in expected, "Unexpected private path")
        path, before, after = expected.pop(name)
        mode = path.stat().st_mode & 0o7777
        require(item["path"] == str(path) and path.read_text() == before, "Original path mismatch")
        for key, value in (("before", before), ("after", after)):
            content = digest("bolt.file/1", value.encode())
            revision = digest("bolt.working/1", name.encode(), b"file", mode.to_bytes(4, "big"), content.encode())
            manifest = dict(path=name, mode=mode, present=True, bytes=len(value.encode()),
                            content=content, revision=revision)
            require(canonical(item[key]) == canonical(manifest), "Wrong input or candidate revision")
        n = item["patch_bytes"]
        require(type(n) is int and 0 < n <= len(tail), "Invalid private diff length")
        part, tail = tail[:n], tail[n:]
        first = f"--- a/{name}\n+++ b/{name}\n".encode()
        require(part.startswith(first + b"@@ ") and part.endswith(b"\n"), "Wrong private diff header")
        lines = part[len(first):].decode().splitlines(keepends=True)[1:]
        require(all(line[0] in " +-" for line in lines)
                and "".join(line[1:] for line in lines if line[0] != "+") == before
                and "".join(line[1:] for line in lines if line[0] != "-") == after,
                "Private diff does not reconstruct the reviewed change")
    require(not expected and not tail, "Unaccounted file or patch bytes")


def verify(binary, root, env, guest):
    state = root / "state"
    results = Counter()
    bindings = set()
    guest_runs = []
    tasks = set()

    def task(chat, goal, status, expect=None):
        previous = set(state.glob("*.bolt"))
        os.write(chat.fd, b"\x15"+os.fsencode(goal)+b"\r")
        if goal.startswith("Test both"):
            out = bytearray()
            deadline = time.monotonic() + 160
            while not (START in out and AT_INPUT.search(out)):
                require(len(out) < 128 * 1024 and select.select([chat.fd], [], [], max(0, deadline - time.monotonic()))[0],
                        f"Guest timed out {out[-350:]!r}")
                out.extend(os.read(chat.fd, 8192))
        else:
            out = chat.step(b"", START)
        text = "\n".join(lines(out))
        new = set(state.glob("*.bolt")) - previous
        require(len(new) == 1 and (expect is None or expect in text),
                f"Unexpected chat output for {goal!r}: {text[-1050:]}")
        task_id = new.pop().stem
        rc, record, events = receipt(binary, root, task_id)
        require(rc in status, f"Unexpected status for {goal} ({rc}) {text[-900:]}")
        require(record["schema"] == "bolt.receipt/1" and record["task"] == task_id and task_id not in tasks
                and record["exit"] == rc and not record["unresolved_effects"], "Inconsistent terminal receipt")
        tasks.add(task_id)
        bindings.add(record["checker"])
        if goal not in ("Probe permission", "Unknown command under full"):
            report = record.get("sandboxed", {})
            require(report.get("verified") is False and record["host_changes"] is False,
                    f"Invalid sandbox evidence {str(record)[:360]}")
            if report["guest_attempts"]:
                guest_runs.append(dict(case=goal, guest_profile=record["guest_profile"], image=record["runner"],
                                       private_edits=report["private_edits"], changed_files=report["changed_files"],
                                       attempts=report["guest_attempts"], script_exits=report["script_exits"],
                                       verified=report["verified"], host_changes=record["host_changes"], exit=rc))
        results[rc] += 1
        return task_id, record, events

    def untouched():
        require((root / "project/total.py").read_text() == ENTRY and
                (root / "other/rate.py").read_text() == SOURCE and
                (root / "Cart Library/fees.mjs").read_text() == JS_SOURCE and
                (root / "project/cart.mjs").read_text() == JS_ENTRY, "Original files changed")
        require(not list(state.glob("*-original")) and not list(state.glob("*.install")), "Host write staged")

    with terminal(binary, root, env) as chat:
        for idx, letter in enumerate("rysfry"):
            footer = authorize(chat, letter)
            if idx:
                require(footer.startswith(f"{2*idx} requests · {75*(2*idx-1)} cached · "), f"Cache lost {footer}")
            task(chat, "Probe permission", [0], "File inspected.")
        rows = records(root)
        require(len(rows) == 12 and len({row["key"] for row in rows}) == 1 and
                len({row["prefix"] for row in rows}) == 1, "Permission change reset cache routing or static prompt")
        authorize(chat, "s")
        chat.prompt("/view ../other/rate.py", None, "RATE = 40")
        require(len(records(root)) == 12, "A local view called the model")
        task(chat, "Inspect sibling", [0], SENTINEL)
        authorize(chat, "r")
        task(chat, "Probe permission", [0], "File inspected.")
        authorize(chat, "s")
        task(chat, "Read shadowed spelling", [0], "No alias.")
        task_id, record, events = task(chat, "Adjust both", [5], "Two private edits ready.")
        require(any("folder1/rate.py" in str(row) and "RATE = 60" in str(row) for row in events),
                "Explicit JSON review dropped the private diff")
        require(record["sandboxed"]["private_edits"] == 1 and record["sandboxed"]["changed_files"] == 2,
                f"Missing two-file change {record['sandboxed']}")
        untouched()
        _, continued, _ = task(chat, "/ask Which private rate", [0], "Private rate is sixty.")
        require(continued["sandboxed"]["prior"] == {"task": task_id, "digest": record["sandboxed"]["digest"]}
                and continued["usage"]["edits"] == 0, "Missing fresh receipt or inherited edit counters")
        chat.prompt("/review", None, "folder1/rate.py")
        for folder in ("project", "other", "state"):
            blocked = root / folder / "review"
            chat.prompt(f"/export {blocked}", None, "outside")
            require(not blocked.exists(), "Wrote an export inside a source or state folder")
        task(chat, "Conflict in follow up", [5], "Stayed on the earlier draft.")
        target = root / "review"
        os.write(chat.fd, f"\x15/export {target}\r".encode())
        preview = receive(chat.fd, b"Pasting is disabled.")
        code, = re.findall(rb"Type ([0-9a-f]{8}) and press Enter", preview)
        require(b"private diff" in preview and b"folder1/rate.py" in preview and not target.exists(),
                "Missing fresh export approval")
        type_code(chat.child, chat.fd, code)
        chat.prompt(b"", None, "Exported private diff")
        check_package(target, root, preview, task_id, record)
        untouched()
        chat.prompt(f"/export {target}", None, "absent")
        late = root / "late"
        os.write(chat.fd, f"\x15/export {late}\r".encode())
        preview = receive(chat.fd, b"Pasting is disabled.")
        code, = re.findall(rb"Type ([0-9a-f]{8}) and press Enter", preview)
        (root / "other/rate.py").write_text("RATE = 48\n")
        type_code(chat.child, chat.fd, code)
        chat.prompt(b"", None, "A source changed")
        require(not late.exists(), "Stale input survived export approval")
        before = len(records(root))
        chat.prompt("Expect disk", None, "Use /base")
        require(len(records(root)) == before, "Started a model call after the source changed")
        (root / "other/rate.py").write_text(SOURCE)
        untouched()
        second_id, continued, same = task(chat, "Increase private rate", [5], "Rate increased privately.")
        require(continued["sandboxed"]["changed_files"] == 2 and continued["sandboxed"]["private_edits"] == 1
                and continued["sandboxed"]["prior"]["task"] == task_id
                and any("RATE + 3" in str(row) and "+RATE = 67" in str(row) for row in same),
                "A follow-up edit lost part of the cumulative diff")
        if guest:
            _, carried, _ = task(chat, "Test both carried changes", [5], "Current draft returned seventy.")
            require(carried["sandboxed"]["prior"]["task"] == second_id, "Lost the current draft pointer")
        chat.prompt("/review "+task_id, None, "+RATE = 60")
        chat.prompt("/review", None, "+RATE = 67")
        untouched()
        authorize(chat, "r")
        chat.prompt(f"/export {root / 'refused'}", None, "Choose Sandboxed")
        require(not (root / "refused").exists(), "Old grant reused for export")
        authorize(chat, "s")
        task(chat, "Expect disk", [0], "Disk data.")
        task(chat, "Seed sparse folder", [5], "Saved only in folder two.")
        task(chat, "Check sparse folder", [0], "Names preserved.")
        chat.prompt("/base", None, "Starting from disk")
        task(chat, "Expect disk", [0], "Disk data.")
        # Renewal with the same letter is still a new grant. Neither a
        # receipt nor a forgotten conversation can silently reattach a draft.
        for reset in ("renew", "forget"):
            task(chat, "Seed sparse folder", [5], "Saved only in folder two.")
            if reset == "renew":
                authorize(chat, "s")
            else:
                chat.prompt("/forget", None)
            task(chat, "Expect disk", [0], "Disk data.")
        task(chat, "Forbidden command", [2], "Host commands cannot run")
        task(chat, "Wrong guest program", [2, 5])
        task(chat, "/ask No guest on a question", [2])
        task(chat, "/ask Do not change", [2])
        (root / "project/alias.py").symlink_to("../other/rate.py")
        (root / "other/duplicate.py").write_text("FOO = 1")
        os.link(root / "other/duplicate.py", root / "project/hard.py")
        (root / "state/stored.py").write_text("PRIVATE = 1")
        for name in ["../other/.env", "../other/key.pem", "../project/alias.py", "../project/hard.py",
                     "../state/stored.py", "/dev/null"]:
            task(chat, "Reject file "+name, [2, 5])
        _, bad, _ = task(chat, "Late conflict", [2, 5])
        require(not bad["sandboxed"]["changed_files"] and not bad["sandboxed"]["private_edits"], "Partial batch")
        _, stale, _ = task(chat, "Stale span", [2, 5])
        require(stale["sandboxed"]["private_edits"] == 1, "Stale handle changed another generation")
        untouched()
        if guest:
            _, live, _ = task(chat, "Test both", [5], "Two private edits ready.")
            require(live["sandboxed"]["guest_attempts"] == 1 and live["sandboxed"]["private_edits"] == 1
                    and live["sandboxed"]["script_exits"] == [0] and live["guest_profile"] and live["runner"],
                    "Missing guest receipt")
            _, failed, _ = task(chat, "Test both script failure", [5], "Program exited with 7.")
            require(failed["sandboxed"]["script_exits"] == [7] and failed["sandboxed"]["private_edits"] == 0
                    and failed["usage"]["checks"] == 0 and failed["sandboxed"]["verified"] is False,
                    "Confused script, supervisor and contract outcomes")
            chat.prompt("/base", None, "Starting from disk")
            _, cart, _ = task(chat, "Test both JavaScript files", [5], "The edited cart total is 3100.")
            require(cart["sandboxed"]["script_exits"] == [0, 0] and cart["sandboxed"]["guest_attempts"] == 2
                    and cart["sandboxed"]["changed_files"] == 2 and cart["sandboxed"]["private_edits"] == 1
                    and cart["usage"]["checks"] == 0, "Unexpected JavaScript guest report")
            chat.prompt("/base", None, "Starting from disk")
        task(chat, "Refuse new content", [2, 5])
        require((root / "other/rate.py").read_text() == "RATE = 41\n", "Concurrent save lost")
        (root / "other/rate.py").write_text(SOURCE)
        authorize(chat, "f")
        task(chat, "Unknown command under full", [2])
        authorize(chat, "s")
        untouched()
    with terminal(binary, root, env, "--max-edits", "1") as chat:
        before = len(records(root))
        screen = chat.step(b"Limit edits\r", b"then Enter")
        require(b"Sandboxed" in screen and before == len(records(root)), "Old sandbox grant survived a restart")
        type_code(chat.child, chat.fd, b"s")
        chat.prompt(b"", None, "Private edit limit reached")
        task(chat, "Refuse revoked grant", [2, 5])
        untouched()
    with terminal(binary, root, env) as chat:
        authorize(chat, "s")
        missing, _, _ = task(chat, "Seed sparse folder", [5], "Saved only in folder two.")
        path = state / (missing + ".bolt")
        saved = root / "missing"
        path.rename(saved)
        try:
            before = len(records(root))
            chat.prompt("Expect disk", None, "Use /base")
            require(len(records(root)) == before, "Missing draft silently reopened the checkout")
        finally:
            saved.rename(path)
        chat.prompt(b"\x15/base\r", None, "Starting from disk")
        task(chat, "Expect disk", [0], "Disk data.")
        untouched()
    checker, = bindings
    return dict(status_by_exit=dict(results), synthetic_decisions=len(records(root)), guest=guest,
                checker=checker, tasks=len(tasks), guest_runs=guest_runs,
                export=dict(files=2, manifest=True, preview_seal=True, unchanged=True, stale_refused=True))


def sha(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def run(binary, guest, *, check=verify):
    identity = dict(binary=sha(binary), driver=sha(HERE))
    with tempfile.TemporaryDirectory(prefix="bolt-sandbox-", dir="/tmp") as folder:
        root = Path(folder)
        env = dict(PATH=os.defpath, HOME=str(root), BOLT_LOCAL_SECRET=secrets.token_hex(32),
                   LANG="C.UTF-8", TERM="xterm-256color")
        (root / "project/project").mkdir(parents=True)
        (root / "other").mkdir()
        (root / "third").mkdir()
        (root / "Cart Library").mkdir()
        (root / "Cart Library/fees.mjs").write_text(JS_SOURCE)
        (root / "project/cart.mjs").write_text(JS_ENTRY)
        (root / "third/more.py").write_text("OTHER = 1\n")
        (root / "project/total.py").write_text(ENTRY)
        (root / "project/project/total.py").write_text("VALUE = 3\n")
        (root / "other/rate.py").write_text(SOURCE)
        (root / "project/stop.ts").write_text('import {existsSync} from "node:fs"\n'
            'if (existsSync("../folder1/rate.py") || existsSync("total.py")) process.exit(8)\n'
            'const code: number = 7\nconsole.error("stopped", code)\nprocess.exit(code)\n')
        (root / "other/.env").write_text("TEST_ONLY\n")
        (root / "other/key.pem").write_text("TEST_ONLY\n")
        with subprocess.Popen([sys.executable, "-ISB", HERE, "--fixture", root / "model"],
                              cwd=root, stdout=subprocess.PIPE, env=env) as proc:
            try:
                require(select.select([proc.stdout], [], [], 5)[0] and
                        proc.stdout.readline().strip() == os.fsencode(root / "model/profile.json"),
                        "Synthetic peer did not start")
                result = check(binary, root, env, guest)
                require(identity == dict(binary=sha(binary), driver=sha(HERE)), "Capture inputs changed")
                return dict(schema="bolt.sandbox-check/1", host=platform.system(), machine=platform.machine(),
                            kernel=platform.release(), inference=False, **identity, **result)
            finally:
                proc.terminate()
                proc.wait(timeout=5)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--fixture"]:
        fixture(Path(sys.argv[2]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("binary", type=Path)
        parser.add_argument("--guest", action="store_true")
        args = parser.parse_args()
        if not sys.platform.startswith("linux"):
            parser.error("The synthetic local prefix peer requires Linux.")
        print(json.dumps(run(args.binary.resolve(strict=True), args.guest), indent=2, sort_keys=True))
