"""Prepare a universal, unsigned signing kit. No account or network access."""
import argparse
from pathlib import Path
import re
import subprocess
import zipfile

import package
from package import require, sha


def prepare(target, zig, out):
    source = package.frozen_source()
    version = package.package_version(source)
    match = re.fullmatch(r"5\.0\.0-alpha\.([1-9][0-9]{0,5})", version)
    require(match and int(match[1]) > 14, "Expected an update-capable alpha")
    require(not package.command("git", "status", "--porcelain", "--untracked-files=no"),
            "Commit the reviewed source first")
    slices = {}
    for label in ("macos-x86_64", "macos-arm64"):
        binary = (target / package.TARGETS[label] / "release/nymcode").read_bytes()
        package.inspect_native(label, binary)
        package.check_binary_source(binary, package.source_fingerprint(source))
        require(version.encode() in binary, "Wrong release version")
        slices[label] = binary
    files = {"nymcode": package.universal(slices), **package.notices(zig)}
    for name in ("preinstall", "update", "install", "sign.command"):
        template = source["scripts/macos/" + name]
        data = template.replace(b"@BUILD@", match[1].encode())
        subprocess.run(["bash", "-n"], input=data, check=True)
        files[name] = data
    files["REVISION"] = (package.command("git", "rev-parse", "HEAD") + "\n").encode()
    files["README.md"] = source["docs/MAC_UPDATES.md"]
    files["SHA256SUMS"] = "".join(f"{sha(data)}  {name}\n" for name, data in sorted(files.items())).encode()
    prefix = f"NymCode-{version}-mac-signing/"
    with zipfile.ZipFile(out, "x") as archive:
        for name, data in files.items():
            entry = zipfile.ZipInfo(prefix + name)
            entry.external_attr = (0o100755 if name in ("nymcode", "sign.command") else 0o100644) << 16
            archive.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
    with zipfile.ZipFile(out) as archive:
        require(len(archive.namelist()) == len(files) and
                all(archive.read(prefix + k) == v for k, v in files.items()), "Signing kit readback failed")
    print(sha(out.read_bytes()), out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("target", "zig", "out"):
        parser.add_argument("--" + name, required=True, type=Path)
    prepare(**vars(parser.parse_args()))
