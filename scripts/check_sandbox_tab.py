#!/usr/bin/env python3
"""Linux PTY exercise for Sandboxed path completion and its disclosure boundary."""
import ctypes
import json
import os
from pathlib import Path
import sys
import termios

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import check_sandbox as case
import check_sandbox_refs as refs
from check_sandbox import START, authorize, lines, records, require, terminal
from check_sandbox_walks import EVENT, OPEN, CLOSE

TAB = b"\t"
ENTER = b"\r"
CLEAR = b"\x15"
DOWN = b"\x1b[B"
WIDTHS = (40, 80, 114)


def exercise(binary, root, env, _):
    peer = root / "other"
    fee = root / "Cart Library/fees.mjs"
    rate = peer / "rate.py"
    tax = peer / "tax.py"
    tax.write_text(refs.SOURCE)
    hidden = peer / ".env"
    other = peer / "private_key.py"
    other.write_text("PRIVATE = 100\n")
    (peer/"link.py").symlink_to(rate)
    for i in range(12):
        (peer / f"z{i:02}.js").write_text("let x = 1;\n")
    lib = ctypes.CDLL(None, use_errno=True)
    observer = lib.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    require(observer >= 0, "Need Linux file observation")
    inputs = (rate, fee, tax, hidden, other)
    watched = {lib.inotify_add_watch(observer, os.fsencode(path), OPEN | CLOSE): path for path in inputs}
    require(len(watched) == len(inputs) and -1 not in watched, "Missing watch")

    def opened():
        events = []
        while True:
            try:
                block = os.read(observer, 8192)
            except BlockingIOError:
                return events
            for wd, mask, cookie, extra in EVENT.iter_unpack(block):
                require(wd in watched and mask in (OPEN, CLOSE) and not cookie and not extra,
                        "Lost name observation")
                if mask == OPEN:
                    events.append(watched[wd])

    def expect(keys, token, absent=()):
        raw = chat.step(keys, token.encode())
        screen = "\n".join(lines(raw))
        require(token in screen and all(s not in screen for s in
                ("private_key.py", "link.py", ".env", "PRIVATE = 100", "keep-this-line-local", *absent)),
                f"Unexpected picker response {screen[-320:]!r}")
        return screen

    try:
        with terminal(binary, root, env) as chat:
            expect(b"Inspect @../Ca\t", "@../Ca", ("Cart Library/",))
            require(not opened(), "Names before permission")
            authorize(chat, "s")
            for columns in WIDTHS:
                termios.tcsetwinsize(chat.fd, (24, columns))
                expect(CLEAR + b"/view @../Ca\t", "Cart Library/")
                expect(TAB, '@"../Cart Library/')
                expect(TAB, "fees.mjs", ("export const",))
                expect(ENTER, '@"../Cart Library/fees.mjs"', ("export const",))
                require(not opened() and not records(root), "Path selection opened a body or sent data")
                preview = "\n".join(lines(chat.step(ENTER, START)))
                require("export const fee = 550;" in preview, f"Wrong preview {preview[-240:]!r}")
                require(set(opened()) == {fee}, "Preview read a second file or failed")
            expect(b"Read @../other/\t", "rate.py", ("RATE = 40",))
            expect(DOWN, "› tax.py")
            expect(TAB, "Read @../other/tax.py", ("OTHER = 7",))
            expect(CLEAR + b"Read @../other/z\t", "Type more to narrow", ("z11.js",))
            expect(b"\x1b", "Enter")
            expect(CLEAR + b"Read @../other/z11\t", "z11.js")
            expect(CLEAR + b"Read @../other/priv\t", "No matching names")
            expect(CLEAR + b"Read @../other/li\t", "No matching names")
            expect(CLEAR + b"Read @../state/\t", "Names unavailable", ("trust-",))
            expect(CLEAR + b"\x1b[200~Inspect @../Ca\t\x1b[201~", "@../Ca", ("Cart Library/",))
            expect(CLEAR + b"Inspect @../Ca\t", "Cart Library/")
            expect(ENTER, '@"../Cart Library/')
            expect(TAB, "fees.mjs")
            expect(TAB, '@"../Cart Library/fees.mjs"')
            expect(b":1 and @../other/ta\t", "tax.py")
            expect(TAB, refs.QUOTED[:-2])
            require(not opened() and not records(root), "Names alone caused a read or model request")
            output = "\n".join(lines(chat.step(b":3\r", START)))
            require("Both inspected." in output and "keep-this-line-local" not in output
                    and [r["operation"] for r in records(root)] == ["finish"],
                    f"Completed references did not reach the first model turn {output[-400:]!r}")
            require(set(opened()) == {fee, tax}, "Read beyond the two selected references")
            # The grant can change between filling text and submitting it.
            expect(b"/view @../other/ra\t", "rate.py")
            expect(TAB, "@../other/rate.py")
            with terminal(binary, root, env) as second:
                authorize(second, "r")
            reply = "\n".join(lines(chat.step(ENTER, START)))
            require("Project access changed" in reply and "RATE = 40" not in reply, "Accepted a revoked preview")
            expect(b"/view @../other/ra\t", "Names unavailable", ("rate.py",))
            require(not opened() and len(records(root)) == 1, "Revocation left live lookup or permission")
    finally:
        os.close(observer)
    require(rate.read_text() == case.SOURCE and fee.read_text() == case.JS_SOURCE and tax.read_text() == refs.SOURCE,
            "The source changed")
    return dict(widths=list(WIDTHS), suggestion_source_opens=0, previews=len(WIDTHS),
                disclosure="two explicit references", requests=1, after_revocation=0,
                stopped=["state", "hidden", "link", "paste", "saved choice changed"],
                navigation=case.sha(HERE), sandbox=case.sha(Path(case.__file__)))


if __name__ == "__main__":
    if not sys.platform.startswith("linux") or not __debug__ or len(sys.argv) != 2:
        raise SystemExit("Use python3 -ISB scripts/check_sandbox_tab.py BINARY on Linux")
    case.HERE = refs.HERE
    print(json.dumps(case.run(Path(sys.argv[1]).resolve(strict=True), False, check=exercise),
                     indent=2, sort_keys=True))
