#!/usr/bin/env python3
"""Ship the audited Linux terminal and lazy CPU launcher in one owner-download archive."""
import argparse
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import stat
import sys
import tarfile
import tomllib
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import package_apps as apps
import check_release12 as local_release

VERSION = "0.3.0"
NAME = f"NymCode-Local-{VERSION}-alpha.12-linux-x86_64"
# The independently measured optional supervisor pins its original runtime.
APP = apps.app_title(local_release.VERSION) + "-linux-x86_64"
NYMCODE = local_release.EXECUTABLE
STARTER = "4a15829580d8aefa2ca2b80c30e5c05ad4be48d1fa0e1efe83d6295a395621df"
SOURCE = "c637d852162739bb023e2ea4219f7809dbd13360"
LOCAL = "integrations/local/"
LIMIT = 20 * 1024**2
INPUTS = {
    "chat.py": "961f6d98cbea1b15265e2f6b50e891e8fa742c4253011bb67c64cf41efbcb052",
    "peer.py": "dbe827527d3f0f05191ef0d0e5703ea3f7e382ba8abeea07dea44444c937da48",
    "native/Cargo.toml": "e6f7c54f748f969de0eef745784595d0859fafdd6700a81cf902d36e794fad9d",
    "native/Cargo.lock": "c875aba1c74fff87d75492450461eeda544c9b8ee17ee76be5badaa1c007b278",
    "native/src/setup.rs": "b92e44f2f10893c31231218e0e74fad8b66aa4e97c8251b6af96f4cfc97738de",
    "native/src/checks.rs": "7a935ec8a4254bbe8204ebe782f4a74d03f34734820e205c747817681d2d269d",
    "native/src/supervision.rs": "93a23d322143d4c07cccdf8f141adf58dbbee26f3f2b1ba0ff7eeb9ed3d2e348",
    "native/src/main.rs": "c07c761eedb6a38ebc5e06ea5445bc82c8769c0e69707f67016cd57bed57abec",
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read(path, pin=None):
    meta = path.lstat()
    require(stat.S_ISREG(meta.st_mode) and 0 < meta.st_size <= LIMIT, "Expected a bounded regular file")
    with path.open("rb") as f:
        data = f.read(LIMIT + 1)
    require(meta.st_size == len(data) and (pin is None or sha256(data).hexdigest() == pin), "Changed input")
    return data


def index(files):
    return {key: sha256(data).hexdigest() for key, data in sorted(files.items())}


def compiled_inputs(files):
    """Catch an otherwise self-consistent archive made from a reused build directory."""
    executable = files["nymcode-local"]
    for name in ("chat.py", "peer.py"):
        source = files[LOCAL + name]
        require(source and source in executable, "Launcher and Python files differ. Use a fresh Cargo target.")


def source_args(parser):
    parser.add_argument("--app", required=True, type=Path)
    parser.add_argument("--sha256", required=True, help="Trusted SHA-256 of the Linux x86-64 compact app")
    parser.add_argument("--distribution", required=True, type=Path, help="Matching full preview folder")
    parser.add_argument("--launcher", required=True, type=Path)


def audited_pair(distribution):
    paired = local_release.distribution(local_release.records(), distribution)
    checked = json.loads((local_release.LAB / "downloads/gate-replay.json").read_bytes())["checked"]
    require(paired.archives == checked["dist"]["archives"], "The local model build needs its original distribution")
    return paired


def files(app, starter, distribution, pin):
    # The packaging revision contributes to BUILD.json, so an app cannot embed
    # its own final archive hash. Require the external pin and full readback.
    require(type(pin) is str and len(pin) == 64 and app.name == APP + ".tar.gz",
            "Expected the pinned alpha.12 Linux app")
    data = read(app, pin)
    paired = audited_pair(distribution)
    result = apps.inspect(data, "linux-x86_64", paired, include=True)
    selected = index(result)
    require(selected.get("nymcode") == NYMCODE and selected.get(LOCAL + "peer.py") == INPUTS["peer.py"],
            "Unknown terminal or peer")
    require(not {"LOCAL.md", "LOCAL.json", "nymcode-local"}.intersection(result), "App occupies a local bundle path")
    for name, digest in INPUTS.items():
        key = LOCAL + name
        require(key not in result or selected[key] == digest, "Packaged sources differ from the launcher")
        result[key] = read(ROOT / LOCAL / name, digest)
    result["LOCAL.md"] = read(ROOT / LOCAL / "native/LOCAL.md")
    result["nymcode-local"] = read(starter, STARTER)
    compiled_inputs(result)
    # A second manifest keeps the original app record specific to nymcode.
    lock = tomllib.loads(result[LOCAL + "native/Cargo.lock"].decode())
    bundled = tomllib.loads(read(ROOT / "Cargo.lock").decode())
    present = {(p["name"], p["version"], p.get("checksum")) for p in bundled["package"]}
    require(all((p["name"], p["version"], p.get("checksum")) in present
                for p in lock["package"] if p["name"] != "nymcode-local"), "Separate dependency review needed")
    require("THIRD_PARTY_NOTICES.txt" in result and any(n.startswith("licenses/") for n in result),
            "Missing third-party notices")
    info = dict(schema="bolt.local.bundle/1", target="x86_64-unknown-linux-musl", terminal_archive=pin,
                launcher_source=SOURCE, launcher_rustc="1.100.1 (20ddd0171 2026-11-25)",
                model_included=False, unsigned=True, members=index(result))
    result["LOCAL.json"] = (json.dumps(info, sort_keys=True, indent=2) + "\n").encode()
    return result


def header(name, data):
    entry = tarfile.TarInfo(NAME + "/" + name)
    entry.mode = 0o755 if name in {"nymcode", "nymcode-local"} else 0o644
    entry.size = len(data)
    entry.mtime = 1798445635
    return entry


def image(expected):
    memory = io.BytesIO()
    with tarfile.open(fileobj=memory, mode="w:", format=tarfile.USTAR_FORMAT) as archive:
        for name, content in sorted(expected.items()):
            archive.addfile(header(name, content), io.BytesIO(content))
    require(memory.tell() <= LIMIT, "Archive over budget")
    return memory.getvalue()


def verify(path, expected):
    """Require every header, mode, path, body and the end marker before extraction."""
    content = read(path)
    require(content.startswith(b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x02\xff"), "Changed gzip header")
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        unpacked = decoder.decompress(content, LIMIT + 1)
    except zlib.error as e:
        raise ValueError("Damaged transport") from e
    require(decoder.eof and not decoder.unused_data and not decoder.unconsumed_tail,
            "Truncated stream or trailing member")
    require(len(unpacked) <= LIMIT and unpacked == image(expected), "Changed local download")
    return dict(file=path.name, bytes=len(content), sha256=sha256(content).hexdigest(),
                files=len(expected), app_sha256=json.loads(expected.get("LOCAL.json", b"{}")).get("terminal_archive"),
                terminal=NYMCODE, launcher=STARTER)


def package(folder, expected):
    target = folder / (NAME + ".tar.gz")
    with target.open("xb") as f:
        with gzip.GzipFile(fileobj=f, filename="", mode="wb", mtime=0, compresslevel=9) as zipped:
            zipped.write(image(expected))
    return verify(target, expected)


def main():
    args = argparse.ArgumentParser(description=__doc__)
    source_args(args)
    action = args.add_mutually_exclusive_group(required=True)
    action.add_argument("--out", type=Path, help="Existing empty output directory")
    action.add_argument("--audit", type=Path, help="Verify without running or extracting the app")
    options = args.parse_args()
    expected = files(options.app, options.launcher, options.distribution, options.sha256)
    report = verify(options.audit, expected) if options.audit else package(options.out, expected)
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
