#!/usr/bin/env python3
"""Follow the sessions page through Bolt's Unix terminal, offline with synthetic history."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import select
import subprocess
import tempfile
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


def exercise(bh, root):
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
    managed = dict(BOLT_MANAGED_POLICY=str(policy))
    env = dict(HOME=str(root), PATH="", LANG="C.UTF-8", TERM="dumb", **managed)

    def setup(project, *args, actions=b""):
        proc = subprocess.run([bh, *args, "--base", project, "--state", state, "--json"],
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

    def listing(output, with_selected=True):
        require(b"historical" in output and b"50" in output and b"unavailable" in output,
                "Missing history boundary or unavailable-row notice")
        expected = [(newer, b"0", b"Empty")]
        if with_selected:
            expected.append((selected, b"1", b"Answered"))
        rows = re.findall(rb"(?m)^ +(" + ID + rb") +(\d+) +(\w+)\r?$", output)
        require(rows == expected, "Unexpected order, turn count or recorded result")
        require(re.findall(ID, output) == [row[0] for row in expected], "Unselected ID in session list")
        require(b"entry.py" not in output, "A session listing included a file name")
        require(all(s in output for s in (b"bh session ID", b"bh chat --session ID", b"--base", b"--state")),
                "Navigation should explain how to preserve project and state scope")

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
            with terminal(bh, root, [*args, *common, *flags], **managed) as (child, fd, _):
                require(child.wait(timeout=5) == 0, "Terminal command failed")
                output = bytearray()
                while select.select([fd], [], [], 0)[0]:
                    chunk = os.read(fd, 4096)
                    require(chunk and len(output) < 8192, "Unexpected terminal output")
                    output.extend(chunk)
                return clean(bytes(output), plain)

        listing(command("sessions"))
        listing(command("sessions", "--limit", "1"), with_selected=False)
        details(command("session", selected.decode()))

        def submit(line):
            os.write(fd, line + b"\r")
            return clean(receive(fd, marker), plain)

        with terminal(bh, root, ["chat", *common, *flags], **managed) as (_, fd, _):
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
            require(b"Start with bh chat --session" in submit(b"/session"), "Silent session attach")
            # A project replacement under the same absolute path invalidates
            # the old page immediately. Restore the synthetic fixture.
            archived = base.rename(root / "archived")
            base.mkdir()
            withheld(submit(b"/sessions"))
            base.rmdir()
            archived.rename(base)
            listing(submit(b"/sessions"))
            os.write(fd, b"/exit\r")

        # This policy denies the default provider before starting a task. The
        # Both editors keep the unsent request available on /edit.
        with terminal(bh, root, ["chat", "--read", "entry.py", *common, *flags], **managed) as (_, fd, _):
            clean(receive(fd, marker), plain)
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
        with terminal(bh, root, ["chat", "--session", selected.decode(), *common, *flags],
                      **managed) as (_, fd, _):
            welcome = clean(receive(fd, marker), plain)
            require(task in welcome and b"No grants or conversation restored" in welcome
                    and b"No files selected" in welcome, "Unexpected startup authority")
            listing(submit(b"/sessions"))
            # Either a writer on the checkpoint or a busy latest journal
            # suppresses that row. Browsing again rechecks both.
            for name in (f"session-{selected.decode()}.bin", f"{task.decode()}.bolt"):
                with (state / name).open("r+b") as locked:
                    fcntl.flock(locked, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    listing(submit(b"/sessions"), with_selected=False)
                listing(submit(b"/sessions"))
            require(b"Unknown command" in submit(b"/sessions ID"), "Unexpected direct selection")
            require(b"Recent tasks" in submit(b"/tasks"), "Task list unavailable")
            details(submit(b"/session"))
            show = submit(b"/show")
            require(selected in show and newer not in show and b"No files selected" in show,
                    "Listing changed session or restored source access")
            require(b"No source files selected" in submit(b"/view entry.py"), "File access restored")
            policy.write_text(json.dumps(dict(rules, version=2, allow=[])))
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
    parser.add_argument("binary", type=Path, help="Trusted native Bolt binary")
    if not __debug__:
        parser.error("Enable assertions for terminal cleanup checks")
    binary = parser.parse_args().binary.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="bolt sessions tty ") as tmp:
        exercise(binary, Path(tmp).resolve())
