#!/usr/bin/env python3
"""Drive the real Bolt terminal with synthetic files and no model credentials."""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import pty
import select
import subprocess
import sys
import tempfile
import termios
import time

PROMPT = b"\x1b[?2004h"
PLAIN = b"bolt> "
IDLE = "pseudo-terminal idle, fresh process, warm cache"


def identity(exe):
    def digest(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    return dict(schema="bolt.terminal-idle/1", binary=digest(exe), script=digest(Path(__file__)))


def receive(fd, marker, timeout=5):
    deadline = time.monotonic() + timeout
    data = bytearray()
    while marker not in data:
        delay = deadline - time.monotonic()
        if delay <= 0 or not select.select([fd], [], [], delay)[0]:
            raise TimeoutError((marker, data[-512:]))
        chunk = os.read(fd, 8192)
        if not chunk or len(data) > 512 * 1024:
            raise ValueError("Unexpected terminal output")
        data.extend(chunk)
    return bytes(data)


@contextlib.contextmanager
def terminal(exe, root, args, **extra):
    master, slave = pty.openpty()
    termios.tcsetwinsize(slave, (24, 90))
    original = termios.tcgetattr(slave)
    env = dict(HOME=str(root), TERM="xterm-256color", PATH="", LANG="C.UTF-8", **extra)
    start = time.monotonic_ns()
    with subprocess.Popen([exe, *args], cwd=root/"project", env=env, stdin=slave,
                          stdout=slave, stderr=slave) as child:
        try:
            yield child, master, start
            assert child.wait(timeout=5) == 0
            assert termios.tcgetattr(slave) == original, "terminal settings leaked"
        finally:
            if child.poll() is None:
                child.kill()
            os.close(master)
            os.close(slave)


def managed_launcher(exe):
    """The direct entry points share the same policy as an explicit option."""
    with tempfile.TemporaryDirectory(prefix="bolt-welcome-") as folder:
        home = Path(folder).resolve()
        project = home / "project"
        project.mkdir()
        source = project / "limit.py"
        body = b"def allowed_value():\n    return 1739\n"
        source.write_bytes(body)
        policy = home / "managed.json"
        rules = dict(schema="bolt.policy/1", version=1, expires_ms=int(time.time()*1000) + 300000,
                     projects=[str(project)], require_contract=True, allow=["read"],
                     seconds=73, memory_mib=713, max_edits=0, max_decisions=2)
        for args in ([], ["chat"], ["tui"], ["chat", "--help-level", "guided"]):
            policy.write_text(json.dumps(rules))
            with terminal(exe, home, args, BOLT_MANAGED_POLICY=str(policy)) as (_, fd, _):
                welcome = receive(fd, PROMPT)
                assert all(b in welcome for b in (b"73 s", b"713 MiB", b"2 decisions", b"0 edits",
                                                  b"No files selected", b"chatgpt"))
                assert (b"guided" if "--help-level" in args else b"auto") in welcome
                os.write(fd, b"/read limit.py\r")
                assert b"read       limit.py" in receive(fd, PROMPT)
                os.write(fd, b"/view limit.py\r")
                result = receive(fd, PROMPT)
                assert b"live, rechecked" in result and b"return 1739" in result

                # A prior answer and matching bytes cannot outlive the grant.
                revoked = json.dumps(dict(rules, version=2, allow=[]))
                policy.write_text(revoked)
                for command in (b"/view limit.py\r", b"/find allowed_value\r"):
                    os.write(fd, command)
                    denied = receive(fd, PROMPT)
                    assert b"Managed policy denied" in denied
                    assert b"1739" not in denied and b"live, rechecked" not in denied
                os.write(fd, b"/exit\r")
            assert policy.read_text() == revoked and source.read_bytes() == body
            assert set(home.iterdir()) == {project, policy} and list(project.iterdir()) == [source]


def exercise(exe, root):
    with terminal(exe, root, []) as (_, fd, _):
        greeting = receive(fd, PROMPT)
        assert b"What should we build?" in greeting and b"\x1b[?1049h" not in greeting
        for command, result in [
            (b"/read sample.py", b"sample.py"),
            (b"/view sample.py", b"def fee"),
            (b"/find fee", b"sample.py:1"),
            (b"/find no-hit", b"0 matches"),
            (b"/focus-query fee", b"next task only"),
            (b"/focus-query fee", b"distinct literals"),
            (b"/focus-query tax", b"2 literal searches"),
            (b"/focus sample.py", b"clear preselected searches"),
            (b"/forget", b"history cleared"),
            (b"/focus sample.py", b"Focus"),
            (b"/focus-query fee", b"Clear /focus"),
            (b"/focus", b"sample.py"),
            (b"/focus-query api_key=example", b"potential credentials"),
            (b"/file ../no", b"path"),
            (b"/help-level guided", b"guided"),
            (b"/show", b"guided"),
            (b"/help-level auto", b"auto"),
            (b"/tasks", b"No private tasks"),
        ]:
            os.write(fd, command + b"\r")
            data = receive(fd, PROMPT)
            assert result.lower() in data.lower(), data
        os.write(fd, b"\x1b[200~/exit\rnot submitted\x1b[201~")
        receive(fd, b"not submitted")
        os.write(fd, b"\x15/find feX\x7fe\r")
        assert b"sample.py:1" in receive(fd, PROMPT)
        termios.tcsetwinsize(fd, (12, 42))
        os.write(fd, b"Why fee?\nMore info\r")
        data = receive(fd, PROMPT)
        assert b"bh login" in data, data
        if b"More info" not in data.split(PROMPT)[-1]:
            receive(fd, b"More info")
        os.write(fd, b"\x03")
        receive(fd, PROMPT)
        os.write(fd, b"/forget\r")
        receive(fd, PROMPT)
        os.write(fd, b"/exit\r")
    with terminal(exe, root, ["chat","--read","sample.py","-p"]) as (_, fd, _):
        assert b"\x1b" not in receive(fd, PLAIN)
        os.write(fd, b"/find fee\r")
        data = receive(fd, PLAIN)
        assert b"sample.py:1" in data and b"\x1b" not in data
        os.write(fd,b"/exit\r")


def pages(exe, root):
    work = root/"project"
    folder = work/"large selection"
    folder.mkdir()
    path = folder/"data.py"
    # A single long line, with the four-byte scalar split by the page limit.
    content = "#" + "a" * 12286 + "🔍SECOND_PAGE" + " " * 12288 + "\n#LAST_PAGE\n"
    path.write_text(content)
    neighbor = work/"neighbor.ts"
    neighbor.write_text("// keep\n")
    state = root/"lookup-state"
    with terminal(exe, root, ["chat", "-p", "--state", state]) as (_, fd, _):
        receive(fd, PLAIN)

        def check(command, expected, forbidden=None):
            os.write(fd, command + b"\r")
            result = receive(fd, PLAIN)
            assert expected in result and (forbidden is None or forbidden not in result), (
                command, expected, forbidden, result[-512:])

        view = b"/view large selection/data.py"
        check(b"/context large selection", b"read tree")
        check(view+b":2", b"LAST_PAGE", b"SECOND_PAGE")
        check(b"/more", b"No next page")
        check(view+b":2,1", b"combined read limit", b"LAST_PAGE")
        check(view+b":2,3", b"past the end", b"LAST_PAGE")
        check(view, b"byte 0 to 12287", b"SECOND_PAGE")
        check(b"/more", "🔍SECOND_PAGE".encode(), b"LAST_PAGE")
        check(b"/more", b"LAST_PAGE", b"next page of this revision")
        check(b"/more", b"No next page", b"SECOND_PAGE")
        check(view, b"next page of this revision")
        replacement = folder/"other.py"
        replacement.write_text(content)
        replacement.replace(path)
        check(b"/more", b"Stale evidence", b"SECOND_PAGE")
        check(b"/more", b"No next page")
        check(view, b"next page of this revision")
        path.write_text(content + "# api_key=example_only\n")
        check(b"/more", b"credential", b"SECOND_PAGE")
        check(b"/more", b"No next page")
        path.write_text(content)
        check(view, b"next page of this revision")
        check(b"/require", b"file", b"No requirement was replaced")
        check(b"/require", b"Later tasks must match")
        path.write_text(content.replace("LAST_PAGE", "UPDATED"))
        check(b"/more", b"Stale evidence", b"SECOND_PAGE")
        check(b"/more", b"No next page")
        check(b"/require", b"First use")
        check(view, b"next page of this revision")
        check(b"/require", b"No requirement was replaced")
        check(b"/ask Report using stale bytes", b"Stale evidence", b"bh login")
        check(b"/require clear", b"Startup conditions still apply")
        check(b"/find missing", b"0 matches")
        check(b"/require", b"tree")
        (folder/"added.ts").write_text("// missing")
        check(b"/ask Confirm the earlier absence", b"Stale evidence", b"bh login")
        check(b"/require clear", b"Chat scan requirements cleared")
        check(view, b"next page of this revision")
        check(b"/forget", b"history cleared")
        check(b"/more", b"No next page")
        check(view, b"next page of this revision")
        check(b"/read neighbor.ts", b"neighbor.ts")
        check(b"/more", b"No next page", b"SECOND_PAGE")
        # Multi-file lookups check the identity of the entire sealed selection.
        check(view+b":2", b"UPDATED", b"SECOND_PAGE")
        check(b"/more", b"No next page")
        check(view, b"byte 0 to 12287", b"SECOND_PAGE")
        check(b"/require", b"First use")
        check(b"/more", b"SECOND_PAGE")
        neighbor.write_text("// updated\n")
        check(b"/more", b"Stale evidence", b"UPDATED")
        check(view, b"next page of this revision")
        check(b"/clear", b"Source selection cleared")
        check(b"/more", b"No next page", b"SECOND_PAGE")
        os.write(fd, b"/exit\r")
    assert not state.exists(), "Local views should not create history"


def filenames(exe, root):
    folder = root/"project"/"names"
    folder.mkdir()
    for n in range(36):
        (folder/f"part{n:02}.py").write_text("NeverDisplay\n")
    (folder/"extra.ts").write_text("Ignored\n")
    state = root/"paths-state"
    with terminal(exe, root, ["chat","-p","--state",state]) as (_,fd,_):
        receive(fd,PLAIN)

        def check(cmd,want,absent=b"NeverDisplay"):
            os.write(fd,cmd+b"\r")
            data = receive(fd,PLAIN,10)
            assert want in data and absent not in data and b"NeverDisplay" not in data, (cmd,data[-400:])

        check(b"/files",b"No source files selected. Use /permissions",b"part00.py")
        check(b"/context names",b"read tree")
        check(b"/glob *.py",b"*.py")
        check(b"/files",b"36 matching files",b"part32")
        check(b"/more",b"part35.py",b"part31")
        check(b"/require",b"First use")
        check(b"/files",b"next page of names",b"extra.ts")
        (folder/"part33.py").write_text("Another value in the same object\n")
        check(b"/more",b"part33.py",b"Another value")
        check(b"/files",b"part00.py")
        (folder/"later.py").write_text("Added\n")
        check(b"/more",b"Stale evidence",b"part33.py")
        check(b"/more",b"No next page")
        check(b"/files",b"37 matching files")
        check(b"/view names/extra.ts",b"outside",b"Ignored")
        check(b"/more",b"No next page")
        check(b"/files",b"contents unchecked")
        check(b"/clear",b"Source selection cleared")
        check(b"/more",b"No next page")
        os.write(fd,b"/exit\r")
    assert not state.exists(), "Name discovery must not write task or account state"


def why(exe, root):
    # This test executable reads a synthetic prompt, verifies its exact
    # intervention boundary and has no real provider or CLI configuration.
    fixture = Path(__file__).resolve().parents[1]/"tests/fixtures/codex_cli.py"
    peer = root/"guided"
    peer.write_bytes(b"#!"+os.fsencode(sys.executable)+b"\n"+fixture.read_bytes().split(b"\n",1)[1])
    peer.chmod(0o700)
    (root/"project/src").mkdir()
    (root/"project/src/view.ts").write_text('export const label = "Grey";\n')
    args = ["chat", "--read", "src/view.ts", "--provider", "codex", "--codex", peer,
            "--model", "test-coding", "--state", root/"tasks", "--task-launcher", "-p"]
    with terminal(exe,root,args) as (_,fd,_):
        receive(fd,PLAIN)
        for cmd, result in [(b"/fail-fast yes",b"Use /fail-fast"),
                            (b"/fail-fast retry",b"retry the failed regression first"),
                            (b"/fail-fast on",b"on for /fix"),
                            (b"/help-level guided",b"no additional model requests"),
                            (b"Where is the label?",b"Look at label."),
                            (b"/why",b"token and price impact unknown"),
                            (b"/checks",b"on for /fix"), (b"/fail-fast off",b"full test group"),
                            (b"/help-level minimal",b"minimal"), (b"/show",b"minimal")]:
            os.write(fd,cmd+b"\r")
            data=receive(fd,PLAIN,12)
            assert result in data, data[-2048:]
        os.write(fd,b"/exit\r")
    assert peer.with_suffix(".audit").read_text().splitlines()==["r0"]*3


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("binary",type=Path)
    p.add_argument("--samples",type=int,default=0)
    p.add_argument("--out",type=Path)
    args = p.parse_args()
    if not __debug__ or args.samples < 0 or (args.out and not args.samples):
        p.error("Enable assertions and supply positive --samples when recording a report")
    exe = args.binary.resolve(strict=True)
    if args.out:
        header = identity(exe)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        project = root/"project"
        project.mkdir()
        source = project/"sample.py"
        body = "def fee():\n    return 42\n"
        source.write_text(body)
        exercise(exe, root)
        managed_launcher(exe)
        pages(exe, root)
        filenames(exe, root)
        why(exe, root)
        assert source.read_text()==body
        print("Terminal checks passed")
        if args.samples:
            samples=[]
            for _ in range(args.samples):
                with terminal(exe,root,[]) as (_,fd,start):
                    receive(fd,PROMPT)
                    ready=time.monotonic_ns()
                    os.write(fd,b"Q")
                    receive(fd,b"Q")
                    echo=time.monotonic_ns()
                    os.write(fd,b"\x15/exit\r")
                    samples.append(dict(ready_us=(ready-start)//1000,echo_us=(echo-ready)//1000))
            for metric in ("ready_us","echo_us"):
                values=sorted(s[metric] for s in samples)
                print(metric,"p50",values[(len(values)-1)//2],"p95",values[(95*len(values)-1)//100])
            if args.out:
                if header != identity(exe):
                    raise ValueError("Changed terminal executable or driver during capture")
                with args.out.open("x") as f:
                    json.dump(dict(**header, condition=IDLE, samples=samples), f)
                    f.write("\n")

if __name__=="__main__":
    main()

