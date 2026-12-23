#!/usr/bin/env python3
"""Package frozen Rust outputs. No upload, code signing or registry changes."""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import struct
import subprocess
import tarfile
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]
TARGETS = {
    "linux-x86_64": "x86_64-unknown-linux-musl",
    "linux-arm64": "aarch64-unknown-linux-musl",
    "macos-arm64": "aarch64-apple-darwin",
    "macos-x86_64": "x86_64-apple-darwin",
    "windows-x86_64": "x86_64-pc-windows-gnu",
    "windows-arm64": "aarch64-pc-windows-gnullvm",
}


def command(*args):
    return subprocess.check_output(args, cwd=ROOT, text=True).strip()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def notices(zig):
    metadata = json.loads(command("cargo", "metadata", "--format-version", "1", "--locked", "--offline"))
    used = set()
    for target in TARGETS.values():
        dep_list = command("cargo", "tree", "--locked", "--offline", "--prefix", "none", "--format",
                           "{p}", "-e", "normal,build", "--target", target)
        used.update(" ".join(s.split()[:2]) for s in dep_list.splitlines())
    files = {}
    summary = ["Bolt third-party notices", "", "Rust crates in the platform builds and their build dependencies", ""]
    for pkg in sorted(metadata["packages"], key=lambda p: (p["name"], p["version"])):
        key = f"{pkg['name']} v{pkg['version']}"
        if not pkg["source"] or key not in used:
            continue
        label = key.replace(" v", "-")
        summary.append(f"{key}   {pkg['license']}")
        directory = Path(pkg["manifest_path"]).parent
        found = False
        for f in sorted(directory.iterdir()):
            if f.is_file() and f.name.lower().startswith(("licen", "copying", "copyright", "notice")):
                files[f"licenses/crates/{label}/{f.name}"] = f.read_bytes()
                found = True
        require(found, f"Check licensing for {label}")
    sysroot = Path(command("rustc", "--print", "sysroot"))/"share/doc/rust"
    files["licenses/rust/COPYRIGHT-library.html"] = (sysroot/"COPYRIGHT-library.html").read_bytes()
    for f in (sysroot/"licenses").iterdir():
        if f.is_file():
            files["licenses/rust/licenses/"+f.name] = f.read_bytes()
    files["licenses/toolchain/Zig-LICENSE"] = (zig/"LICENSE").read_bytes()
    files["licenses/toolchain/musl-COPYRIGHT"] = (zig/"lib/libc/musl/COPYRIGHT").read_bytes()
    summary += ["", "The licenses directory includes the source notices and Rust standard library notices.",
                "Linux uses musl. Windows uses the MinGW-w64 ABI. Apple binaries link system libraries.",
                "The external Linux guest is built separately. See docs/RUNNER.md before distributing it.", ""]
    files["THIRD_PARTY_NOTICES.txt"] = "\n".join(summary).encode()
    return files


