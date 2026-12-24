#!/usr/bin/env python3
"""Index rustc's printed LLVM definitions by line number and byte range, without running them."""
import argparse
from pathlib import Path
import re
import sys


def definitions(stream):
    """Expect one LLVM function header and one unindented closing brace per definition."""
    name = active = None
    offset = 0
    for line,raw in enumerate(stream,1):
        if active is None:
            if raw.startswith(b"define "):
                symbol = re.search(rb'@("(?:[^"\\]|\\.)*"|[^\s(]+)\(',raw)
                if symbol is None:
                    raise ValueError(f"Unexpected function header at line {line}")
                key = symbol.group(1).decode()
                active = line,offset,name or key,key
                name = None
            elif raw.startswith(b"; ") and not raw.startswith(b"; Function Attrs:"):
                name = raw[2:].rstrip().decode()
            elif not raw.startswith(b";"):
                name = None
        offset += len(raw)
        if active is not None and raw.rstrip() == b"}":
            first,start,title,key = active
            yield first,line,start,offset-start,title,key
            active = None
    if active is not None:
        raise ValueError("Unterminated definition")


def index(stream,expected=None):
    """Return a compact UTF-8 TSV. Byte starts are zero-based. Lines are one-based and inclusive."""
    rows = ["first_line\tlast_line\toffset\tbytes\tfunction\tsymbol\n"]
    seen = set()
    for first,last,offset,size,title,key in definitions(stream):
        if key in seen or any(c in title+key for c in "\t\r\n"):
            raise ValueError("Duplicate or ambiguous symbol")
        seen.add(key)
        rows.append(f"{first}\t{last}\t{offset}\t{size}\t{title}\t{key}\n")
    if not seen or (expected is not None and len(seen) != expected):
        raise ValueError("Index count differs from LLVM verifier")
    return "".join(rows).encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("module",type=Path)
    args = parser.parse_args()
    with args.module.open("rb") as source:
        sys.stdout.buffer.write(index(source))
