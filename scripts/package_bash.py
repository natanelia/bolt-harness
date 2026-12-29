"""Build an offline Bash installer or a small HTTPS bootstrap from the same pinned apps."""
import argparse
import base64
import gzip
import io
from pathlib import Path
import re
import struct
import subprocess
import tarfile
import zipfile

import package
from package import ROOT, require, sha

KIT = "c4b8987bdb8b5a6ccbaec8d146ec5041abead170742baab743fee0a1ee1d7a73"
VERSION = "5.0.0-alpha.16"


def apps(kit, target):
    require(sha(kit.read_bytes()) == KIT, "Expected the reviewed alpha.16 Mac kit")
    source = package.frozen_source()
    require(package.package_version(source) == VERSION, "Review the new release first")
    identity = package.source_fingerprint(source)
    prefix = f"NymCode-{VERSION}-mac-signing/"
    with zipfile.ZipFile(kit) as z:
        common = {name[len(prefix):]: z.read(name) for name in z.namelist()
                  if name.startswith(prefix+"licenses/") or name == prefix+"THIRD_PARTY_NOTICES.txt"}
        mac = z.read(prefix+"nymcode")
    require(struct.unpack_from(">II", mac) == (0xcafebabe, 2), "Expected a universal binary")
    for i, arch in enumerate(("macos-x86_64", "macos-arm64")):
        offset, size = struct.unpack_from(">II", mac, 16+20*i)
        binary = mac[offset:offset+size]
        package.inspect_native(arch, binary)
        package.check_binary_source(binary, identity)
    yield "macos-universal", {"nymcode": mac, **common}
    for label in ("linux-x86_64", "linux-arm64"):
        binary = (target / package.TARGETS[label] / "release/nymcode").read_bytes()
        package.inspect_native(label, binary)
        package.check_binary_source(binary, identity)
        yield label, {"nymcode": binary, **common}


def payload(files):
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=6, mtime=0) as gz, tarfile.open(fileobj=gz, mode="w") as archive:
        for name, data in sorted(files.items()):
            require(not {"", ".", ".."}.intersection(name.split("/")), "Invalid path")
            entry = tarfile.TarInfo(name)
            entry.mode = 0o755 if name == "nymcode" else 0o644
            entry.size = len(data)
            archive.addfile(entry, io.BytesIO(data))
    return buf.getvalue()


def build(records, out, origin=None):
    if origin:
        require(re.fullmatch(r"https://[a-zA-Z0-9.-]+(?:/[a-zA-Z0-9_.-]+)*", origin),
                "Use a fixed HTTPS origin and optional path")
    out.mkdir(mode=0o700)
    cases = []
    for label, files in records:
        data = payload(files)
        name = f"NymCode-{VERSION}-{label}.tar.gz"
        if origin:
            (out/name).write_bytes(data)
            transfer = (f'curl -q --fail --silent --show-error --location --max-redirs 5 --proto =https --proto-redir =https --connect-timeout 10 '
                        f'--max-time 120 --max-filesize 33554432 --output "$scratch/app.tar.gz" "{origin}/{name}"')
        else:
            transfer = ("decode >\"$scratch/app.tar.gz\" <<'NYMCODE_PAYLOAD'\n"
                        + base64.encodebytes(data).decode("ascii") + "NYMCODE_PAYLOAD")
        cases.append(f'        {label})\n            archive_sha={sha(data)}\n'
                     f'            binary_sha={sha(files["nymcode"])}\n            {transfer}\n            ;;')
    text = (ROOT/"scripts/install-bash.sh.in").read_text()
    text = text.replace("@VERSION@", VERSION).replace("@PAYLOADS@", "\n".join(cases))
    script = out/("install.sh" if origin else "nymcode.sh")
    script.write_bytes(text.encode())
    subprocess.run(["bash", "-n", str(script)], check=True)
    sums = "".join(f"{sha(f.read_bytes())}  {f.name}\n" for f in sorted(out.iterdir()))
    (out/"SHA256SUMS").write_text(sums)
    print(sums, end="")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("kit", "target", "out"):
        parser.add_argument("--"+flag, type=Path, required=True)
    parser.add_argument("--origin", help="Generate a small curl bootstrap and three archives instead")
    args = parser.parse_args()
    build(apps(args.kit, args.target), args.out, args.origin)
