#!/usr/bin/env python3
"""Check the original and retained-comparison paths in real Linux terminals, without any model."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bench_more import read_chars
from check_chat import PLAIN, PROMPT, receive, terminal
from compare import require, sha


def exercise(binary, root, control):
    state, folder = root/"state", root/"project"
    folder.mkdir()
    alpha, beta = folder/"a.py", folder/"b.py"
    data = b"price = 40\n" + b"# body\n"*32000 + b"rate = 4\n"
    other = b"tax = 9\n"
    alpha.write_bytes(data)
    beta.write_bytes(other)
    output = []
    expected = 2 if control else 1

    def run(plain):
        marker = PLAIN if plain else PROMPT
        args = ["chat", "--state", state] + (["-p"] if plain else [])
        with terminal(binary, root, args) as (proc, fd, _):
            receive(fd, marker)

            def submit(label, op, msg, passes, withheld=None):
                before = read_chars(proc)
                payload = (op + "\r").encode()
                require(os.write(fd, payload) == len(payload), "Short terminal input")
                answer = receive(fd, marker, 20)
                n = read_chars(proc) - before
                require(msg.encode() in answer and (not withheld or withheld.encode() not in answer),
                        (label, answer[-330:]))
                if passes is not None:
                    require(0 <= n - passes*len(data) < 65536, (label, n, passes))
                output.append(dict(plain=plain, case=label, reads=n, passes=passes))

            def preview():
                submit("view", "/view b.py", "tax = 9", 0)

            find = '/find-all ["price","tax"]'
            submit("select", "/context .", "read tree", 0)
            submit("initial", "/find price", "a.py:1", 2)
            preview()
            submit("new_query", find, "b.py:1", expected)
            submit("first_page", "/view a.py", "price = 40", 2)
            submit("second_page", "/more", "body", 1)
            preview()
            submit("after_three_views", "/find rate", "rate = 4", expected)
            preview()
            stamp = alpha.stat()
            alpha.write_bytes(data.replace(b"rate = 4", b"rate = 7"))
            os.utime(alpha, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            submit("unseen_edit", "/find rate", "rate = 7", 2, "rate = 4")
            preview()
            extra = folder/"c.py"
            extra.write_text("fee = 10\n")
            submit("new_member", "/find fee", "c.py:1", 2)
            preview()
            extra.unlink()
            submit("lost_member", "/find fee", "0 matches", 2, "c.py:")
            preview()
            submit("view_is_latest", "/pick matches", "Use /find", 0)
            submit("no_pin_after_pick", "/find tax", "b.py:1", 2)
            preview()
            submit("bad_query", '/find-all ["x","x"]', "distinct", 0)
            submit("retry", "/find price", "a.py:1", 2)
            preview()
            submit("bad_view", "/view zzz.py", "file", 0)
            submit("after_failed_view", "/find price", "a.py:1", 2)
            preview()
            submit("clear", "/clear", "selection cleared", 0)
            submit("select_again", "/context .", "read tree", 0)
            submit("fresh", find, "a.py:1", 2)
            preview()
            beta.write_bytes(b"api_key=NeverDisplay\n")
            submit("unsafe_sibling", find, "potential credentials", None, "NeverDisplay")
            beta.write_bytes(other)
            submit("after_withheld", "/find rate", "rate = 7", 2)
            alpha.write_bytes(data)
            os.write(fd, b"/exit\r")
        require(not state.exists() and alpha.read_bytes() == data and beta.read_bytes() == other,
                "Unexpected lasting change")

    run(True)
    run(False)
    return dict(binary=sha(binary), control=control, bytes=len(data), checks=output)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("binary", type=Path)
    cli.add_argument("--control", action="store_true")
    cli.add_argument("--out", type=Path)
    args = cli.parse_args()
    with tempfile.TemporaryDirectory(dir="/tmp") as name:
        result = exercise(args.binary.resolve(strict=True), Path(name), args.control)
    if args.out:
        with args.out.open("x") as out:
            print(json.dumps(result, indent=2), file=out)
    print(f"Passed {len(result['checks'])} terminal observations")
