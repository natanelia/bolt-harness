#!/usr/bin/env python3
"""Build an unsigned, offline macOS component installer from the frozen universal app."""
import argparse
import datetime
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import struct
import subprocess
import tarfile
import tempfile
import xml.etree.ElementTree as ET
import zlib

ROOT = Path(__file__).resolve().parents[1]
VERSION = "5.0.0-alpha.14"
APP = f"NymCode-{VERSION}-preview-app-macos-universal"
PACKAGE = f"NymCode-{VERSION}-macos-universal.pkg"
BINARY_SHA = "0aaa5936973e7f827e19268c5101b0a0614a74bc081d888f8a9c85a5438a8bd7"
NOTICES = f"share/nymcode-{VERSION}"
LIMIT = 16 * 1024 * 1024

# Installer runs this before writing its payload. Never inspect the contents
# of an existing command, follow a link, or run a tool from the destination.
PREFLIGHT = ("""#!/bin/sh
set -eu
[ "$3" = "/" ] || { echo "Select the startup disk." >&2; exit 1; }
for path in /usr /usr/local /usr/local/bin /usr/local/share; do
    if [ -L "$path" ] || { [ -e "$path" ] && [ ! -d "$path" ]; }; then
        echo "Expected an ordinary directory at $path." >&2
        exit 1
    fi
done
for path in /usr/local/bin/nymcode /usr/local/""" + NOTICES + """; do
    if [ -e "$path" ] || [ -L "$path" ]; then
        echo "NymCode stopped to preserve the existing $path." >&2
        exit 1
    fi
done
exit 0
""").encode()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= LIMIT, "Unexpected file type or size")
    with path.open("rb") as stream:
        data = stream.read(LIMIT + 1)
    require(len(data) == info.st_size, "Input changed")
    return data


def source(app):
    record = json.loads((ROOT / "evidence/alpha14/downloads/gate-replay.json").read_bytes())
    require(sha(app) == record["checked"]["apps"][APP + ".tar.gz"], "Not the released Mac archive")
    files = {}
    with tarfile.open(fileobj=io.BytesIO(app), mode="r:gz") as archive:
        for member in archive:
            name = member.name.removeprefix(APP + "/")
            require(name != member.name and member.isfile() and
                    not {"", ".", ".."}.intersection(name.split("/")), "Unexpected archive path")
            if name == "nymcode":
                path = "bin/nymcode"
                epoch = member.mtime
            elif name == "THIRD_PARTY_NOTICES.txt" or name.startswith("licenses/"):
                path = NOTICES + "/" + name
            else:
                continue
            require(path not in files, "Duplicate archive member")
            files[path] = archive.extractfile(member).read()
    nymcode = files["bin/nymcode"]
    require(sha(nymcode) == BINARY_SHA and struct.unpack_from(">II", nymcode) == (0xCAFEBABE, 2)
            and {struct.unpack_from(">I", nymcode, i)[0] for i in (8, 28)} == {0x01000007, 0x0100000C},
            "Expected the released Intel and Apple Silicon executable")
    return files, int(epoch)


def run(*args, cwd=None, data=None):
    return subprocess.run(args, cwd=cwd, input=data, stdout=subprocess.PIPE, timeout=35, check=True).stdout


def bill(root, directory, files, epoch):
    # The BOM writer and reader are external packaging tools. Only ever
    # feed them the trusted, hash-pinned staging tree, never a supplied pkg.
    for name, (mode, data) in files.items():
        path = root / name
        if stat.S_ISDIR(mode):
            path.mkdir()
        else:
            path.write_bytes(data)
        path.chmod(stat.S_IMODE(mode))
    for name in files:
        os.utime(root / name, (epoch, epoch))
    bom = directory / "Bom"
    run("mkbom", "-u", "0", "-g", "0", root, bom)
    entries = run("lsbom", bom).decode().splitlines()
    checksums = run("cksum", *(n for n, (m, _) in files.items() if stat.S_ISREG(m)), cwd=root).decode()
    expected = {name: [f"{mode:o}", "0/0"] for name, (mode, _) in files.items()}
    for line in checksums.splitlines():
        crc, size, name = line.split(maxsplit=2)
        expected[name] += [size, crc]
    require(len(entries) == len(files) and {p: fields for p, *fields in map(str.split, entries)} == expected,
            "BOM differs from staged names, ownership, permissions, sizes or checksums")
    return read(bom)


def payload(files):
    members = {".": (0o40755, b"")}
    for name, body in sorted(files.items()):
        for parent in reversed(Path(name).parents):
            if parent != Path("."):
                members["./" + parent.as_posix()] = (0o40755, b"")
        members["./" + name] = (0o100755 if name == "bin/nymcode" else 0o100644, body)
    return members


def cpio(entries, epoch):
    # macOS flat-package Payload and Scripts use gzip-compressed portable
    # ASCII cpio. Fix the inode numbers and avoid host ACLs, devices and IDs.
    out = io.BytesIO()
    for inode, (path, (mode, data)) in enumerate([*entries.items(), ("TRAILER!!!", (0, b""))], 1):
        name = path.encode("ascii") + b"\0"
        header = f"070707000000{inode:06o}{mode:06o}000000000000000001000000{epoch:011o}{len(name):06o}{len(data):011o}"
        require(len(header) == 76, "Entry outside portable cpio limits")
        out.write(header.encode("ascii") + name + data)
    out.write(bytes(-out.tell() % 512))
    return gzip.compress(out.getvalue(), compresslevel=6, mtime=0)


