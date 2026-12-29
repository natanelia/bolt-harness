#!/usr/bin/env python3
"""Prepare an ARM64 Wine console fixture from pinned Debian archives.

Needs Python 3.11+, curl, dpkg-deb and a trusted copy of debian.lock.json.
No package installation or maintainer script. Only the resulting initramfs
enters the offline compatibility image. Never run this from a candidate tree.
"""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import tarfile


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def fetch(package, folder, offline):
    name, size, filename = package["Name"], int(package["Size"]), package["Filename"]
    require(re.fullmatch(r"[a-z0-9+.-]+", name) and name[0].isalnum() and 0 < size <= 80*1024*1024
            and package["Architecture"] in ("arm64", "all"), "Unexpected package")
    require(re.fullmatch(r"pool/main/[a-z0-9+._~/-]+/[a-zA-Z0-9+._~-]+\.deb", filename)
            and ".." not in filename, "Unexpected package path")
    path = folder/(name + ".deb")
    if not offline and not path.exists():
        with path.open("xb") as output:
            subprocess.run(["curl", "--fail", "--silent", "--show-error", "--max-time", "180",
                            "--max-filesize", str(size), "https://deb.debian.org/debian/"+filename],
                           stdout=output, check=True)
    require(path.is_file() and not path.is_symlink() and path.stat().st_size == size, "Missing package or wrong size")
    with path.open("rb") as source:
        require(hashlib.file_digest(source, "sha256").hexdigest() == package["SHA256"], "Package hash mismatch")
    return path


def append(output, ino, mode, name, content, length):
    # Linux newc archive. All names refer only to the guest ramdisk.
    name = name.encode("utf-8")+b"\0"
    fields = [ino, mode, 0, 0, 1, 1700000000, length, 0, 0, 0, 0, len(name), 0]
    header = b"070701"+"".join(f"{value:08x}" for value in fields).encode()+name
    output.write(header + bytes(-len(header) % 4))
    offset = output.tell()
    shutil.copyfileobj(content, output, 65536)
    require(output.tell()-offset == length, "Short package member")
    output.write(bytes(-length % 4))


def pack(archives, dest):
    count, total = 0, 0
    with dest.open("xb") as sink, gzip.GzipFile(filename="", fileobj=sink, mode="wb", mtime=0, compresslevel=2) as out:
        for path in archives:
            with subprocess.Popen(["dpkg-deb", "--fsys-tarfile", path], stdout=subprocess.PIPE) as proc:
                with tarfile.open(fileobj=proc.stdout, mode="r|") as archive:
                    for item in archive:
                        relative = PurePosixPath(item.name)
                        if not relative.parts:
                            continue
                        require(relative.parts[0] in ("etc", "usr") and ".." not in relative.parts, "Outside guest runtime")
                        count += 1
                        total += item.size
                        require(count < 20000 and total <= 800*1024*1024, "Excessive package contents")
                        name = str(relative)
                        if item.isdir():
                            append(out, count, stat.S_IFDIR|0o755, name, io.BytesIO(), 0)
                        elif item.issym():
                            link = item.linkname.encode()
                            append(out, count, stat.S_IFLNK|0o777, name, io.BytesIO(link), len(link))
                        elif item.isreg():
                            with archive.extractfile(item) as stream:
                                append(out, count, stat.S_IFREG|(item.mode & 0o755), name, stream, item.size)
                        else:
                            raise ValueError("Unsupported package entry "+name)
                require(proc.wait(timeout=15) == 0, "Failed package decoding")
        append(out, count+1, 0, "TRAILER!!!", io.BytesIO(), 0)
    print(f"{count} members, {total:,} payload bytes, {dest.stat().st_size:,} bytes compressed.")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, required=True, help="Trusted private package cache")
    p.add_argument("--offline", action="store_true", help="Only use already downloaded packages")
    p.add_argument("--out", type=Path, required=True, help="Fresh archive path")
    args = p.parse_args()
    args.cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = json.loads(Path(__file__).with_name("debian.lock.json").read_bytes())
    files = [fetch(item, args.cache, args.offline) for item in lock["packages"]]
    pack(files, args.out)


if __name__ == "__main__":
    main()
