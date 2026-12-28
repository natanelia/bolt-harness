#!/usr/bin/env python3
"""Recreate one isolated launcher prototype from exact Git objects."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = "9d781369c048d8db8cb8c868243643f84579fc0c"
PATCH = HERE / "supervision.patch"
LOCAL = Path("integrations/local")
INPUTS = tuple(LOCAL / name for name in (
    "chat.py", "peer.py", "native/Cargo.lock", "native/Cargo.toml",
    "native/src/checks.rs", "native/src/main.rs", "native/src/setup.rs",
))
NEW = LOCAL / "native/src/supervision.rs"
DRIVERS = tuple(Path("scripts") / name for name in (
    "check_local_chat.py", "check_chat.py", "check_statusline.py",
))


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def git(*args, cwd=ROOT, data=None):
    return subprocess.run(["git", *args], input=data, stdout=subprocess.PIPE, check=True,
                          cwd=cwd, timeout=10, env=dict(PATH=os.environ["PATH"], LC_ALL="C",
                                                        GIT_CEILING_DIRECTORIES=str(cwd.parent))).stdout


def original(path):
    return git("show", f"{BASE}:{path.as_posix()}")


def create(folder):
    folder = folder.parent.resolve(strict=True) / folder.name
    if folder.is_relative_to(ROOT) or folder.name in ("", ".", ".."):
        raise ValueError("Choose a fresh path outside the checkout")
    patch = PATCH.read_bytes()
    if hashlib.sha256(patch).hexdigest() != "d31d0bba2f0f2b05ce9b4a114bd8f8bf17ef86037161395682c51c8106767020":
        raise ValueError("Review changed patch before applying")
    folder.mkdir(mode=0o700)
    for name in INPUTS:
        target = folder / name
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        target.write_bytes(original(name))
    for flags in (["--check"], []):
        git("apply", "--whitespace=error", *flags, "-", cwd=folder, data=patch)
    return folder


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    print(create(parser.parse_args().destination) / LOCAL / "native")