def info(entries):
    size = sum((len(body) + 1023) // 1024 for _, body in entries.values())
    return f'''<?xml version="1.0" encoding="utf-8"?>
<pkg-info format-version="2" identifier="org.nymcode.harness.cli" version="5.0.0.14"
          install-location="/usr/local" auth="root" relocatable="false"
          overwrite-permissions="false" postinstall-action="none">
  <payload installKBytes="{size}" numberOfFiles="{len(entries)}"/>
  <bundle-version/>
  <upgrade-bundle/>
  <update-bundle/>
  <atomic-update-bundle/>
  <strict-identifier/>
  <relocate/>
  <scripts><preinstall file="./preinstall"/></scripts>
</pkg-info>
'''.encode()


def xar(parts, epoch):
    # Use libarchive's XAR writer on deterministic metadata. Normalize its
    # single wall-clock field so identical app archives yield identical pkgs.
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for name, data in parts.items():
            entry = tarfile.TarInfo(name)
            entry.mtime, entry.mode, entry.size = epoch, 0o644, len(data)
            entry.uname, entry.gname = "root", "wheel"
            archive.addfile(entry, io.BytesIO(data))
    raw = run("bsdtar", "-cf", "-", "--format=xar", "--options=xar:compression=none",
              "@-", data=stream.getvalue())
    header = struct.Struct(">4sHHQQI")
    magic, size, version, compressed, length, algorithm = header.unpack_from(raw)
    require((magic, size, version, algorithm) == (b"xar!", 28, 1, 1), "Unexpected XAR format")
    toc = ET.fromstring(zlib.decompress(raw[size:size + compressed]))
    require(toc.findtext("toc/checksum/offset") == "0" and toc.findtext("toc/checksum/size") == "20",
            "Unexpected XAR checksum layout")
    toc.find("toc/creation-time").text = datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S")
    xml = ET.tostring(toc, encoding="UTF-8", xml_declaration=True)
    packed = zlib.compress(xml, 9)
    # bsdtar block-pads the *original* table of contents. Its compressed
    # length changes with the creation time even when the payload is identical.
    # Preserve all declared bytes. Some libarchive versions append a TOC
    # fragment before padding, so never copy beyond the verified heap.
    end = max(int(d.findtext("offset")) + int(d.findtext("length"))
              for d in toc.findall("toc/file/data"))
    heap = raw[size + compressed:]
    require(end == 20 + sum(map(len, parts.values())) and len(heap) >= end
            and heap[20:end] == b"".join(parts.values()), "Unexpected XAR payload or extent")
    # SHA-1 is the XAR v1 TOC checksum. Published downloads use SHA-256.
    return (header.pack(magic, size, version, len(packed), len(xml), algorithm)
            + packed + hashlib.sha1(packed).digest() + heap[20:end])


def crosscheck(archive, parts):
    # Read the XAR and both nested cpio archives through libarchive without
    # extracting or running any payload or script on the build host.
    actual = run("bsdtar", "-tf", "-", data=archive).decode().splitlines()
    require(actual == list(parts), "Unexpected package paths")
    if archive.startswith(b"xar!"):
        for name, expected in parts.items():
            require(run("bsdtar", "-xOf", "-", name, data=archive) == expected, "Wrong XAR member " + name)
    else:
        require(run("bsdtar", "-xOf", "-", data=archive) == b"".join(parts.values()),
                "CPIO contents failed readback")


def build(app):
    files, epoch = source(app)
    entries = payload(files)
    scripts = {".": (0o40755, b""), "./preinstall": (0o100755, PREFLIGHT)}
    with tempfile.TemporaryDirectory(prefix="nymcode-installer-") as tmp:
        work = Path(tmp)
        bom = bill(work / "root", work, entries, epoch)
    parts = {"Bom": bom, "PackageInfo": info(entries),
             "Payload": cpio(entries, epoch), "Scripts": cpio(scripts, epoch)}
    for key, members in (("Payload", entries), ("Scripts", scripts)):
        crosscheck(parts[key], {name: body for name, (_, body) in members.items()})
    raw = xar(parts, epoch)
    crosscheck(raw, parts)
    return raw


def verify(directory, package):
    raw = read(directory / PACKAGE)
    require(raw == package, "Package differs from reconstructed release")
    require(read(directory / "SHA256SUMS") == f"{sha(raw)}  {PACKAGE}\n".encode(), "Incorrect package digest")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apps", type=Path, default=ROOT / "dist/alpha14/apps")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--out", type=Path, help="New folder for the installer and its SHA-256")
    action.add_argument("--verify", type=Path, help="Compare against an offline rebuild")
    args = parser.parse_args()
    os.umask(0o077)
    raw = build(read(args.apps / (APP + ".tar.gz")))
    if args.out:
        args.out.mkdir(mode=0o700)
        with (args.out / PACKAGE).open("xb") as stream:
            stream.write(raw)
        with (args.out / "SHA256SUMS").open("xb") as stream:
            stream.write(f"{sha(raw)}  {PACKAGE}\n".encode())
    verify(args.out or args.verify, raw)
    print(f"{sha(raw)}  {PACKAGE}")


if __name__ == "__main__":
    main()
