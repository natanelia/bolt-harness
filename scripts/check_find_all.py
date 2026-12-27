#!/usr/bin/env python3
"""Check grouped local searches with a real PTY and Linux read counters."""
import argparse
import json
import os
from pathlib import Path
import tempfile

from bench_more import read_chars
from check_chat import PLAIN, PROMPT, receive, terminal
from compare import require, sha


def exercise(binary, root):
    state = root/"state"
    project = root/"project"
    project.mkdir()
    code = project/"a.py"
    peer = project/"b.py"
    # "midpoint" crosses the 64 KiB input page and the next term starts
    # inside it. The first literal has a truncated preview of its own.
    prefix = b"ababa\n"*13
    data = prefix + b" "*(65533-len(prefix)) + b"midpoint\n" + b" "*35000 + "€\n".encode()
    code.write_bytes(data)
    peer.write_bytes(b"ababa\nmidpoint\n")
    records = []

    def run(plain):
        args = ["chat", "--state", state] + (["-p"] if plain else [])
        with terminal(binary, root, args) as (proc, fd, _):
            marker = PLAIN if plain else PROMPT
            receive(fd, marker)

            def submit(name, command, *expected, reads=None, reject=b"NeverDisplay"):
                before = read_chars(proc)
                payload = command.encode()+b"\r"
                require(os.write(fd, payload) == len(payload), "Short terminal input")
                block = receive(fd, marker)
                actual = read_chars(proc)-before
                require(all(s.encode() in block for s in expected) and reject not in block,
                        (name, block[-410:]))
                if reads is not None:
                    require(0 <= actual-reads*len(data) < 65536, (name, actual, reads))
                records.append({"name": name, "plain": plain, "rchar": actual, "passes": reads})
                return block

            submit("scope", "/read a.py", "a.py")
            batch = '/find-all ["aba","midpoint","point","missing"]'
            if not plain:
                batch = "/find aba\nmidpoint\npoint\nmissing"
            block = submit("four", batch, "aba · 13 matches", "Showing the first 8",
                           "midpoint · 1 matches", "a.py:14  midpoint",
                           "point · 1 matches", "a.py:14  point", "missing · 0 matches", reads=2)
            require(block.count(b"  a.py:") == 10, "Unequal or unbounded previews")
            if plain:
                # Once each answer is known, compare the independently
                # submitted single-literal results to the combined response.
                expected = block.split(b"live, rechecked\r\n")[-1].removesuffix(PLAIN)
                for term in ("aba", "midpoint", "point", "missing"):
                    single = submit("one_"+term, "/find "+term, "live, rechecked", reads=1)
                    result = single.split(b"live, rechecked\r\n")[-1].removesuffix(PLAIN)
                    require(result and expected.startswith(result), "Grouped answer changed")
                    expected = expected[len(result):]
                require(not expected, "Extra grouped output")
            submit("unicode", r'/find-all ["\u20ac","€X"]', "€ · 1 matches", "€X · 0 matches", reads=1)
            submit("pin", "/require", "must match")
            submit("duplicate", r'/find-all ["a","\u0061"]', "distinct", reads=0, reject=b"matches")
            submit("invalidated", "/require", "First use")
            submit("oversize", '/find-all ["a","b","c","d","e"]', "independent", reads=0)
            submit("empty", '/find-all ["a",""]', "nonempty", reads=0)
            submit("newline", r'/find-all ["a","b\nc"]', "nonempty", reads=0)
            submit("control", r'/find-all ["a","\u001b"]', reads=0, reject=b"matches")
            submit("secret", r'/find-all ["a","api\u005fkey="]', "potential credentials",
                   reads=0, reject=b"matches")
            submit("wrong_type", '/find-all ["a",1]', "Use /find-all", reads=0)
            submit("one", '/find ["X","Y"]', "0 matches", reads=2)
            submit("dashes", "/find --parallel midpoint", "0 matches", reads=1)
            fast = '/find-all --parallel ["midpoint","unknown"]'
            submit("single_parallel", fast, "single /context", reads=0, reject=b"matches")
            submit("clear", "/clear", "selection cleared")
            submit("tree", "/context .", "read tree")
            submit("both", batch, "aba · 14 matches", "midpoint · 2 matches", "b.py:2  midpoint", reads=2)
            if os.uname().sysname == "Linux" and os.uname().machine == "x86_64":
                submit("fallback", fast, "ordinary reader", "midpoint · 2 matches",
                       "unknown · 0 matches", reads=1)
            else:
                submit("fallback", fast, "requires Linux", reads=0, reject=b"matches")
            submit("bad_option", '/find-all --parallel ["a","a"]', "distinct", reads=0)
            peer.write_bytes(b"api_key=NeverDisplay\n")
            withheld = submit("unsafe_tail", batch, "potential credentials", reject=b"  a.py:")
            require(b"NeverDisplay" not in withheld and b"matches" not in withheld,
                    "Released a partial group")
            peer.write_bytes(b"ababa\nmidpoint\n")
            submit("clear_again", "/clear", "selection cleared")
            submit("one_file", "/read a.py", "a.py")
            submit("two_files", "/read b.py", "b.py")
            submit("multi_parallel", fast, "single /context", reads=0, reject=b"matches")
            submit("sealed", batch, "aba · 14 matches", "Showing first 8", "b.py:2  midpoint",
                   "missing · 0 matches")
            os.write(fd, b"/exit\r")

    run(True)
    run(False)
    require(not state.exists() and code.read_bytes() == data and peer.read_bytes() == b"ababa\nmidpoint\n",
            "Unexpected effect")
    return dict(binary=sha(binary), bytes=len(data), checks=records)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("binary", type=Path)
    cli.add_argument("--out", type=Path)
    args = cli.parse_args()
    with tempfile.TemporaryDirectory() as name:
        result = exercise(args.binary.resolve(strict=True), Path(name))
    if args.out:
        with args.out.open("x") as file:
            print(json.dumps(result, indent=2), file=file)
    print(f"Passed {len(result['checks'])} grouped terminal search checks")
