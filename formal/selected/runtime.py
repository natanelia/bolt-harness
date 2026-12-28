#!/usr/bin/env python3
"""Test the frozen alpha.11 controller in a Linux PTY with a synthetic local peer."""
import argparse
import json
import os
from pathlib import Path
import select
import sys
import time

HERE = Path(__file__).resolve()
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "integrations/local")]
import check_sandbox as case
from check_sandbox import require

BINARY = "d144fa43158cc59c3a1118e4da124da20fbb8dfb75962005a26f8ef369493da9"
A, B, C = "@../other/rate.py:1", "@./total.py:1", "@../third/more.py:1"
SEED = f"Private marker draft {A} {C}"
PAIR = f"Private marker pair {A} {B}"
LATE = f"Private marker late {A} {B}"
DISK = f"Fresh {A}"
PROBE = "Probe permission"
STALE = "Do not show this stale reply."
SOURCE = "RATE = 40".ljust(6143) + "\n"
PRIVATE = SOURCE.replace("40", "73")
FIRST = "TOTAL = 42".ljust(6143) + "\n"
PROJECT = FIRST + "SECOND = 8".ljust(7167) + "\n"
THIRD = "OTHER = 1\n"
SITES = {"editA": ("other/rate.py", SOURCE, "40", "41"),
         "editB": ("project/total.py", PROJECT, "42", "44"),
         "editC": ("third/more.py", THIRD, "1", "2")}
DECIDE = case.decide
TURN = "context authorize local"
READ = "inspect inspect"
BOTH = READ + " " + TURN


