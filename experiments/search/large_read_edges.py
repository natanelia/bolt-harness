#!/usr/bin/env python3
"""Compare two trusted POSIX bh builds on generated page seams. No project, account or network."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import struct
import subprocess
import tempfile

FILE = "fixture.ts"
MIB = 1024 * 1024
PAGE = 64 * 1024
SHORT = 48 * 1024
SEAMS = (SHORT, PAGE, 2 * SHORT, PAGE + SHORT, PAGE + PAGE - 256, 2 * PAGE)
EMOJI = "💡".encode()
SENTINEL = b"approved_first_line"
V1, V2 = "bolt.live-scan/1", "bolt.live-file/2"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def legacy(root, body):
    """Compute the older scheme independently for both sides of the threshold."""
    h = hashlib.sha256(V1.encode())
    for tag, label in ((b"r", "."), (b"f", FILE)):
        st = (root / label).lstat()
        key = label.encode()
        h.update(tag + struct.pack("<Q", len(key)) + key)
        h.update(struct.pack("<QQI", st.st_dev, st.st_ino, stat.S_IMODE(st.st_mode)))
    h.update(struct.pack("<Q", len(body)))
    h.update(body)
    h.update(bytes(8))
    return h.hexdigest()


def prefix(data, limit):
    # Every oracle input here is valid UTF-8 beginning at a character boundary.
    # Only the incomplete trailing character can be discarded.
    return data[:limit].decode("utf-8", "ignore")


def page(body, pos, limit):
    txt = prefix(body[pos:], limit)
    end = pos + len(txt.encode())
    return dict(path=FILE, offset=pos, line=body.count(b"\n", 0, pos) + 1,
                next_offset=end, text=txt, more=end < len(body))


def ranges(body, parts):
    starts = [0, *(m.end() for m in re.finditer(b"\n", body))]
    if starts[-1] != len(body):
        starts.append(len(body))
    return [dict(path=FILE, start=a, end=b, offset=starts[a - 1], next_offset=starts[b],
                 text=body[starts[a - 1]:starts[b]].decode()) for a, b in parts]


def results(body, literals):
    rows = []
    for text in literals:
        word = text.encode()
        count = body.count(word)
        hits = []
        at = 0
        for _ in range(min(count, 8)):
            offset = body.index(word, at)
            at = offset + len(word)
            excerpt = prefix(body[offset:offset + 96], 96).split("\n", 1)[0].split("\r", 1)[0]
            hits.append(dict(path=FILE, byte=offset, line=1 + body.count(b"\n", 0, offset),
                             excerpt=excerpt))
        rows.append(dict(query=text, hits=hits, matches=count, truncated=count > 8))
    return rows


def make(size=MIB + 37):
    return bytearray((SENTINEL + b"\r\n").ljust(size - 6, b".") + b"\nfinal")


def put(body, start, value):
    require(0 <= start <= len(body) - len(value), "Invalid fixture location")
    body[start:start + len(value)] = value


class Trial:
    def __init__(self, home, binaries):
        self.root = home / "work"
        self.root.mkdir()
        self.path = self.root / FILE
        self.state = home / "state"
        self.env = dict(HOME=str(home), PATH="", LANG="C", LC_ALL="C", TERM="dumb",
                        TMPDIR=str(home), NO_COLOR="1")
        if "BOLT_MANAGED_POLICY" in os.environ:
            self.env["BOLT_MANAGED_POLICY"] = os.environ["BOLT_MANAGED_POLICY"]
        self.binaries = binaries
        self.outcomes = {}
        self.inputs = 0
        self.revision = None

    def load(self, body):
        self.inputs += 1
        self.body = bytes(body)
        self.path.write_bytes(self.body)
        self.v1 = legacy(self.root, self.body)
        self.revision = None

    def check(self, args, output=None, failure=None, pin=None):
        case = f"fixture {self.inputs}, {args}"
        require((output is None) != (failure is None), "Missing or conflicting expectation")
        code, status = failure or (0, "answered")
        common = dict(schema="bolt.event/1", event="terminal", seq=1, exit=code, status=status)
        previous = None
        for idx, exe in enumerate(self.binaries):
            command = [exe, "--bare", "--no-history", "--json", "--state", self.state, *args]
            if pin:
                command.extend(("--expected-revision", pin))
            task = subprocess.run(command, cwd=self.root, env=self.env, stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=10)
            tag = f"{case}, build {idx}"
            require(task.returncode == code and not task.stderr,
                    f"{tag}, exit {task.returncode}, expected {code}")
            lines = task.stdout.splitlines()
            require(len(lines) == 1, f"{tag}, expected exactly one event")
            event = json.loads(lines[0])
            if failure:
                reason = event.get("reason")
                require(isinstance(reason, str) and reason and event == dict(common, reason=reason)
                        and SENTINEL not in task.stdout, f"{tag}, unexpected failure or disclosure")
            else:
                item = event["result"]
                for field in ("observed_us", "recheck_us"):
                    duration = item.pop(field)
                    require(type(duration) is int and duration >= 0, f"{tag}, invalid timing")
                rev = item["revision"]
                require(re.fullmatch("[a-f0-9]{64}", rev), f"{tag}, malformed revision")
                large = len(self.body) >= MIB
                old = not large or pin == self.v1
                if old:
                    require(rev == self.v1, f"{tag}, unexpected original identity")
                else:
                    require(rev != self.v1 and self.revision in (None, rev), f"{tag}, unstable identity")
                    self.revision = rev
                require(not pin or rev == pin, f"{tag}, pin changed")
                expected = dict(schema="bolt.scan/1", scope=FILE, directory=False, revision=rev,
                                view="live, rechecked", files=1, bytes=len(self.body), omitted=0,
                                host_changes=False, model_calls=0, **output)
                if large:
                    expected["revision_scheme"] = V1 if old else V2
                require(event == dict(common, result=expected), f"{tag}, oracle mismatch")
            require(previous is None or previous == event, f"{tag}, unequal terminal events")
            previous = event
            require(self.path.read_bytes() == self.body and not self.state.exists()
                    and list(self.root.iterdir()) == [self.path], f"{tag}, input or state changed")
        self.outcomes[status] = self.outcomes.get(status, 0) + 1

    def search(self, *terms, pin=None):
        self.check(["search", "--read", FILE, *terms],
                   dict(results=results(self.body, terms)), pin=pin)

    def read(self, pos, limit, pin=None):
        self.check(["read", FILE, "--offset", str(pos), "--bytes", str(limit)],
                   dict(page=page(self.body, pos, limit)), pin=pin)


def exercise(t):
    for size in (MIB - 1, MIB, MIB + 1):
        t.load(make(size))
        t.read(size - 8, 32)
        t.search("final", "not-present", pin=t.revision or t.v1)
        t.read(0, 10, pin=t.v1)
        if size == MIB:
            pinned, old = t.revision, t.v1
            changed = make(size)
            changed[-1] = ord("x")
            t.load(changed)
            for identity in (pinned, old):
                t.check(["read", FILE, "--bytes", "8"], failure=(5, "stale"), pin=identity)
                t.check(["search", "--read", FILE, "approved"], failure=(5, "stale"), pin=identity)
            t.read(0, 8)
            require(t.revision != pinned, "A same-size tail change kept the new revision")

    # Every lead/trail split gets a fresh, ASCII-prefix fixture so earlier
    # multibyte characters cannot shift subsequent page edges.
    for at in SEAMS:
        for split in (1, 2, 3):
            raw = make()
            pos = at - split
            put(raw, pos - 7, b"\r\nleft " + EMOJI + b" right\r\n")
            t.load(raw)
            t.search("left 💡 right", "💡", "right", "absent")
            t.read(pos - 5, 5 + split, pin=t.revision)
            t.read(pos, 6)
            t.check(["read", FILE, "--offset", str(pos + 1)], failure=(2, "blocked"))

    raw = make()
    for at in SEAMS:
        put(raw, at - 10, b"\ncr-edge!\r\nnext line\r\n")
    t.load(raw)
    t.search("cr-edge!", "next line")
    parts = [(18, 19), (3, 4), (15, 16), (6, 7), (9, 10), (12, 13), (21, 21)]
    t.check(["read", FILE, "--lines", ",".join(f"{a}-{b}" for a, b in parts)],
            dict(ranges=ranges(t.body, parts)))
    t.check(["read", FILE, "--line", "4", "--bytes", "9"], dict(page=page(t.body, SHORT + 1, 9)))

    # Match the maximal literal across both retained overlap and raw read seams.
    term = "key " * 39 + "edge"
    raw = make()
    for at in SEAMS:
        for cut in (at - 256, at):
            put(raw, cut - 80, term.encode())
    put(raw, PAGE * 5 - 2, b"ababa")
    put(raw, PAGE * 6 - 2, b"ababa")
    put(raw, PAGE * 9, b"clip " + b"." * 90 + EMOJI)
    t.load(raw)
    t.search(term, "aba", "clip ", "final")
    t.search(term, "aba", "final", pin=t.v1)
    t.check(["read", FILE, "--lines", "1-2", "--bytes", "32768"], failure=(3, "exhausted"))
    t.check(["read", FILE, "--offset", str(len(raw) + 1)], failure=(5, "partial"))
    t.read(len(raw), 4)

    for i, at in enumerate(SEAMS):
        raw = make()
        put(raw, at - (256 if i % 2 else 0) - 5, b"aUtHoRiZaTiOn:")
        t.load(raw)
        t.check(["read", FILE, "--bytes", "32"], failure=(2, "blocked"))
        t.check(["search", "--read", FILE, "approved"], failure=(2, "blocked"))
    for tail in (b"\x00", b"\xff", EMOJI[:3], "\u202e".encode()):
        raw = make()
        put(raw, len(raw) - len(tail), tail)
        t.load(raw)
        t.check(["read", FILE, "--lines", "1"], failure=(2, "blocked"))
        t.check(["search", "--read", FILE, "approved"], failure=(2, "blocked"))


def binary(value):
    path = Path(value)
    require(path.is_absolute() and path.is_file() and os.access(path, os.X_OK),
            "Supply an absolute path to a trusted executable")
    return path.resolve(strict=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("control", type=binary)
    cli.add_argument("trial", type=binary)
    args = cli.parse_args()
    require(os.name == "posix", "Original identity oracle requires POSIX metadata")
    with tempfile.TemporaryDirectory(prefix="bolt-seams-") as folder:
        trial = Trial(Path(folder).resolve(), (args.control, args.trial))
        exercise(trial)
        payload = {"fixtures": trial.inputs, "pairs": sum(trial.outcomes.values()),
                   "outcomes": trial.outcomes, "sha256": [
                       hashlib.sha256(p.read_bytes()).hexdigest() for p in trial.binaries]}
        print(json.dumps(payload, sort_keys=True))


if __name__ == "__main__":
    main()
