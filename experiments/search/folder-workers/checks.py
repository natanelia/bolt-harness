#!/usr/bin/env python3
"""Exercise the worker boundary separately from timings. Never run project code."""
import argparse
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
from measure import CORES, START, authorize, case, fixture, lines, records, require, terminal


def exercise(exe, root, env, _):
    small = root / "other"
    wide = root / "wide"
    fixture.make(wide)
    stamp = wide / "f0000.py"
    original = stamp.read_bytes()
    hidden = {}
    for name in ("private.py", "ignored.txt", ".hidden.py", "secret.py"):
        data = b"VALUE = 'PRIVATE_SIDE'\n"
        (wide / name).write_bytes(data)
        hidden[name] = data
    changing = wide / "f0812.py"
    unfitted = wide / "f0100.py"
    saved = changing.read_bytes()
    tiny = unfitted.read_bytes()
    audit = []
    with terminal(exe, root, env) as chat:
        def command(label, cmd, need=(), avoid=()):
            raw = chat.step((cmd + "\r").encode(), START)
            echo, *reply = lines(raw.partition(START)[0])
            require(echo == cmd, f"{label} echo mismatch")
            answer = "\n".join(reply)
            require(all(term in answer for term in need)
                    and all(term not in answer for term in (*avoid, "PRIVATE_SIDE")),
                    f"{label} incorrect response {reply[-5:]!r}")
            audit.append(label)

        cmd = '/find-all --parallel @../wide ["ID0000","ID8191","absent"]'
        both = "Parallel · 8192 files searched · 8192 rechecked"
        once = "Parallel · 8192 files searched · 0 rechecked"
        valid = ("8192 files · 4 omitted", "ID0000 · 1 match", "f0000.py:2 ID0000'",
                 "ID8191 · 1 match", "f8191.py:2 ID8191'", "absent · 0 matches")
        no_access = ("Choose Sandboxed",)
        withheld = ("Local ·", "files searched", "1 match", "f0000.py:2")
        command("no_permission", cmd, no_access, withheld)
        authorize(chat, "s")
        command("small", '/find-all --parallel @../other ["RATE"]',
                ("Standard reader", "rate.py:", "RATE = 40"), ("Parallel ·",))
        command("first", cmd, (*valid, both))
        # The option changes scheduling only. A serial search and its
        # parallel successor must still compare the same complete identity.
        command("serial", cmd.replace("--parallel ", ""), valid, ("Parallel ·",))
        command("from_serial", cmd, (*valid, once))
        stat = changing.stat()
        changing.write_bytes(saved.replace(b"ID0812", b"OK0812"))
        os.utime(changing, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        require(changing.stat().st_size == stat.st_size, "Size changed")
        command("changed_miss", cmd, (*valid, both))
        command("new_hit", '/find-all --parallel @../wide ["OK0812","ID0812"]',
                (once, "f0812.py:2 OK0812'", "ID0812 · 0 matches"))
        changing.write_bytes(saved)
        command("restored", cmd, (*valid, both))
        # One complete group, then a large leaf forces a serial tail.
        unfitted.write_bytes(b"#" * 65536)
        command("serial_tail", cmd, (*valid, "Parallel · 96 files searched · 96 rechecked"))
        unfitted.write_bytes(tiny)
        command("recovered", cmd, (*valid, both))
        changing.write_bytes(b"\xffunsupported\n")
        command("invalid_text", cmd, ("UTF-8",), withheld)
        changing.write_bytes(saved)
        command("after_failure", cmd, (*valid, both))
        stamp.write_bytes(original + b"#\x1b[0m\n")
        command("invisible", cmd, ("Withheld",), withheld)
        stamp.write_bytes(original)
        command("after_display_failure", cmd, (*valid, both))
        link = wide / "alias.py"
        os.link(changing, link)
        command("hard_link", cmd, ("hard link",), withheld)
        link.unlink()
        command("after_link", cmd, (*valid, both))
        authorize(chat, "r")
        command("downgraded", cmd, no_access, withheld)
        authorize(chat, "s")
        command("fresh_grant", cmd, (*valid, both))
    require(not records(root), "Unexpected model activity")
    for name, expected in hidden.items():
        require((wide / name).read_bytes() == expected, "Omitted input changed")
        (wide / name).unlink()
    fixture.verify(wide)
    require((small / "rate.py").read_text() == case.SOURCE, "Small input changed")
    return dict(checks=audit, original_files=fixture.N, model_calls=0,
                provenance=dict(driver=case.sha(HERE), helpers=fixture.source()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    require(sys.flags.isolated and sys.dont_write_bytecode and sys.flags.no_site and __debug__,
            "Use python3 -ISB")
    require(sorted(os.sched_getaffinity(0)) == CORES, "Assign CPUs 0–3")
    print(json.dumps(case.run(args.binary.resolve(strict=True), False, check=exercise),
                     sort_keys=True, indent=2))
