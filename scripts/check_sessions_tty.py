#!/usr/bin/env python3
"""Follow the sessions page through NymCode's Unix terminal, offline with synthetic history."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import select
import subprocess
import tempfile
import termios
import time

from check_chat import PLAIN, PROMPT, receive, terminal


ACTIONS = (b'{"op":"inspect","path":"entry.py"}\n'
           b'{"op":"finish","answer":"private_answer","refs":["s1"]}\n')
ID = rb"[0-9a-f]{32}"
PRIVATE = (b"private_prompt", b"private_answer", b"private_source", b"private_change")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def inventory(root, policy):
    def entry(path):
        st = path.lstat()
        return (st.st_mode, st.st_ino, st.st_mtime_ns, path.read_bytes() if path.is_file() else None)
    return {p.relative_to(root): entry(p) for p in root.rglob("*") if p != policy}


def exercise(nymcode, root):
    # check_chat.terminal enters "project". Keep the selected base elsewhere.
    other, base, state = root / "project", root / "selected project", root / "my state"
    for directory in (other, base):
        directory.mkdir()
        (directory / "entry.py").write_bytes(b"private_source = 1\n")
    policy = root / "policy.json"
    rules = dict(schema="bolt.policy/1", version=1, expires_ms=int(time.time() * 1000) + 300000,
                 projects=[str(other), str(base)], allow=["read", "session", "retain"],
                 seconds=30, memory_mib=256, max_edits=0, max_decisions=2, require_contract=True)
    policy.write_text(json.dumps(rules))
    managed = dict(NYMCODE_MANAGED_POLICY=str(policy))
    env = dict(HOME=str(root), PATH="", LANG="C.UTF-8", TERM="dumb", **managed)

    def setup(project, *args, actions=b""):
        proc = subprocess.run([nymcode, *args, "--base", project, "--state", state, "--json"],
                              input=actions, env=env, cwd=other, capture_output=True, timeout=10)
        require(proc.returncode == 0 and not proc.stderr, "Cannot prepare offline checkpoint")
        event = json.loads(proc.stdout.splitlines()[-1])
        require(event["event"] == "terminal" and event["status"] == "answered", "Bad setup event")
        return event

    def seed(project, order, empty=False):
        sid = setup(project, "session", "new")["result"]["session"]
        task = None
        if not empty:
            task = setup(project, "ask", "Find private_prompt", "--read", "entry.py", "--provider",
                         "session", "--session", sid, actions=ACTIONS)["task"].encode()
        tick = 1_800_000_000 + 2 * order
        os.utime(state / f"session-{sid}.bin", (tick, tick))
        return sid.encode(), task

    selected, task = seed(base, 1)
    newer, _ = seed(base, 2, empty=True)
    foreign, hidden = seed(other, 3)
    require(len({selected, newer, foreign, task, hidden}) == 5, "Duplicate ID in setup")
    (base / "entry.py").write_bytes(b"private_change = 2\n")
    before = inventory(root, policy)
    common = ["--base", base, "--state", state]

    def clean(output, plain):
        require(not any(marker in output for marker in PRIVATE), "Private content in history UI")
        require(b"\\u{1b}" not in output, "Literal ANSI escape leaked into text")
        require(b"\x1b[?1049h" not in output, "Unexpected switch away from native scrollback")
        require(not plain or b"\x1b" not in output, "Unexpected terminal control in plain mode")
        return output

    def listing(output, with_selected=True, *, in_chat=True):
        require(b"historical" in output and b"50" in output and b"unavailable" in output,
                "Missing history boundary or unavailable-row notice")
        expected = [(newer, b"0", b"Empty")]
        if with_selected:
            expected.append((selected, b"1", b"Answered"))
        pattern = rb"(?m)^ +(" + ID + rb") +(\d+) +(\w+)\r?$"
        if in_chat:
            rows = re.findall(rb"(?m)^ +(\d+) +(" + ID + rb") +(\d+) +(\w+)\r?$", output)
            expect = [(str(n).encode(), *row) for n, row in enumerate(expected, 1)]
            require(rows == expect, "Unexpected session number, order, turns or result")
            require(b"/session open 1" in output and b"/session new" in output
                    and b"nymcode chat" not in output, "Expected TUI navigation in chat")
        else:
            require(re.findall(pattern, output) == expected, "Unexpected order, turn count or recorded result")
            require(all(s in output for s in (b"nymcode session ID", b"nymcode chat --session ID", b"--base", b"--state")),
                    "Navigation should explain how to preserve project and state scope")
        require(re.findall(ID, output) == [row[0] for row in expected], "Unselected ID in session list")
        require(b"entry.py" not in output, "A session listing included a file name")

    def details(output):
        require(set(re.findall(ID, output)) == {selected, task}
                and b"1 turn" in output and b"historical" in output and b"recorded Answered" in output
                and b"No permissions, prompts or actions restored" in output,
                "Opening the selected session returned the wrong historical scope")

    def withheld(output):
        require(b"No sessions to show in this window" in output and b"unavailable" in output
                and not re.search(ID, output), "Old sessions disclosed under a changed scope")

    for plain in (False, True):
        flags = ["--print"] if plain else []
        marker = PLAIN if plain else PROMPT

        def command(*args):
            # All three one-shot responses fit easily in a PTY buffer.
            with terminal(nymcode, root, [*args, *common, *flags], **managed) as (child, fd, _):
                require(child.wait(timeout=5) == 0, "Terminal command failed")
                output = bytearray()
                while select.select([fd], [], [], 0)[0]:
                    chunk = os.read(fd, 4096)
                    require(chunk and len(output) < 8192, "Unexpected terminal output")
                    output.extend(chunk)
                return clean(bytes(output), plain)

        listing(command("sessions"), in_chat=False)
        listing(command("sessions", "--limit", "1"), with_selected=False, in_chat=False)
        details(command("session", selected.decode()))

        def submit(line):
            os.write(fd, line + b"\r")
            return clean(receive(fd, marker), plain)

        with terminal(nymcode, root, ["chat", *common, *flags], **managed) as (_, fd, _):
            greeting = clean(receive(fd, marker), plain)
            guide = submit(b"/help")
            if not plain:
                require(b"/help all" in guide and b"/permissions" in guide and b"/review" in guide,
                        "Quick help must show how to reach the reference and project choices")
            help_text = guide if plain else submit(b"/help all")
            require(b"/find-all" in help_text and b"/sessions" in help_text,
                    "Missing grouped search or session navigation in the full reference")
            require((b"Ctrl+J" in help_text) == (not plain)
                    and (not plain or b"Ctrl+J" not in greeting + guide),
                    "Multiline shortcuts belong only in the editor reference")
            listing(submit(b"/sessions"))
            for width in (74, 40):
                termios.tcsetwinsize(fd, (24, width))
                small = submit(b"/sessions")
                require(b"Project sessions" in small and b"historical" in small
                        and b"unavailable" in small and b"/session open 1" in small
                        and b"/session new" in small and not re.search(ID, small),
                        "Compact sessions must keep navigation without clipping IDs")
                require(re.findall(rb"(?m)^ +(\d+) +(\d+) +(\w+)\r?$", small)
                        == [(b"1", b"0", b"Empty"), (b"2", b"1", b"Answered")],
                        "A narrow row lost its number, count or recorded result")
                card = small[small.index(b"Project sessions"):small.index(b"scope.") + 6]
                require(all(len(line) < width for line in card.decode().splitlines()),
                        "Session card wrapped")
                details(submit(b"/session 2"))
            termios.tcsetwinsize(fd, (24, 90))
            listing(submit(b"/sessions"))
            details(submit(b"/session 2"))
            details(submit(b"/session " + selected + b" after 0"))
            require(b"No session open" in submit(b"/session"), "Silent session attach")
            listing(submit(b"/sessions 1"), with_selected=False)
            require(b"Use a row" in submit(b"/session open 2"), "A row from an older page survived")
            listing(submit(b"/sessions"))
            # Simulate another writer moving the earlier session to the top.
            # Row 2 must bind to what was shown, not the newest ordering.
            record = state / f"session-{selected.decode()}.bin"
            original = record.stat()
            try:
                os.utime(record, (1_800_000_099, 1_800_000_099))
                opened = submit(b"/session open 2")
            finally:
                os.utime(record, ns=(original.st_atime_ns, original.st_mtime_ns))
            require(b"Opened session " + selected in opened and task in opened and newer not in opened
                    and b"No prompts or permissions restored" in opened, "Displayed row silently changed")
            details(submit(b"/session"))
            require(b"Use a row" in submit(b"/session 1"), "Switch retained a stale row")
            require(b"No source files selected. Use /permissions" in submit(b"/view entry.py"),
                    "Opening a session granted source access")
            require(b"Session closed." in submit(b"/session close"), "Unable to close the checkpoint")
            require(b"No session open" in submit(b"/session"), "Close retained a session")
            listing(submit(b"/sessions"))
            # A project replacement under the same absolute path invalidates
            # the old page immediately. Restore the synthetic fixture.
            archived = base.rename(root / "archived")
            base.mkdir()
            withheld(submit(b"/sessions"))
            require(b"Use a row" in submit(b"/session open 2"), "Listing left a stale handle")
            base.rmdir()
            archived.rename(base)
            listing(submit(b"/sessions"))
            os.write(fd, b"/exit\r")

        # This policy denies the default provider before starting a task. The
        # Both editors keep the unsent request available on /edit.
        with terminal(nymcode, root, ["chat", "--read", "entry.py", *common, *flags], **managed) as (_, fd, _):
            clean(receive(fd, marker), plain)
            require(b"Clear file and check selections" in submit(b"/session open " + selected),
                    "Changing sessions silently widened an explicit file selection")
            goal = b"Explain the entry"
            denied = submit(goal)
            require(b"Managed policy denied" in denied, "Expected an offline provider denial")
            require(b"/edit  recall this request" in denied, "Missing pre-dispatch recovery hint")
            os.write(fd, b"/edit\r")
            restored = clean(receive(fd, marker + goal if plain else goal), plain)
            require(goal in restored and b"Managed policy denied" not in restored,
                    "Restoring a denied request must only populate the editor")
            require(b"Managed policy denied" in submit(b" in one sentence"),
                    "Restored goal did not stay under the same policy")
            os.write(fd, b"/exit\r" if plain else b"\x15/exit\r")

        # Select the older checkpoint. Browsing a newer one never switches
        # the chat implicitly or grants access to the previous source file.
        with terminal(nymcode, root, ["chat", "--session", selected.decode(), *common, *flags],
                      **managed) as (_, fd, _):
            welcome = clean(receive(fd, marker), plain)
            require(task in welcome and b"No grants or conversation restored" in welcome
                    and b"No files selected" in welcome, "Unexpected startup authority")
            listing(submit(b"/sessions"))
            # Either a writer on the checkpoint or a busy latest journal
            # suppresses that row. Browsing again rechecks both.
            for name in (f"session-{selected.decode()}.bin", f"{task.decode()}.nymcode"):
                with (state / name).open("r+b") as locked:
                    fcntl.flock(locked, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    listing(submit(b"/sessions"), with_selected=False)
                listing(submit(b"/sessions"))
            require(b"Use /sessions" in submit(b"/sessions ID"), "Unexpected direct selection")
            invalid = submit(b"/session open " + foreign)
            require(b"Opened session" not in invalid and hidden not in invalid, "Foreign session attached")
            require(b"Recent tasks" in submit(b"/tasks"), "Task list unavailable")
            details(submit(b"/session"))
            show = submit(b"/show")
            require(selected in show and newer not in show and b"No files selected" in show,
                    "Listing changed session or restored source access")
            require(b"No source files selected" in submit(b"/view entry.py"), "File access restored")
            listing(submit(b"/sessions"))
            policy.write_text(json.dumps(dict(rules, version=2, allow=[])))
            failed = submit(b"/session open 1")
            require(b"Managed policy denied" in failed and newer not in failed,
                    "Row number reused outdated authority")
            denied = submit(b"/sessions")
            require(b"Managed policy denied" in denied and not re.search(ID, denied),
                    "A stale history page survived policy revocation")
            os.write(fd, b"/exit\r")
        # A fresh launcher with the same rights under a different policy
        # version may open the store, but cannot disclose the old IDs.
        policy.write_text(json.dumps(dict(rules, version=3)))
        withheld(command("sessions"))
        policy.write_text(json.dumps(rules))
        require(inventory(root, policy) == before, "Browsing changed history or project files")
    print("Session navigation passed in color and plain terminals, including policy revocation.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help="Trusted native NymCode binary")
    if not __debug__:
        parser.error("Enable assertions for terminal cleanup checks")
    binary = parser.parse_args().binary.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="nymcode sessions tty ") as tmp:
        exercise(binary, Path(tmp).resolve())