def edit(root, event, undo=False):
    name, before, old, new = SITES[event]
    item, after = root / name, before.replace(old, new)
    stat = item.stat()
    require(item.read_text() == (after if undo else before), "Concurrent save was overwritten")
    item.write_text(before if undo else after)
    os.utime(item, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    now = item.stat()
    require((stat.st_ino, stat.st_size, stat.st_mtime_ns) == (now.st_ino, now.st_size, now.st_mtime_ns),
            "Expected a same-inode, equal-size, preserved-mtime change")


def decide(ctx, root):
    goal, rows = ctx["goal"], ctx["recent"]
    if goal in {PROBE, DISK}:
        require(all(marker not in json.dumps(ctx) for marker in
                    ("Private marker", "RATE = 73", "OTHER = 33", "third/more.py", "folder2/")),
                "A private turn survived the grant boundary")
    if goal == PROBE:
        require(not ctx["permissions"]["live"] and
                all(word not in json.dumps(ctx) for word in ("other/rate.py", "folder1/")),
                "Read only exposed a sibling")
        return DECIDE(ctx, root)
    rights = ctx["permissions"]
    write = ctx["mode"] == "chat"
    require(rights == dict(live=True, project_edits=False, host_commands=False, sandboxed=True,
                           private_edits=write), "Invalid authority")
    if goal == SEED and len(rows) > 1:
        require(len(rows) == 2 and rows[-1]["op"] == "change" and ctx["base"] == "r1",
                "Unexpected draft revision")
        return case.reply("Private edits only.")
    require(ctx["base"] == "r0" and len(rows) == 1 and rows[0]["op"] == "inspect",
            "Expected one current inspection group")
    head = rows[0]["result"]
    views = head.get("ranges", [head])
    data = [(view["path"], view["text"]) for view in views]
    require(all(view["base"] == "r0" and view["start"] == view["end"] == 1
                and view["editable"] == write for view in views)
            and len({view["span"] for view in views}) == len(views), "Stale, repeated or overbroad span")
    path = str(root / "other/rate.py")
    if goal == SEED:
        require(data == [(path, SOURCE), (str(root / "third/more.py"), THIRD)], "Wrong draft inputs")
        a, c = views
        return dict(op="change", base="r0", edits=[
            dict(span=a["span"], old="40", new="73"), dict(span=c["span"], old="1", new="33")])
    if goal == DISK:
        require(data == [(path, SOURCE)] and not any(f["private"] for f in ctx["files"]),
                "Previous private bytes or mapping survived a reset")
    else:
        require("OTHER = 33" not in json.dumps(ctx), "Unselected draft content was projected")
        hidden, = (f for f in ctx["files"] if f["path"] == str(root / "third/more.py"))
        require(hidden["private"] and not hidden["opened"], "Restoring a draft opened an unselected file")
        if goal.startswith("Duplicate "):
            require(data == [(path, PRIVATE)] and "ranges" not in head, "Alias was sent twice")
        else:
            require(goal in {PAIR, LATE} and data == [(path, PRIVATE), (str(root/"project/total.py"), FIRST)],
                    "Partial, reordered or stale selection")
            if goal == LATE:
                edit(root, "editC")  # after receipt of the authenticated frame
                return case.reply(STALE, *(v["span"] for v in views))
    return case.reply("Selected lines.", *(v["span"] for v in views))


def fixture(model):
    """Count bytes at the scripted peer without storing frames or altering authentication."""
    import peer
    exchange = peer.exchange

    class Watch:
        def __init__(self, conn):
            self.conn, self.size = conn, 0

        def __getattr__(self, key):
            return getattr(self.conn, key)

        def recv(self, amount):
            data = self.conn.recv(amount)
            self.size += len(data)
            # The controller is waiting for the peer's nonce and proof.
            if self.size == 32 and data and (model/"hold").exists():
                (model/"waiting").touch()
                deadline = time.monotonic() + 3
                while (model/"hold").exists() and not select.select([self.conn], [], [], .003)[0]:
                    require(time.monotonic() < deadline, "Handshake not released")
            return data

    def measured(conn, *args):
        wrapped = Watch(conn)
        try:
            return exchange(wrapped, *args)
        finally:
            with (model/"traffic").open("a") as log:
                print(wrapped.size, file=log)

    peer.exchange = measured
    case.decide = decide
    case.fixture(model)


def traffic(root):
    path = root / "model/traffic"
    return [int(n) for n in path.read_text().splitlines()] if path.exists() else []


def interrupt(chat, other, root, event):
    model = root / "model"
    deadline = time.monotonic() + 4
    while not (model/"waiting").exists():
        require(time.monotonic() < deadline, "Expected nonce")
        time.sleep(.003)
    (model/"waiting").unlink()
    if event == "stop":
        require(os.write(chat.fd, b"/stop\r") == 6, "Short stop command")
        return  # keep the peer paused until the controller closes the socket
    if event in SITES:
        edit(root, event)
    elif event in ("shrink", "renew"):
        case.authorize(other, "r" if event == "shrink" else "s")
    elif event == "revoke":
        grant, = (root/"state").glob("trust-*")
        grant.unlink()
    else:
        raise AssertionError(event)
    (model/"hold").unlink()


def verify(binary, root, env, _guest):
    state, model = root / "state", root / "model"
    sources = [root/name for name, *_ in SITES.values()]
    sources[0].write_text(SOURCE)
    sources[1].write_text(PROJECT)

    def images():
        return [(p.stat().st_ino, p.stat().st_mtime_ns, p.stat().st_mode, p.read_bytes()) for p in sources]

    original = images()
    traces, scopes, draft = {}, [], None

    def choose(right, external=False):
        nonlocal draft
        calls = traffic(root)
        case.authorize(chat, right)
        require(traffic(root) == calls, "Permission change opened a connection")
        draft = None
        if external:
            scopes.append(None)

    def send(label, goal, code, expected, actions=(), pause=None, failure=None):
        nonlocal draft
        known = set(state.glob("*.bolt"))
        calls, decisions = len(traffic(root)), len(case.records(root))
        if pause:
            (model/"hold").touch()
        keys = b"\x15" + goal.encode() + b"\r"
        require(os.write(chat.fd, keys) == len(keys), "Short PTY write")
        try:
            if pause:
                interrupt(chat, other, root, pause)
            out = " ".join(case.lines(chat.step(b"", case.START)))
        finally:
            (model/"hold").unlink(missing_ok=True)
        tasks = set(state.glob("*.bolt")) - known
        require(len(tasks) == 1, f"Expected one receipt for {label}")
        rc, record, events = case.receipt(binary, root, tasks.pop().stem)
        require(rc == record["exit"] == code and not record["host_changes"] and not record["unresolved_effects"]
                and STALE not in out and STALE not in json.dumps(record), f"{label} exit {rc}")
        require(record["usage"]["decisions"] == record["usage"].get("local_requests", 0) == len(actions)
                and not record["usage"]["guest_attempts"], f"{label} usage")
        sandbox = record.get("sandboxed")
        if goal != PROBE:
            require(sandbox and sandbox.get("prior") == draft and not sandbox["verified"],
                    f"{label} prior draft or verdict")
        spans = [e["data"] for e in events if e.get("operation") == "timing"]
        operations = [s["operation"] for s in spans]
        base = ["snapshot", "review_request"] + (["sandbox_restore"] if draft else []) + ["plan", "journal_open"]
        outcomes = [s["outcome"] for s in spans]
        require(operations == base + expected.split() and
                outcomes == ["complete"] * (len(spans) - 1) + [failure or "complete"],
                f"{label} order {list(zip(operations, outcomes))}")
        observed = case.records(root)[decisions:]
        require([row["operation"] for row in observed] == list(actions), f"{label} operations")
        for row in observed:
            if not scopes:
                scopes.append(None)
            if scopes[-1] is None:
                require(row["key"] not in scopes, "Reused a lost grant's cache scope")
                scopes[-1] = row["key"]
            require(row["key"] == scopes[-1], "A local choice discarded the compatible cache identity")
        expected_connections = len(observed) + int(bool(pause))
        deadline = time.monotonic() + 1
        sizes = traffic(root)[calls:]
        while len(sizes) < expected_connections and time.monotonic() < deadline:
            time.sleep(.002)
            sizes = traffic(root)[calls:]
        require((sizes == [32] if pause else len(sizes) == len(actions) and all(n > 68 for n in sizes)),
                f"{label} unexpected inbound traffic")
        traces[label] = dict(exit=rc, restored=bool(draft), stages=operations[len(base):],
                             last=outcomes[-1], decisions=record["usage"]["decisions"],
                             nonce_only=sizes == [32], scope=len(scopes))
        if goal == SEED:
            require(sandbox["private_edits"] == 1 and sandbox["changed_files"] == 2, "Incomplete draft")
            draft = dict(task=record["task"], digest=sandbox["digest"])
        if pause in SITES or goal == LATE:
            edit(root, pause or "editC", undo=True)
        require(images() == original, "Host files changed")

    def seed(name):
        send(name, SEED, 5, BOTH + " sandbox_edit " + TURN, ("change", "finish"))

    with case.terminal(binary, root, env) as chat, case.terminal(binary, root, env) as other:
        choose("s")
        seed("draft")
        edit(root, "editC")
        before = set(state.glob("*.bolt")), traffic(root)
        chat.prompt(PAIR, None, "Use /base")
        require(before == (set(state.glob("*.bolt")), traffic(root)), "Stale draft reached the provider")
        edit(root, "editC", undo=True)
        send("missing", f"Compare {A} @../third/missing.py", 2, READ, failure="Blocked")
        send("range", f"Compare {A} @./total.py:1-3", 2, READ)
        send("invalid", f"Compare {A} @./total.py:3-1", 2, "")
        send("ask", "/ask " + PAIR, 0, BOTH, ("finish",))
        send("alias", f"Duplicate {A} {A} @{sources[0]}:1", 0, BOTH, ("finish",))
        send("wide", f"Wide {A} @./total.py:2", 2, READ)
        send("aliasWide", f"Wide @./total.py:2 @{sources[1]}:2", 2, READ)
        for event in SITES:
            send(event, PAIR, 5, READ + " context authorize", pause=event)
        send("stop", PAIR, 130, READ + " context authorize", pause="stop", failure="Cancelled")
        send("late", LATE, 5, BOTH, ("finish",))
        send("pair", PAIR, 0, BOTH, ("finish",))
        choose("r")
        send("narrowed", PROBE, 0, TURN + " inspect " + TURN, ("inspect", "finish"))
        choose("s")
        seed("privateAgain")
        choose("s")
        send("sameLetter", DISK, 0, "inspect " + TURN, ("finish",))
        for event in ("shrink", "renew", "revoke"):
            seed("before" + event.title())
            send(event, PAIR, 2, READ + " context authorize", pause=event)
            choose("s", external=True)
            send("after" + event.title(), DISK, 0, "inspect " + TURN, ("finish",))
    rows = case.records(root)
    require(len(scopes) == 4 and len({r["prefix"] for r in rows}) == 1, "Changed static policy or tools")
    return dict(traces=traces, decisions=len(rows), cache_scopes=len(scopes), static_prefixes=1,
                stale_before_task=True, host_changes=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--record", type=Path)
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    require(case.sha(binary) == BINARY, "Expected the frozen Linux x86-64 alpha.11 candidate")
    case.HERE = HERE
    result = case.run(binary, False, check=verify)
    require(result["binary"] == BINARY, "Changed capture binary")
    result["inputs"] = {path: case.sha(ROOT / path) for path in (
        "scripts/check_sandbox.py", "scripts/check_conversation.py", "scripts/check_statusline.py",
        "integrations/local/peer.py",
    )}
    text = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.record:
        with args.record.open("x") as stream:
            stream.write(text)
    else:
        recorded = json.loads((HERE.parent/"runtime.report.json").read_text())
        # The tested Linux kernel is environmental provenance. Compare all observations.
        require({**recorded, "kernel": result["kernel"]} == result, "Changed capture")
    print(len(result["traces"]), "receipts,", result["decisions"], "decisions,",
          result["cache_scopes"], "cache scopes, one static prefix")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--fixture"]:
        fixture(Path(sys.argv[2]))
    else:
        main()
