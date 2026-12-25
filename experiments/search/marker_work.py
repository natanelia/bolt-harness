"""Compare two Bolt fragment tables on the same source archive. No timings or source output."""
import argparse
import hashlib
import itertools
import json
from pathlib import Path
import re


def table(path):
    # Use the compiled tables' literal inputs. Never evaluate Rust source.
    definition = path.read_bytes().split(b"const PIECES:", 1)[1].split(b"\n];", 1)[0]
    groups = [[] for _ in range(8)]
    matches = re.findall(rb'\(b"([ -~]{4})", ([0-7])\)', definition)
    if len(matches) != definition.count(b'(b"') or not matches:
        raise ValueError("Unrecognized fragment syntax")
    for piece, index in matches:
        groups[int(index)].append(piece)
    patterns = set()
    for group in groups:
        if not group:
            raise ValueError("Empty mask")
        choices = [{byte & 15 for byte in column} for column in zip(*group, strict=True)]
        patterns.update(bytes(item) for item in itertools.product(*choices))
    return patterns


def measure(root, folder, pattern, tables):
    paths = sorted((root/folder).rglob(pattern))
    if not paths:
        raise ValueError("No input files")
    digest = hashlib.sha256()
    size = windows = 0
    counts = {label: 0 for label in tables}
    # High bits suppress a possible match. Count each start only once.
    translate = bytes(i & 15 if i < 128 else 255 for i in range(256))
    for path in paths:
        data = path.read_bytes()
        digest.update(path.relative_to(root).as_posix().encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(data).digest())
        size += len(data)
        low = data.translate(translate)
        windows += max(0, len(data)-3)
        for label, accepted in tables.items():
            counts[label] += sum(low[i:i+4] in accepted for i in range(len(low)-3))
    return dict(files=len(paths), bytes=size, sha256=digest.hexdigest(), windows=windows, candidates=counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Bolt archive with src and scripts")
    parser.add_argument("old", type=Path, help="First markers_x86.rs")
    parser.add_argument("new", type=Path, help="Second markers_x86.rs")
    args = parser.parse_args()
    tables = dict(old=table(args.old), new=table(args.new))
    print(json.dumps(dict(schema="bolt.marker-work/1",
                          patterns={k: len(v) for k,v in tables.items()},
                          rust=measure(args.root, "src","*.rs", tables),
                          python=measure(args.root,"scripts","*.py", tables)), indent=2))


if __name__ == "__main__":
    main()
