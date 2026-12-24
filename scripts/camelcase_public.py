"""Reconstruct the published camelcase fixtures as data. Never import project code."""
import re

from compare import ROOT, require

FIXTURE = ROOT / "tests/fixtures/camelcase"


def patched(name):
    require(name in ("codex","issue","release","canonical-release"), "Unknown public fixture")
    original = (FIXTURE/"index.js").read_bytes().splitlines(keepends=True)
    lines = (FIXTURE/(name+".patch")).read_bytes().splitlines(keepends=True)
    require(lines[:2] == [b"--- a/index.js\n", b"+++ b/index.js\n"], "Unexpected filename")
    target, old, pos = [], 0, 2
    while pos < len(lines):
        match = re.fullmatch(rb"@@ -(\d+),(\d+) \+(\d+),(\d+) @@\n", lines[pos])
        require(match is not None, "Invalid hunk")
        start, count, current, size = map(int, match.groups())
        require(old <= start-1 <= len(original), "Unexpected offset")
        target.extend(original[old:start-1])
        old = start-1
        require(current-1 == len(target), "Unexpected output offset")
        pos += 1
        while pos < len(lines) and not lines[pos].startswith(b"@@"):
            line = lines[pos]
            require(line[:1] in (b" ", b"-", b"+"), "Unexpected patch line")
            if not line.startswith(b"+"):
                require(old < len(original) and original[old] == line[1:], "Preimage mismatch")
                old += 1
            if not line.startswith(b"-"):
                target.append(line[1:])
            pos += 1
        require(start-1+count == old and current-1+size == len(target), "Mismatched hunk length")
    return b"".join(target+original[old:])
