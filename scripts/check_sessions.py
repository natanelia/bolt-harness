#!/usr/bin/env python3
"""Check the historical sessions page offline with actual NymCode journals and generated projects."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile


ACTIONS = (b'{"op":"inspect","path":"entry.py"}\n'
           b'{"op":"finish","answer":"fixture_answer","refs":["s1"]}\n')
STAMP = 1_800_000_000_000_000_000


def require(ok, message):
    if not ok:
        raise ValueError(message)


def inventory(root):
    def capture(path):
        stat = path.lstat()
        body = os.readlink(path) if path.is_symlink() else path.read_bytes() if path.is_file() else None
        return (stat.st_mode, stat.st_mtime_ns, body)
    return {p.relative_to(root): capture(p) for p in root.rglob("*")}


def without_final_record(body):
    # Preserve an intact prefix. A final delivery missing in its entirety is
    # different from a last frame that has lost just one byte.
    pos = 0
    while pos < len(body):
        require(body[pos:pos + 4] == b"BH3\0", "Unexpected journal format")
        end = pos + 48 + int.from_bytes(body[pos + 8:pos + 12], "little")
        if end == len(body) and pos:
            return body[:pos]
        pos = end
    raise ValueError("Incomplete baseline journal")


def exercise(nymcode, root):
    state, left, right = root / "private", root / "left", root / "right"
    for base in (left, right):
        base.mkdir()
        (base / "entry.py").write_bytes(b"fixture_source = 1\n")
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "NYMCODE_MANAGED_POLICY") if k in os.environ}
    env.update(HOME=str(root), USERPROFILE=str(root), PATH="", LANG="C.UTF-8", TERM="dumb",
               TMPDIR=str(root), TEMP=str(root), TMP=str(root))
    issued = set()
    pages = 0

    def invoke(*args, data=b"", code=0, excluded=(), invalid=False):
        proc = subprocess.run([nymcode, "--state", state, "--bare", "--json", *args],
                              input=data, env=env, cwd=root, capture_output=True, timeout=10)
        require(proc.returncode == code, f"{args[0]} exited {proc.returncode}, expected {code}")
        require(all(value.encode() not in proc.stdout + proc.stderr for value in excluded),
                "Leaked an unselected identifier or content")
        if invalid:  # clap can reject a bad limit before the JSON event stream starts.
            require(b'"sessions":' not in proc.stdout, "Invalid limit returned a page")
            return
        events = [json.loads(line) for line in proc.stdout.splitlines()]
        require(not proc.stderr and events and all(e["schema"] == "bolt.event/1" and e["seq"] == n
                and (e["event"] == "terminal") == (n == len(events)) for n, e in enumerate(events, 1))
                and events[-1]["exit"] == code and events[-1]["status"] ==
                {0: "answered", 2: "blocked", 5: "stale"}[code], "Inconsistent CLI result")
        return events[-1]

    def create(base, turns):
        sid = invoke("session", "new", "--base", base)["result"]["session"]
        tasks = []
        for turn in range(1, turns + 1):
            receipt = invoke("ask", "Find fixture_question", "--provider", "session", "--session", sid,
                             "--base", base, "--read", "entry.py", data=ACTIONS)["receipt"]
            require(receipt["session"] == dict(id=sid, turn=turn) and receipt["provider"] == "session"
                    and not receipt["host_changes"] and not receipt["unresolved_effects"], "Wrong receipt")
            tasks.append(receipt["task"])
        for key in [sid, *tasks]:
            require(re.fullmatch("[0-9a-f]{32}", key) and key not in issued, "Invalid session or task ID")
            issued.add(key)
        return sid, tasks

    def checkpoint(sid):
        return state / f"session-{sid}.bin"

    def stamp(sid, order):
        tick = STAMP + order * 2_000_000_000
        os.utime(checkpoint(sid), ns=(tick, tick), follow_symlinks=False)

    def page(expected=(), *, base=left, limit=10, incomplete=False):
        nonlocal pages
        before = inventory(root)
        visible = {key for sid, tasks in expected for key in [sid, *tasks[-1:]]}
        hidden = (issued - visible) | {"fixture_answer", "fixture_question", "fixture_source"}
        result = invoke("sessions", "--base", base, "--limit", str(limit), excluded=hidden)["result"]
        require(inventory(root) == before, "Listing changed private state or project")
        require(result["schema"] == "bolt.sessions/1" and result["freshness"] == "historical"
                and result["incomplete"] is incomplete and result["current"] is False
                and result.get("context_restored", False) is False
                and result["grants_restored"] == result["effects_replayed"] == 0, "Wrong history guarantees")
        rows = [dict(session=sid, turns=len(tasks), latest=tasks[-1] if tasks else None,
                     recorded="answered" if tasks else None) for sid, tasks in expected]
        require([{key: row[key] for key in ("session", "turns", "latest", "recorded")}
                 for row in result["sessions"]] == rows, f"Wrong session page {pages + 1}")
        pages += 1

    page()  # No state directory, and none created by listing.
    state.mkdir(mode=0o700)
    page(limit=50)
    empty = create(left, 0)
    page([empty])
    a, b = create(left, 2), create(left, 1)
    for row in (a, b, empty):
        stamp(row[0], 1)
    tied = sorted([a, b, empty], reverse=True)
    page(tied)
    page(tied[:1], limit=1)
    stamp(a[0], 3)
    stamp(b[0], 2)
    local = [a, b, empty]
    page(local, limit=3)
    before = inventory(root)
    for bad in ("0", "51"):
        invoke("sessions", "--base", left, "--limit", bad, code=2, invalid=True, excluded=issued)
    invoke("sessions", "--base", left, "--no-history", code=2, excluded=issued)
    require(inventory(root) == before, "Rejected listing changed state")

    (left / "entry.py").rename(left / "moved.py")
    invoke("review", a[1][-1], code=5)
    page(local)
    first, last = (state / f"{key}.nymcode" for key in a[1])
    for path in (first, last, checkpoint(a[0])):
        data, old = path.read_bytes(), path.stat().st_mtime_ns
        path.write_bytes(data[:-1])
        if path == first:
            page(local)  # Historical navigation verifies the latest task only.
        else:
            page([b, empty], incomplete=True)
        path.write_bytes(data)
        os.utime(path, ns=(old, old))
        page(local)
    latest = last.read_bytes()
    last.write_bytes(without_final_record(latest))
    page([b, empty], incomplete=True)
    last.write_bytes(latest)
    saved = root / "last"
    last.rename(saved)
    page([b, empty], incomplete=True)
    saved.rename(last)
    # A malformed filename never consumes a window slot. A valid-looking
    # checkpoint that actually belongs to a different ID must be rejected.
    for name in ("session-bad.bin", "session-" + "A" * 32 + ".bin", f"session-{a[0]}.bin.old"):
        (state / name).write_bytes(b"invalid")
        os.utime(state / name, ns=(STAMP + 10_000_000_000,) * 2)
    page(local, limit=3)
    bogus = "0" * 32
    require(bogus not in issued, "Test ID collision")
    issued.add(bogus)
    checkpoint(bogus).write_bytes(checkpoint(a[0]).read_bytes())
    stamp(bogus, 4)
    page(local, incomplete=True)
    checkpoint(bogus).unlink()
    if os.name == "posix":
        original = checkpoint(a[0])
        elsewhere = root / "valid.bin"
        original.rename(elsewhere)
        original.symlink_to(elsewhere)
        page([b, empty])  # A symlink is outside the set of regular records.
        original.unlink()
        elsewhere.rename(original)
    foreign = create(right, 1)
    stamp(foreign[0], 5)
    page(local, incomplete=True)
    page([foreign], base=right, incomplete=True)
    page([a], limit=1, incomplete=True)  # A newer foreign entry does not hide this match.
    page([foreign], base=right, limit=1)
    left.rename(root / "retired")
    left.mkdir()
    page(incomplete=True)  # Replacing a directory at the same path changes its identity.
    print(f"{pages} historical page checks passed. Invalid limits and --no-history denied.")
    if os.name != "posix":
        print("Skipped POSIX checkpoint symlink fixture.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("nymcode", type=Path, help="Trusted executable with the sessions command")
    binary = parser.parse_args().nymcode.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="nymcode session check ") as tmp:
        exercise(binary, Path(tmp).resolve())
