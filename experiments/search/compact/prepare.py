#!/usr/bin/env python3
"""Produce isolated, exact variants of the alpha.11 Linux reader for the experiment."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import check_release11 as release
from package import check_binary_source, source_fingerprint, require
from release_bundle import read, MIB

FILE = "src/source/scan/readers.rs"
INITIAL = "d438a45de5ad06f138f146d12180bf27306facb3cabbdb119353ff4adedebcd4"
PATCHED = "e5589975ed5e0101e2d12d264d785ce7d7d0ecc510ba4273cd36e4a5f0bcad9e"
CONFIGS = {"pair": (2, 1), "compact": (3, 1), "buffered": (3, 2)}


def digest(data):
    return sha256(data).hexdigest()


def variant(reader, name):
    require(digest(reader) == PATCHED, "Unexpected patched reader")
    workers, pages = CONFIGS[name]
    for option, old, new in (("WORKERS", 3, workers), ("PAGES_PER_WORKER", 1, pages)):
        token = f"const {option}: usize = {old};".encode()
        require(reader.count(token) == 1, "Ambiguous reader configuration")
        reader = reader.replace(token, f"const {option}: usize = {new};".encode())
    return reader


def create(name, folder):
    files = release.input_files()
    require(digest(files[FILE]) == INITIAL, "Unexpected base reader")
    folder.mkdir(mode=0o700)
    for key, data in files.items():
        path = folder / key
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as destination:
            destination.write(data)
    # Only this path may differ. Never apply an experimental patch to the user checkout.
    subprocess.run(["git", "apply", "--whitespace=error", HERE / "reader.patch"], cwd=folder, check=True)
    reader = folder / FILE
    files[FILE] = variant(reader.read_bytes(), name)
    reader.write_bytes(files[FILE])
    require(files == {p.relative_to(folder).as_posix(): p.read_bytes()
                      for p in folder.rglob("*") if p.is_file()}, "Unexpected modified input")
    return dict(version=release.VERSION, base=release.CONTROLLER, name=name,
                readers=CONFIGS[name][0], pages_per_helper=CONFIGS[name][1],
                input=digest(files[FILE]), fingerprint=source_fingerprint(files))


def verify(name, binary):
    from tempfile import TemporaryDirectory

    with TemporaryDirectory(prefix="reader-check-") as tmp:
        identity = create(name, Path(tmp) / "build")
    data = read(binary, 32 * MIB)
    check_binary_source(data, identity["fingerprint"])
    return dict(identity, bytes=len(data), sha256=digest(data))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=CONFIGS)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--out", type=Path, help="New source directory outside the checkout")
    action.add_argument("--verify", type=Path, help="Validate and record the built executable")
    args = parser.parse_args()
    if args.out:
        require(not args.out.resolve().is_relative_to(ROOT), "Use a private directory outside the checkout")
        result = create(args.name, args.out)
    else:
        result = verify(args.name, args.verify)
    print(json.dumps(result, sort_keys=True))
