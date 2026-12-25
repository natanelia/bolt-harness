#!/usr/bin/env python3
"""Exercise filtered tree grants, cursor expiry and scan pins in a pseudoterminal."""
import argparse
import json
import os
from pathlib import Path
import re
import tempfile

from check_chat import PLAIN, receive, terminal
from check_terminal_scope import submit
from compare import require, sha, tree


def exercise(binary, root, startup, grant):
    args = ["chat", "-p", "--state", root/"state"]
    if startup:
        args += ["--"+grant, "src", "--glob", "src/**/price?.ts"]
    with terminal(binary, root, args) as (_, fd, _):
        receive(fd, PLAIN)
        if not startup:
            submit(fd, "/"+grant+" src")
            submit(fd, "/glob src/**/price?.ts")
        preview = submit(fd, "/show")
        require(b"src/**/price?.ts" in preview, "Missing filter")
        first = submit(fd, "/find select_fee")
        require(b"1 matches" in first and b"price1.ts:1" in first and b"withheld" not in first,
                "Unexpected match")
        require(b"Later tasks must match" in submit(fd, "/require"), "Missing tree requirement")
        bad = submit(fd, "/view src/private.ts")
        require(b"outside the filtered selection" in bad and b"withheld" not in bad,
                "Filtered view returned excluded content")
        require(b"Invalid --glob" in submit(fd, "/glob ../*.ts"), "Invalid pattern accepted")
        detail = submit(fd, "/view src/lib/price1.ts")
        require(b"select_fee" in detail and b"/more" in detail, "Missing page or cursor")
        submit(fd, "/glob *.py")
        require(b"No next page" in submit(fd, "/more"), "Carried cursor across filter change")
        require(b"First use /view" in submit(fd, "/require"), "Carried preview across filter change")
        second = submit(fd, "/find select_fee")
        require(b"2 matches" in second and b"format.py" in second and b"withheld" not in second,
                "Positive filter union differs")
        require(b"Require" in submit(fd, "/show"), "Previous explicit condition lost")
        submit(fd, "/clear")
        reset = submit(fd, "/show")
        require(b"No files selected" in reset and b"price?" not in reset and b"Require " not in reset,
                "Clearing grants left an old filter or condition")
        os.write(fd, b"/exit\r")
    ids = [re.search(rb"Local .+? ([0-9a-f]{12}) ", row)[1].decode() for row in (first,second)]
    require(ids[0] != ids[1], "No new scan identity for new filter")
    return ids


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("binary", type=Path)
    p.add_argument("--out", type=Path)
    args=p.parse_args()
    binary=args.binary.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="bolt-filter-") as tmp:
        root=Path(tmp)
        project=root/"project"
        folder=project/"src"
        (folder/"lib").mkdir(parents=True)
        (folder/"lib/price1.ts").write_text("export const select_fee = 7;\n"+"// x\n"*3000)
        (folder/"private.ts").write_text("export const select_fee = 'withheld';\n")
        (folder/"format.py").write_text("def select_fee(): return 3\n")
        before=tree(project)
        ids=[exercise(binary, root, startup, grant)
             for startup in (True, False) for grant in ("scope", "context")]
        require(all(item==ids[0] for item in ids) and before==tree(project) and not (root/"state").exists(),
                "Startup and interactive filters diverged or modified local data")
    if args.out:
        with args.out.open("x") as out:
            print(json.dumps(dict(schema="bolt.chat-globs/1",driver=sha(Path(__file__)),binary=sha(binary),
                                  sessions=len(ids), model_calls=0, history=False, host_changes=False,
                                  matching_selections=True, cursor_invalidated=True),indent=2),file=out)
    print("Four terminal selections agree. Previous search and page handles expired.")


if __name__=="__main__":
    main()
