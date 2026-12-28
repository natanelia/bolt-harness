#!/usr/bin/env python3
"""Ship the audited Linux terminal and lazy CPU launcher in one owner-download archive."""
import argparse
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import stat
import tarfile
import tomllib
import zlib

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.2.0"
NAME = f"Bolt-Local-{VERSION}-linux-x86_64"
APP = "Bolt-5.0.0-alpha.10-preview-app-linux-x86_64"
APP_SHA = "291f83f69c2d5ba7f02a08bb43bdcaf7faac68e5c8feda4f2bcb1e0a100ddc06"
BOLT = "486de4243c45810ce29954e9798472a3587e0a36422ce394c6a37d27fae2ff10"
STARTER = "f851476002b08f7a238803f95131585935c49995dd7f60f4034fd3f829d3ebd0"
SOURCE = "9d781369c048d8db8cb8c868243643f84579fc0c"
LOCAL = "integrations/local/"
LIMIT = 20 * 1024**2
INPUTS = {
    "chat.py": "e30588f0b52b2bdf6ce6f262ca5a3dede4c56d8c6f10f761f3cd5405301f9148",
    "peer.py": "8de03fc7cefc941ef758c63cf29e81221b050399ec6dece1e884ddfb63428d3a",
    "native/Cargo.toml": "7ea76fea92f047c3c438e1247e6073713baf09ca4d1254670b738f56d5e05dfb",
    "native/Cargo.lock": "649f7540432f041853f32fab102eb98fda9fea55715cd102e74175effde64973",
    "native/src/setup.rs": "b50aeadb80fb2ccb8e785e57aa19fa69d8fa42e7b5083f7d602dec6aa53858b2",
    "native/src/checks.rs": "5571f16e8cedab8543c05ee68b28a0e5334c3dd5081ac733a9411fe6f5c6ed9e",
    "native/src/main.rs": "ff1775b9d10eef4d9c90ca8c9e83f3835dc1b27af9a73ce0ee80be39f3972c06",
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
    executable = files["bh-local"]
    for name in ("chat.py", "peer.py"):
        source = files[LOCAL + name]
        require(source and source in executable, "Launcher and Python files differ. Use a fresh Cargo target.")


def files(app, starter):
    data = read(app, APP_SHA)
    result = {}
    with tarfile.open(mode="r:gz", fileobj=io.BytesIO(data)) as archive:
        for m in archive:
            name = m.name.removeprefix(APP + "/")
            require(m.isfile() and name != m.name and not any(part in ("", ".", "..") for part in name.split("/"))
                    and name not in result and m.size <= LIMIT, "Unexpected Linux app entry")
            result[name] = archive.extractfile(m).read()
    require(index(result).get("bh") == BOLT and index(result).get(LOCAL + "peer.py") == INPUTS["peer.py"],
            "Unknown terminal or peer")
    for name, digest in INPUTS.items():
        result[LOCAL + name] = read(ROOT / LOCAL / name, digest)
    result["LOCAL.md"] = read(ROOT / LOCAL / "native/LOCAL.md")
    result["bh-local"] = read(starter, STARTER)
    compiled_inputs(result)
    # A second manifest keeps the original app record specific to bh.
    lock = tomllib.loads(result[LOCAL + "native/Cargo.lock"].decode())
    bundled = tomllib.loads(read(ROOT / "Cargo.lock").decode())
    present = {(p["name"], p["version"], p.get("checksum")) for p in bundled["package"]}
    require(all((p["name"], p["version"], p.get("checksum")) in present
                for p in lock["package"] if p["name"] != "bh-local"), "Separate dependency review needed")
    require("THIRD_PARTY_NOTICES.txt" in result and any(n.startswith("licenses/") for n in result),
            "Missing third-party notices")
    info = dict(schema="bolt.local.bundle/1", target="x86_64-unknown-linux-musl", terminal_archive=APP_SHA,
                launcher_source=SOURCE, launcher_rustc="1.100.1 (20ddd0171 2026-11-25)",
                model_included=False, unsigned=True, members=index(result))
    result["LOCAL.json"] = (json.dumps(info, sort_keys=True, indent=2) + "\n").encode()
    return result


def header(name, data):
    entry = tarfile.TarInfo(NAME + "/" + name)
    entry.mode = 0o755 if name in {"bh", "bh-local"} else 0o644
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
                files=len(expected), app_sha256=APP_SHA, terminal=BOLT, launcher=STARTER)


def package(folder, expected):
    target = folder / (NAME + ".tar.gz")
    with target.open("xb") as f:
        with gzip.GzipFile(fileobj=f, filename="", mode="wb", mtime=0, compresslevel=9) as zipped:
            zipped.write(image(expected))
    return verify(target, expected)


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--app", required=True, type=Path)
    args.add_argument("--launcher", required=True, type=Path)
    action = args.add_mutually_exclusive_group(required=True)
    action.add_argument("--out", type=Path, help="Existing empty output directory")
    action.add_argument("--audit", type=Path, help="Verify without running or extracting the app")
    options = args.parse_args()
    expected = files(options.app, options.launcher)
    report = verify(options.audit, expected) if options.audit else package(options.out, expected)
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