def pe_imports(data, offset):
    """Read imported DLL names without loading a Windows executable."""
    count, = struct.unpack_from("<H", data, offset+6)
    width, = struct.unpack_from("<H", data, offset+20)
    require(struct.unpack_from("<H", data, offset+24)[0] == 0x20B, "Expect PE32+")
    start, size = struct.unpack_from("<II", data, offset+24+120)
    sections = [struct.unpack_from("<8sIIII", data, offset+24+width+40*i) for i in range(count)]

    def physical(address):
        for _, length, rva, raw, pos in sections:
            if rva <= address < rva+min(length, raw):
                return pos+address-rva
        raise ValueError("Missing PE section")

    names = []
    for i in range(min(size//20, 256)):
        address, = struct.unpack_from("<I", data, physical(start+20*i)+12)
        if address == 0:
            require(names, "Missing Windows imports")
            return sorted(names)
        name = data[physical(address):physical(address)+260].split(b"\0", 1)[0].decode("ascii").lower()
        require(name in {"ntdll.dll", "kernel32.dll", "bcryptprimitives.dll"}
                or (name.startswith("api-ms-win-") and name.endswith(".dll") and "/" not in name and "\\" not in name),
                "Unexpected Windows runtime dependency")
        names.append(name)
    raise ValueError("Incomplete PE import table")


def macho_profile(data, arm):
    """Inspect the minimum OS, imports and the linker's local ARM64 code directory."""
    count, width = struct.unpack_from("<II", data, 16)
    pos = 32
    imports = []
    minimum = None
    page_count = None
    loader = None
    for _ in range(count):
        tag, size = struct.unpack_from("<II", data, pos)
        require(size >= 8 and pos+size <= 32+width, "Unexpected Mach-O load command")
        if tag in (0xC, 0xE, 0x80000018):
            name, = struct.unpack_from("<I", data, pos+8)
            path = data[pos+name:pos+size].split(b"\0", 1)[0].decode("ascii")
            require(path.startswith("/usr/lib/") and ".." not in path, "Unexpected Apple library")
            if tag == 0xE:
                loader = path
            else:
                imports.append(path)
        elif tag == 0x32:
            platform, version = struct.unpack_from("<II", data, pos+8)
            require(platform == 1, "Expect the macOS platform")
            minimum = f"{version >> 16}.{version >> 8 & 255}.{version & 255}"
        elif tag == 0x1D:
            start, length = struct.unpack_from("<II", data, pos+8)
            magic, total, entries, kind, rel = struct.unpack_from(">5I", data, start)
            require((magic, total, entries, kind) == (0xfade0cc0, length, 1, 0), "Unexpected code directory")
            fields = struct.unpack_from(">9I4B", data, start+rel)
            magic, limit, _, flags, hashes, _, specials, pages, extent, size_hash, algo, _, log_page = fields
            require(magic == 0xfade0c02 and flags & 2 and not specials and size_hash == 32 and algo == 2,
                    "Expect a linker-generated ad hoc code directory")
            require(extent == start and rel+limit <= total and hashes+pages*size_hash <= limit and log_page <= 16,
                    "Incomplete code directory")
            page_size = 1 << log_page
            require(pages == (extent+page_size-1)//page_size, "Incomplete page coverage")
            for i in range(pages):
                expected = start+rel+hashes+i*size_hash
                measured = hashlib.sha256(data[i*page_size:min(extent, (i+1)*page_size)]).digest()
                require(data[expected:expected+size_hash] == measured, "Damaged Mach-O page")
            page_count = pages
        pos += size
    require(pos == 32+width and loader == "/usr/lib/dyld" and imports and minimum, "Invalid Mach-O profile")
    require(not arm or page_count, "Missing ARM64 code directory")
    return dict(minimum_macos=minimum, libraries=sorted(imports), ad_hoc_pages_verified=page_count)


def inspect_native(label, data):
    arm = label.endswith("arm64")
    if label.startswith("linux"):
        require(data[:6] == b"\x7fELF\x02\x01", "Expect a 64-bit little-endian ELF")
        machine = struct.unpack_from("<H", data, 18)[0]
        require(machine == (183 if arm else 62), "Wrong ELF architecture")
        offset = struct.unpack_from("<Q", data, 32)[0]
        width, count = struct.unpack_from("<HH", data, 54)
        require(all(struct.unpack_from("<I", data, offset+i*width)[0] != 3 for i in range(count)),
                "Linux build unexpectedly needs a dynamic loader")
        return dict(elf_interpreter=None)
    elif label.startswith("windows"):
        require(data[:2] == b"MZ", "Expect a PE file")
        offset = struct.unpack_from("<I", data, 60)[0]
        signature, machine = struct.unpack_from("<4sH", data, offset)
        require(signature == b"PE\0\0" and machine == (0xAA64 if arm else 0x8664), "Wrong PE architecture")
        require(struct.unpack_from("<H", data, offset+24+68)[0] == 3, "Expect Windows console subsystem")
        return dict(libraries=pe_imports(data, offset))
    else:
        magic, arch, _, filetype = struct.unpack_from("<IIII", data)
        require(magic == 0xfeedfacf and filetype == 2 and arch == (0x100000C if arm else 0x1000007),
                "Wrong Mach-O architecture")
        return macho_profile(data, arm)


def universal(binaries):
    # Place unmodified x64 and ARM64 Mach-O slices at 16 KiB boundaries.
    images = [binaries["macos-x86_64"], binaries["macos-arm64"]]
    out = bytearray(struct.pack(">II", 0xcafebabe, len(images)) + bytes(20*len(images)))
    for i, image in enumerate(images):
        arch, subtype = struct.unpack_from("<II", image, 4)
        out.extend(bytes(-len(out) % (1 << 14)))
        struct.pack_into(">IIIII", out, 8+20*i, arch, subtype, len(out), len(image), 14)
        out.extend(image)
    for i, image in enumerate(images):
        offset, size = struct.unpack_from(">II", out, 16+20*i)
        require(out[offset:offset+size] == image, "Damaged universal binary")
    return bytes(out)


def executable(path):
    return path.endswith(("/bh", ".exe", ".sh")) or path == "bh"


def make_archive(out, label, files, epoch, windows=False):
    prefix = label+"/"
    if windows:
        path = out/(label+".zip")
        with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=8) as z:
            for name, data in sorted(files.items()):
                entry = zipfile.ZipInfo(prefix+name, time.gmtime(epoch)[:6])
                entry.create_system = 3
                entry.external_attr = (0o100755 if executable(name) else 0o100644) << 16
                z.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)
        with zipfile.ZipFile(path) as z:
            require(z.testzip() is None and len(z.namelist()) == len(files), "Invalid ZIP")
            for name, data in files.items():
                require(z.read(prefix+name) == data, "ZIP member mismatch")
    else:
        path = out/(label+".tar.gz")
        with path.open("xb") as output, gzip.GzipFile(filename="", mode="wb", fileobj=output, mtime=epoch) as gz:
            with tarfile.open(fileobj=gz, mode="w") as t:
                for name, data in sorted(files.items()):
                    entry = tarfile.TarInfo(prefix+name)
                    entry.size, entry.mtime = len(data), epoch
                    entry.mode = 0o755 if executable(name) else 0o644
                    t.addfile(entry, io.BytesIO(data))
        with tarfile.open(path, "r:gz") as t:
            require(len(t.getmembers()) == len(files), "Unexpected TAR member count")
            for name, data in files.items():
                require(t.extractfile(prefix+name).read() == data, "TAR member mismatch")
    print(path.name, path.stat().st_size, flush=True)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bins", type=Path, required=True, help="One <target>/bh[.exe] under this directory per target")
    parser.add_argument("--zig", type=Path, required=True, help="Zig directory with LICENSE and lib/")
    parser.add_argument("--out", type=Path, required=True, help="Fresh output directory")
    parser.add_argument("--revision", required=True, help="Git revision used to build the six files")
    args = parser.parse_args()
    revision = command("git", "rev-parse", "--verify", args.revision+"^{commit}")
    subprocess.run(["git", "diff", "--exit-code", revision, "--", "src", "Cargo.toml", "Cargo.lock", "guest", "examples"],
                   cwd=ROOT, check=True)
    epoch = int(command("git", "log", "-1", "--format=%ct"))
    version = "5.0.0-alpha.1"
    out = args.out.absolute()
    out.mkdir(parents=True, exist_ok=False)
    binaries = {}
    digests = {}
    for label, target in TARGETS.items():
        file = "bh.exe" if label.startswith("windows") else "bh"
        data = (args.bins/target/file).read_bytes()
        profile = inspect_native(label, data)
        binaries[label] = data
        digests[label] = dict(target=target, sha256=sha(data), bytes=len(data), **profile)
    binaries["macos-universal"] = universal(binaries)
    for label in ["macos-arm64", "macos-x86_64"]:
        del binaries[label]
    metadata = dict(version=version, compiler=command("rustc", "--version"), revision=revision,
                    packaging_revision=command("git", "rev-parse", "HEAD"),
                    binaries=digests, macos_universal_sha256=sha(binaries["macos-universal"]),
                    official_signing=False)
    sources = {}
    for line in command("git", "ls-files").splitlines():
        f = ROOT/line
        if f.is_file() and not f.is_symlink():
            sources[line] = f.read_bytes()
    common = {name: data for name, data in sources.items() if name == "README.md" or
              name.startswith(("docs/", "examples/", "evidence/acceptance/", "evidence/platforms/"))}
    if "evidence/report.html" in sources:
        common["evidence/report.html"] = sources["evidence/report.html"]
    common.update(notices(args.zig))
    common["BUILD.json"] = (json.dumps(metadata, sort_keys=True, indent=2)+"\n").encode()
    if "evidence/acceptance/summary.json" in common:
        run = json.loads(common["evidence/acceptance/summary.json"])
        require(run["binary_sha256"] == digests["linux-x86_64"]["sha256"], "Gate A used another binary")
    archives = [make_archive(out, f"Bolt-{version}-source", sources, epoch, windows=True)]
    universal_files = dict(sources)
    universal_files.update(common)
    for label, binary in binaries.items():
        win = label.startswith("windows")
        name = "bh.exe" if win else "bh"
        universal_files[f"bin/{label}/{name}"] = binary
        files = {**common, name: binary}
        archives.append(make_archive(out, f"Bolt-{version}-{label}", files, epoch, windows=win))
    archives.append(make_archive(out, f"Bolt-{version}-all", universal_files, epoch, windows=True))
    (out/"SHA256SUMS").write_text("".join(f"{sha(path.read_bytes())}  {path.name}\n" for path in archives))


if __name__ == "__main__":
    main()
