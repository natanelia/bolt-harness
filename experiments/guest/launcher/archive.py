#!/usr/bin/env python3
"""Pack one completed public block, or replay the full series without launching Bolt."""
import argparse
from contextlib import contextmanager
import gzip
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import zlib

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import series
from report import ARMS, ERRORS, Invalid, need, report

LIMIT = 4 * 1024 * 1024
# Never materialize a path supplied by the archive. Keep empty stderr streams.
NAMES = ["results.jsonl"] + [
    f"{cycle}-{arm}/{stream}.{kind}"
    for cycle in range(series.PAIRS)
    for arm in ARMS
    for stream in sorted(series.STREAMS)
    for kind in ("jsonl", "stderr")
]


def encode(streams):
    return json.dumps(streams, separators=(",", ":"), sort_keys=True, ensure_ascii=False).encode()


def decode(body):
    need(len(body) <= LIMIT, "oversized block")
    streams = json.loads(body)
    need(type(streams) is dict and streams.keys() == set(NAMES)
         and all(isinstance(value, str) and (not value if key.endswith(".stderr") else value)
                 for key, value in streams.items()), "incomplete or unexpected streams")
    need(encode(streams) == body, "noncanonical or duplicate records")
    return streams


def pack(source, out):
    need(source.is_dir() and not source.is_symlink() and report(source)["comparable"],
         "use an audited block")
    streams = {}
    size = 0
    for name in NAMES:
        p = source / name
        need(not p.parent.is_symlink() and not p.is_symlink() and p.is_file(), "missing or linked stream")
        with p.open("rb") as handle:
            raw = handle.read(LIMIT - size + 1)
        size += len(raw)
        need(size <= LIMIT and not any(v in raw for v in
             (b"/home/", b"/workspace/", b"/tmp/", b"Bearer ", b"-----BEGIN ")), "check public data")
        streams[name] = raw.decode("utf-8")
    body = encode(streams)
    decode(body)
    with out.open("xb") as dest:
        dest.write(gzip.compress(body, compresslevel=6, mtime=0))
    print(hashlib.sha256(body).hexdigest(), out.name)


def load(path, root):
    need(path.is_file() and not path.is_symlink() and path.stat().st_size <= LIMIT, "bad archive")
    with gzip.open(path, "rb") as stream:
        body = stream.read(LIMIT + 1)
    streams = decode(body)
    root.mkdir()
    for name in NAMES:
        p = root / name
        p.parent.mkdir(exist_ok=True)
        p.write_bytes(streams[name].encode())


@contextmanager
def unpack(folder):
    with tempfile.TemporaryDirectory(prefix="bolt-lanes-") as work:
        roots = []
        for n in range(1, series.BLOCKS + 1):
            target = Path(work) / str(n)
            load(folder / f"batch-{n}.json.gz", target)
            roots.append(target)
        yield roots


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--sensitivity", action="store_true", help="Also check variation by order and block")
    mode.add_argument("--pack", nargs=2, type=Path, metavar=("BLOCK", "FRESH.json.gz"))
    args = parser.parse_args()
    try:
        if args.pack:
            return pack(*args.pack)
        with unpack(HERE / "blocks") as roots:
            if args.sensitivity:
                import sensitivity
                result = sensitivity.replay(roots)
            else:
                result = series.series(roots)
        print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    except (*ERRORS, EOFError, zlib.error) as error:
        reason = str(error) if isinstance(error, Invalid) else type(error).__name__
        parser.exit(1, "Series withheld. " + reason + "\n")


if __name__ == "__main__":
    main()
