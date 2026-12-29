#!/usr/bin/env python3
"""Package frozen Rust outputs. No upload, code signing or registry changes."""
import argparse
import gzip
import hashlib
import io
import json
import re
import shutil
import stat
import tomllib
from pathlib import Path
import struct
import subprocess
import tarfile
import time
import zipfile


ROOT = Path(__file__).resolve().parents[1]
SUMS = "SHA256SUMS"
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


def checksums(path):
    result = {}
    require(stat.S_ISREG(path.lstat().st_mode) and path.stat().st_size <= 65536, "Invalid SHA256SUMS file")
    for row in path.read_text(encoding="ascii").splitlines():
        m = re.fullmatch(r"([a-f0-9]{64})  ([A-Za-z0-9_.-]+)", row)
        require(m and m[2] not in result, "Malformed or duplicate release checksum")
        result[m[2]] = m[1]
    return result


def notices(zig):
    metadata = json.loads(command("cargo", "metadata", "--format-version", "1", "--locked", "--offline"))
    used = set()
    for target in TARGETS.values():
        dep_list = command("cargo", "tree", "--locked", "--offline", "--prefix", "none", "--format",
                           "{p}", "-e", "normal,build", "--target", target)
        used.update(" ".join(s.split()[:2]) for s in dep_list.splitlines())
    files = {}
    summary = ["NymCode third-party notices", "", "Rust crates in the platform builds and their build dependencies", ""]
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
    files["licenses/toolchain/mingw-COPYING"] = (zig/"lib/libc/mingw/COPYING").read_bytes()
    summary += ["", "The licenses directory includes the source notices and Rust standard library notices.",
                "Linux uses musl. Windows uses the MinGW-w64 ABI. Apple binaries link system libraries.",
                "The external Linux guest is built separately. See docs/RUNNER.md before distributing it.", ""]
    files["THIRD_PARTY_NOTICES.txt"] = "\n".join(summary).encode()
    return files


def pe_imports(data, offset):
    """Read imported DLL names without loading a Windows executable."""
    allowed = {"ntdll.dll", "kernel32.dll", "bcryptprimitives.dll", "ws2_32.dll", "userenv.dll",
               "advapi32.dll", "bcrypt.dll", "crypt32.dll", "shell32.dll"}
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
        require(name in allowed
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
            require((path.startswith("/usr/lib/") and ".." not in path) or path ==
                    "/System/Library/Frameworks/Security.framework/Versions/A/Security",
                    "Unexpected Apple library")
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
            require(page_count is None and length >= 20 and start + length == len(data),
                    "Invalid code signature extent")
            magic, total, entries, kind, rel = struct.unpack_from(">5I", data, start)
            # ld64 can round LC_CODE_SIGNATURE up to 16 bytes. The SuperBlob
            # length excludes those zero bytes. Never treat them as signed data.
            require((magic, entries, kind) == (0xfade0cc0, 1, 0)
                    and rel in (20, 24) and not any(data[start + 20:start + rel])
                    and rel + 40 <= total <= length
                    and length in (total, (total + 15) & ~15)
                    and not any(data[start + total:]), "Unexpected code directory")
            fields = struct.unpack_from(">9I4B", data, start+rel)
            magic, limit, _, flags, hashes, _, specials, pages, extent, size_hash, algo, _, log_page = fields
            require(magic == 0xfade0c02 and flags & 2 and not specials and size_hash == 32 and algo == 2,
                    "Expect a linker-generated ad hoc code directory")
            require(extent == start and rel+limit == total and 40 <= hashes
                    and hashes+pages*size_hash == limit and log_page <= 16,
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


def linux_profile(data, arm):
    """Check the static ELF64 program headers emitted by our Linux release toolchain."""
    require(len(data) >= 64 and data[:7] == b"\x7fELF\x02\x01\x01", "Expected a little-endian ELF64 file")
    kind, machine, version, entry, offset = struct.unpack_from("<HHIQQ", data, 16)
    require(machine == (183 if arm else 62), "Wrong ELF architecture")
    size, width, count = struct.unpack_from("<HHH", data, 52)
    require(kind in (2, 3) and version == 1 and size == 64 and width == 56 and 0 < count < 0xffff
            and offset >= size and offset + width * count <= len(data), "Invalid Linux program headers")
    # Check virtual pages at the largest supported page size for this target.
    # File offsets can legitimately share a page in two different mappings.
    page = 65536 if arm else 4096
    end = 0
    entry_loaded = False
    stacks = []
    for i in range(count):
        tag, flags, pos, address, _, filesz, memsz, align = struct.unpack_from("<IIQQQQQQ", data, offset+i*width)
        require(tag != 3, "Linux build unexpectedly needs a dynamic loader")
        if tag == 0x6474e551:  # PT_GNU_STACK
            stacks.append(flags)
        if tag != 1:  # PT_LOAD
            continue
        require(0 < memsz and filesz <= memsz and pos + filesz <= len(data) and address + memsz <= 2**64,
                "Incomplete Linux load segment")
        require(align >= page and not (align & (align-1)) and address % align == pos % align,
                "Inconsistent Linux load alignment")
        require(flags in (4, 5, 6), "Unexpected Linux segment permissions")
        require(address // page >= end, "Overlapping Linux load pages")
        end = (address + memsz + page-1) // page
        if flags == 5 and address <= entry < address + filesz:
            entry_loaded = True
    require(entry_loaded, "Missing file-backed Linux entry point")
    require(stacks == [6], "Expected one non-executable Linux stack")
    return dict(elf_interpreter=None)


def inspect_native(label, data):
    arm = label.endswith("arm64")
    if label.startswith("linux"):
        return linux_profile(data, arm)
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
    return path.endswith(("/nymcode", "/bh", ".exe", ".sh")) or path in ("nymcode", "bh")


def make_archive(out, label, files, epoch, windows=False):
    prefix = label+"/"
    if windows:
        path = out/(label+".zip")
        # A ZipInfo carries its own settings. Pass the level to writestr as
        # well, so large evidence files in source downloads compress fully.
        with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for name, data in sorted(files.items()):
                entry = zipfile.ZipInfo(prefix+name, time.gmtime(epoch)[:6])
                entry.create_system = 3
                entry.external_attr = (0o100755 if executable(name) else 0o100644) << 16
                z.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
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


def frozen_source():
    """Read only tracked blobs. No build cache, state, credentials or local Git directory."""
    result = {}
    archive = subprocess.check_output(["git", "archive", "--format=tar", "HEAD"], cwd=ROOT)
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as t:
        for item in t:
            if item.isdir():
                continue
            require(item.isreg() and re.fullmatch(r"[a-zA-Z0-9_./-]+", item.name)
                    and not item.name.startswith("/") and ".." not in Path(item.name).parts
                    and item.name not in result, "Unsupported source archive entry")
            result[item.name] = t.extractfile(item).read()
    return result


def _bound(domain, parts):
    digest = hashlib.sha256()
    for item in [domain, *parts]:
        digest.update(len(item).to_bytes(8, "little"))
        digest.update(item)
    return digest.hexdigest()


def checker_input(name):
    return name.startswith(("src/", "crates/")) or name in (
        "Cargo.toml", "Cargo.lock", "build.rs", "guest/suite.py", "guest/suite.mjs",
        "tests/fixtures/lanes/acceptance.json", "tests/fixtures/lanes/graph.py",
        "tests/fixtures/lanes/correct.patch",
    )


def source_fingerprint(source):
    """Independently enumerate checker inputs in the order required by build.rs."""
    names = sorted(k for k in source if checker_input(k))
    require(re.findall(r'^\s*"([a-zA-Z0-9_./-]+)",$',source["build.rs"].decode(),re.M) == names,
            "Checker fingerprint omits or reorders a tracked input")
    return _bound(b"bolt.checker.sources/1", [part for k in names for part in (k.encode(), source[k])])


def check_binary_source(data, identity):
    # Detect accidentally reused Cargo artifacts before a smoke test or IR capture.
    # This string is a consistency check. It cannot attest to a binary's authorship.
    require(re.fullmatch(r"[0-9a-f]{64}", identity) and identity.encode("ascii") in data,
            "Unexpected checker source identity in binary. Rebuild in a fresh target directory.")


def check_fingerprint(source, image_id, checkpoint):
    """Derive the expected receipt identity from source, guest and policy."""
    identity = source_fingerprint(source)
    profile = b"linux-amd64/qemu-checkpoint/1" if checkpoint else b"linux-amd64/qemu-project/1"
    policy, = re.findall(rb'const POLICY: &str = "([^"]+)";', source["src/contract.rs"])
    return identity, _bound(b"bolt.checker/2", [policy,profile,image_id.encode("ascii"),identity.encode("ascii")])


def controller_identity(source, builds, checkpoint):
    """Check the guest pin and each native binary against the selected source bytes."""
    profile = b"CHECKPOINT_IMAGE" if checkpoint else b"COLD_IMAGE"
    image, = re.findall(rb'const '+profile+rb': &str =\s*"(sha256:[a-f0-9]{64})";', source["src/guest.rs"])
    require(image in builds["linux-x86_64"], "Controller missing the selected guest pin")
    identity, checker = check_fingerprint(source, image.decode("ascii"), checkpoint)
    for data in builds.values():
        check_binary_source(data, identity)
    return image.decode("ascii"), identity, checker


def package_version(source):
    """Read the controller version independently of a bundle's title or BUILD.json."""
    package = tomllib.loads(source["Cargo.toml"].decode())["package"]
    locked = tomllib.loads(source["Cargo.lock"].decode())["package"]
    versions = [row["version"] for row in locked if row["name"] == package["name"]]
    require(package["name"] in ("nymcode", "bolt-harness") and versions == [package["version"]],
            "Controller manifest and lockfile must identify the same NymCode version")
    return package["version"]


def platform_dir(version, checkpoint):
    """Use only the committed release's own records for preview packaging."""
    require(re.fullmatch(r"[0-9a-z.-]+", version), "Invalid package version")
    if not checkpoint:
        return "evidence/platforms/"
    match = re.fullmatch(r"5\.0\.0-alpha\.([1-9][0-9]*)", version)
    require(match, "No preview evidence layout for this release")
    return f"evidence/alpha{match[1]}/platforms/"


def check_smoke(source, version, checkpoint, label, binary_sha):
    report = platform_dir(version, checkpoint) + label + ".txt"
    require(report in source, "Missing portable smoke test for " + label)
    lines = source[report].decode().splitlines()
    # Recorded smoke reports predate the command rename.
    legacy = "BOLT-PORTABLE-PASS" in lines
    command = "bh " if legacy else "nymcode "
    mandatory = [
        "BOLT-PORTABLE-PASS" if legacy else "NYMCODE-PORTABLE-PASS", "Private continuation under fresh grants and checks passed",
        "Grouped 128 KiB read and two citations passed",
    ]
    if checkpoint:
        mandatory.extend([
            "ChatGPT sign-in help and noninteractive denial passed",
            "Four independent literal searches passed", "Focused first decision and two checks passed",
        ])
    modern = re.fullmatch(r"5\.0\.0-alpha\.([1-9][0-9]*)", version)
    if modern and int(modern[1]) >= 7:
        if int(modern[1]) >= 8:
            mandatory.extend(["Direct extension invocation under read-only selection passed",
                              "Project session navigation and latest checkpoint passed"])
        kind = "native" if label == "linux-x86_64" else "compatibility only"
        expected = [f"Profile  {label}  {kind}", f"Executable SHA-256  {binary_sha}",
                    "Smoke SHA-256  " + sha(source["scripts/smoke.sh"])]
        if kind == "compatibility only":
            from compat import IMAGES
            require(label in IMAGES, "No compatibility fixture for " + label)
            expected.append("Carrier  " + IMAGES[label])
        fields = ("Profile  ", "Executable SHA-256  ", "Smoke SHA-256  ", "Carrier  ")
        require(lines[:len(expected)] == expected and not any(line.startswith(fields) for line in lines[len(expected):]),
                "Smoke profile, executable, driver or carrier mismatch for " + label)
        reason = "on unsupported platform" if label.startswith("windows-") else "without launcher descriptor"
        require([line for line in lines if line.startswith("MCP preflight ")] == ["MCP preflight blocked " + reason],
                "Wrong or missing MCP preflight outcome for " + label)
        mandatory.extend(["Skill selection and private preview passed",
                          "Code Mode, extension lookup and two citations passed",
                          "Grouped search and exact private repair passed",
                          "Independent recheck of retained revision passed",
                          "Guarded export and inverse readback passed",
                          "Preselected searches and identical private patch passed",
                          "Filtered name listing and ordered line ranges passed",
                          "Pinned 1 MiB search and withheld stale preview passed",
                          "Private deletion and independent patch replay passed"])
    else:
        require(binary_sha in lines or "Executable SHA-256  " + binary_sha in lines,
                "Wrong portable smoke test executable for " + label)
    require([line for line in lines if line.startswith(("nymcode ", "bh "))] == [command + version] and
            all(lines.count(marker) == 1 for marker in mandatory),
            "Incomplete or mixed portable smoke test for " + label)


def checked_builds(capture, source, version, checkpoint):
    evidence = platform_dir(version, checkpoint)
    revision = (capture/"revision").read_text().strip()
    require(re.fullmatch("[0-9a-f]{40}", revision), "Invalid build revision")
    expected = {k: data for k, data in source.items() if k in {"Cargo.toml", "Cargo.lock", "build.rs"}
                or k.startswith(("src/", "crates/", "guest/", "examples/", "tests/fixtures/lanes/"))}
    staged = {p.relative_to(capture/"src").as_posix(): p.read_bytes()
              for p in (capture/"src").rglob("*") if p.is_file() and not p.is_symlink()}
    require(expected == staged, "Build sources differ from the packaged code")
    builds = (capture/"builds.jsonl").read_bytes()
    require(builds == source[evidence+"builds.jsonl"], "Build evidence mismatch")
    header, *logs = map(json.loads, builds.splitlines())
    require(header["schema"] == "bolt.build/1" and header["revision"] == revision and
            header.get("checkpoint", False) is checkpoint, "Wrong build ID or profile")
    require(len(logs) == len(TARGETS), "Incomplete platform capture")
    if any("llvm_ir" in row for row in logs):
        # The CLI carries every release manifest used during independent
        # readback. Check them before spending time compressing the archives.
        from package_ir import check_records
        check_records(source, evidence, header, logs)
    binaries = {}
    for row in logs:
        label = row["label"]
        target = TARGETS[label]
        command = "bh" if tomllib.loads(source["Cargo.toml"].decode())["package"]["name"] == "bolt-harness" else "nymcode"
        data = (capture/"bin"/target/(command + ".exe" if "windows" in target else command)).read_bytes()
        require(label not in binaries and row["target"] == target and row["sha256"] == sha(data)
                and row["bytes"] == len(data) and row["exit"] == 0 and row["image_override"] is None,
                "Unexpected build output for "+label)
        for key, value in inspect_native(label, data).items():
            require(row[key] == value, "Binary metadata mismatch for "+label)
        if not label.startswith("macos"):
            check_smoke(source, version, checkpoint, label, row["sha256"])
        binaries[label] = data
    return revision, binaries


def stream_digest(stream):
    h = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        h.update(chunk)
    return h.hexdigest()


def check_guest(image, expected_id):
    """Check the private Docker save archive without starting it or unpacking layers."""
    entries, small = {}, {}
    with tarfile.open(image, "r|gz") as t:
        for item in t:
            if item.isdir():
                continue
            require(item.isreg() and item.name not in entries and
                    (item.name in {"manifest.json", "index.json", "oci-layout", "repositories"} or
                     re.fullmatch("blobs/sha256/[0-9a-f]{64}", item.name)),
                    "Unexpected guest archive entry")
            reader = t.extractfile(item)
            if item.size <= 256 * 1024:
                small[item.name] = reader.read()
                entries[item.name] = sha(small[item.name])
            else:
                entries[item.name] = stream_digest(reader)
            if item.name.startswith("blobs/"):
                require(entries[item.name] == item.name.split("/")[-1], "Invalid guest blob digest")
    row, = json.loads(small["manifest.json"])
    cfg = json.loads(small[row["Config"]])
    image_id = "sha256:"+entries[row["Config"]]
    require(expected_id == image_id and not row["RepoTags"] and
            cfg["architecture"] == "amd64" and cfg["os"] == "linux" and
            cfg["config"]["User"] == "65534:65534" and cfg["config"]["Entrypoint"] == ["/vm/boot"],
            "Guest identity mismatch")
    layers = ["sha256:"+entries[p] for p in row["Layers"]]
    require(layers == cfg["rootfs"]["diff_ids"], "Guest layers mismatch")
    return image_id


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", required=True, type=Path, help="Complete build_matrix.py capture")
    parser.add_argument("--zig", required=True, type=Path, help="Zig distribution with license files")
    parser.add_argument("--out", type=Path, default=ROOT/"dist", help="New output directory")
    parser.add_argument("--guest", type=Path, help="Optional untagged docker save archive, gzip format")
    parser.add_argument("--checkpoint", action="store_true", help="Verify the separately pinned checkpoint preview")
    args = parser.parse_args()
    require(not command("git", "status", "--porcelain", "--untracked-files=no"),
            "Commit the intended source, tests and release evidence before packaging")
    source = frozen_source()
    version = package_version(source)
    evidence = platform_dir(version, args.checkpoint)
    revision, builds = checked_builds(args.capture, source, version, args.checkpoint)
    image_id, identity, checker = controller_identity(source, builds, args.checkpoint)
    title = f"NymCode-{version}" + ("-preview" if args.checkpoint else "")
    epoch = int(command("git", "log", "-1", "--format=%ct"))
    items = {k: v for k, v in builds.items() if not k.startswith("macos")}
    items["macos-universal"] = universal(builds)
    metadata = {
        "schema": "bolt.distribution/1", "version": version, "build_revision": revision,
        "source_revision": command("git", "rev-parse", "HEAD"),
        "executables": {k: {"sha256": sha(v), "bytes": len(v)} for k, v in items.items()},
        "platform_evidence": evidence,
        "checkpoint": args.checkpoint, "checker": checker, "checker_source": identity,
        "signing": "Developer build. No publisher signing or notarization.",
    }
    if args.guest:
        metadata["guest_image"] = check_guest(args.guest, image_id)
    common = {**source, **notices(args.zig),
              "BUILD.json": (json.dumps(metadata, sort_keys=True, indent=2)+"\n").encode()}
    out = args.out
    out.mkdir(mode=0o700, exist_ok=False, parents=True)
    artifacts = [make_archive(out, title+"-source", common, epoch, True)]
    all_files = dict(common)
    for profile, data in items.items():
        windows = profile.startswith("windows")
        name = "nymcode.exe" if windows else "nymcode"
        all_files[f"bin/{profile}/{name}"] = data
        artifacts.append(make_archive(out, f"{title}-{profile}", {**common, name: data}, epoch, windows))
    artifacts.append(make_archive(out, title+"-all", all_files, epoch, True))
    if args.guest:
        guest = out/(title+"-linux-guest.tar.gz")
        shutil.copyfile(args.guest, guest)
        require(check_guest(guest, image_id) == metadata["guest_image"], "Guest copy failed")
        artifacts.append(guest)
        print(guest.name, guest.stat().st_size, flush=True)
    with (out/SUMS).open("x", encoding="ascii", newline="\n") as sums:
        for path in sorted(artifacts):
            with path.open("rb") as stream:
                sums.write(f"{stream_digest(stream)}  {path.name}\n")
    print(f"Validated {len(artifacts)} archives against build {revision}", flush=True)


if __name__ == "__main__":
    main()
