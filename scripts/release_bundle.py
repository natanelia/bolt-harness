"""Bind a checkpoint preview to its exact source, platform records and distribution without running it."""
from dataclasses import dataclass
import gzip
import io
import json
import os
from pathlib import Path
import re
import stat
import zipfile

import audit_platforms as platform
import audit_platforms8
import check_alpha9
import check_package_examples as examples
from check_cross_journal import unique
import package
import package_ir
from package import TARGETS, checksums, require, sha
import verify_release

LINUX = "linux-x86_64"
MIB = 1 << 20
SIGNING = "Developer build. No publisher signing or notarization."
read = platform.read


def parse(data):
    return json.loads(data, object_pairs_hook=unique, parse_constant=lambda _: require(False, "Invalid JSON"))


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def exact(got, expected, context):
    require(encode(got) == encode(expected), "Inconsistent " + context)


def snapshot(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode), "Expected a regular file for " + path.name)
    return info.st_dev, info.st_ino, info.st_ctime_ns, info.st_size


def fingerprint(path, limit):
    require(0 < path.lstat().st_size <= limit, "Missing or oversized " + path.name)
    with path.open("rb") as file:
        return package.stream_digest(file)


def current_inputs(root, version):
    files = platform.current_inputs(root)
    files["scripts/smoke.sh"] = read(root / "scripts/smoke.sh")
    for folder in ("guest", "examples", "tests/fixtures/lanes"):
        for path in (root / folder).rglob("*"):
            if path.is_file() and "__pycache__" not in path.parts:
                files[path.relative_to(root).as_posix()] = read(path)
    require(package.package_version(files) == version, "Requires the matching controller source tree")
    return files


def decode_inputs(raw):
    # Bound expansion before parsing a saved source capture. Use only data
    # from the trusted source tree when reconstructing the checker.
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as reader:
        payload = reader.read(8 * MIB + 1)
    require(len(payload) <= 8 * MIB, "Oversized source capture")
    return parse(payload)


def check_inputs(raw, revision, files):
    saved = decode_inputs(raw)
    require(set(saved) == {"controller", "source"} and saved["controller"] == revision
            and {name: body.encode() for name, body in saved["source"].items()} == files,
            "Archived controller, smoke driver or fixture changed")


@dataclass(frozen=True)
class Records:
    path: Path
    header: dict
    rows: dict
    files: dict
    image: str
    identity: str
    checker: str
    inputs_sha256: str | None
    version: str

    @property
    def platforms(self):
        return package.platform_dir(self.version, True)

    @property
    def series(self):
        return self.platforms.removesuffix("platforms/")

    @property
    def title(self):
        return f"Bolt-{self.version}-preview"

    @property
    def builds(self):
        return self.path / "platforms/builds.jsonl"

    @property
    def linux(self):
        row = self.rows[LINUX]
        return dict(sha256=row["sha256"], bytes=row["bytes"])

    def summary(self):
        targets = {label: check_alpha9.target(row, self.files.get(self.platforms + label + ".txt"))
                   for label, row in self.rows.items()}
        digests = {name: sha(data) for name, data in self.files.items()}
        return dict(revision=self.header["revision"], checker=self.checker, checker_source=self.identity,
                    guest_pin=self.image, tools=self.header["tools"], targets=targets,
                    builds_sha256=digests[self.platforms + "builds.jsonl"], records_sha256=sha(encode(digests)))


def build_records(path, files, version, inputs=None):
    """Use the caller's trusted source. Never select trust inputs via a candidate manifest."""
    require(package.package_version(files) == version, "Wrong release inputs")
    platforms = package.platform_dir(version, True)
    files = files.copy()
    trace = read(path / "platforms/builds.jsonl")
    header, *rows = [json.loads(line, object_pairs_hook=platform.unique) for line in trace.splitlines()]
    require(set(header) <= {"schema", "revision", "tools", "checkpoint", "host_tools"}
            and header["schema"] == "bolt.build/1" and header["checkpoint"] is True
            and re.fullmatch("[0-9a-f]{40}", header["revision"]) and header["tools"] == platform.TOOLS
            and ("host_tools" not in header or header["host_tools"] == "private-per-capture")
            and [r["label"] for r in rows] == list(TARGETS), "Wrong release toolchain, profile or platform set")
    archive = inputs or path / "inputs.json.gz"
    pin = None
    if inputs is not None or os.path.lexists(archive):
        raw = read(archive, 2 * MIB)
        check_inputs(raw, header["revision"], files)
        pin = sha(raw)
    image, = re.findall(rb'const CHECKPOINT_IMAGE: &str =\s*"(sha256:[a-f0-9]{64})";', files["src/guest.rs"])
    identity, checker = package.check_fingerprint(files, image.decode(), True)
    files[platforms + "builds.jsonl"] = trace
    builds = {row["label"]: row for row in rows}
    smoke = {label for label in TARGETS if not label.startswith("macos")}
    require({p.stem for p in (path / "ir").glob("*.json")} == builds.keys()
            and {p.stem for p in (path / "platforms").glob("*.txt")} == smoke, "Unexpected IR or smoke inventory")
    which = {"linux": {"elf_interpreter"}, "windows": {"libraries"},
             "macos": {"minimum_macos", "ad_hoc_pages_verified", "libraries"}}
    base = {"bytes", "elapsed_us", "exit", "image_override", "label", "llvm_ir", "sha256", "target"}
    for label, row in builds.items():
        platform.check_row(row)
        require(set(row) == base | which[label.split("-")[0]], "Unexpected platform fields for " + label)
        ir = read(path / "ir" / (label + ".json"))
        json.loads(ir, object_pairs_hook=platform.unique)
        files[platforms.removesuffix("platforms/") + "ir/" + label + ".json"] = ir
        if label in smoke:
            files[platforms + label + ".txt"] = read(path / "platforms" / (label + ".txt"))
    package_ir.check_records(files, platforms, header, rows)
    for key in ("sha256", "controller_sha256"):
        require(len({r["llvm_ir"][key] for r in rows}) == len(TARGETS), "Duplicate IR identity")
    require(len({r["sha256"] for r in rows}) == len(TARGETS), "Duplicate executable identity")
    audit_platforms8.smoke(files, builds, version)
    require(re.search(rb"^Linux \S+ x86_64$", files[platforms + LINUX + ".txt"], re.M),
            "Missing native Linux kernel record")
    return Records(path, header, builds, files, image.decode(), identity, checker, pin, version)


def native(release, label, body):
    row = release.rows[label]
    require(len(body) == row["bytes"] and sha(body) == row["sha256"], "Different binary for " + label)
    for key, value in package.inspect_native(label, body).items():
        exact(row[key], value, "native metadata for " + label)
    package.check_binary_source(body, release.identity)
    require(release.image.encode() in body, "Different guest pin for " + label)
    return verify_release.check_provider(label, body)


def executable_meta(body):
    return dict(bytes=len(body), sha256=sha(body))


def capture_check(release, capture):
    revision, binaries = package.checked_builds(capture, release.files, release.version, True)
    require(revision == release.header["revision"], "Different combined capture")
    for name, data in binaries.items():
        native(release, name, data)
    return executable_meta(package.universal(binaries))


def check_metadata(raw, release, mac=None):
    meta = parse(raw)
    require(re.fullmatch("[0-9a-f]{40}", meta["source_revision"]), "Invalid source revision")
    targets = {label: dict(bytes=row["bytes"], sha256=row["sha256"])
               for label, row in release.rows.items() if not label.startswith("macos")}
    universal = meta["executables"]["macos-universal"]
    # package.universal aligns each unchanged slice to 16 KiB.
    page = 1 << 14
    second = (release.rows["macos-x86_64"]["bytes"] + 2 * page - 1) // page * page
    require(type(universal["bytes"]) is int and universal["bytes"] == second + release.rows["macos-arm64"]["bytes"]
            and re.fullmatch(r"[a-f0-9]{64}", universal["sha256"]), "Invalid universal manifest")
    targets["macos-universal"] = mac or dict(bytes=universal["bytes"], sha256=universal["sha256"])
    expected = dict(schema="bolt.distribution/1", version=release.version, build_revision=release.header["revision"],
                    source_revision=meta["source_revision"], executables=targets, platform_evidence=release.platforms,
                    checkpoint=True, checker=release.checker, checker_source=release.identity, signing=SIGNING)
    if "guest_image" in meta:
        expected["guest_image"] = release.image
    exact(meta, expected, "unsigned preview metadata")
    return meta


@dataclass
class Distribution:
    meta: dict
    common: dict
    archives: dict
    markers: dict


class Entries(dict):
    # Adapter for the existing universal-slice reader. Reuse the same checked
    # bytes that the package inventory already decompressed.
    read = dict.__getitem__


def distribution(release, folder, mac=None):
    sums = checksums(folder / "SHA256SUMS")
    common, meta, markers, hashes = None, None, {}, {}
    names = {label: release.title + "-" + label + examples.suffix(label) for label in examples.PACKAGES}
    before = {name: snapshot(folder / name) for name in names.values()}
    for label, name in names.items():
        blob = read(folder / name, 64 * MIB)
        require(sha(blob) == sums.get(name), "Missing or different package checksum for " + label)
        hashes[name] = sums[name]
        shared, selected = examples.inventory(blob, release.title, label)
        del blob
        if common is None:
            common = shared
            meta = check_metadata(selected["BUILD.json"], release, mac)
            require(all(common.get(k) == sha(data) for k, data in release.files.items()),
                    "Packaged source, platform records or smoke fixtures differ")
            if release.series + "inputs.json.gz" in common:
                require(common[release.series + "inputs.json.gz"] == release.inputs_sha256, "Different bundled inputs")
        require(shared == common, "Shared files differ in " + label)
        if label == "all":
            bodies = verify_release.executables(Entries(selected), "", meta, "bh" if release.title.startswith("Bolt-") else "nymcode")
            markers = {key: native(release, key, body) for key, body in bodies.items()}
            del bodies
        del selected
    guest = release.title + "-linux-guest.tar.gz"
    if "guest_image" in meta:
        archive = folder / guest
        before[guest] = snapshot(archive)
        hashes[guest] = fingerprint(archive, 512 * MIB)
        require(sums.get(guest) == hashes[guest], "Missing or different guest archive checksum")
        package.check_guest(archive, release.image)
    else:
        require(guest not in sums and not os.path.lexists(folder / guest), "Undeclared Linux guest")
    require(not any(name.startswith(release.title + "-") and name not in hashes
                    and name != release.title + "-all-llvm-ir.zip" for name in sums), "Unexpected preview checksum entry")
    require(sums == checksums(folder / "SHA256SUMS")
            and all(snapshot(folder / name) == stamp for name, stamp in before.items()),
            "Distribution changed during inspection")
    return Distribution(meta, common, hashes, markers)


def llvm_target(release, label, markers):
    row = release.rows[label]
    raw = release.files[release.series + "ir/" + label + ".json"]
    modules = package_ir.check_manifest(release.header, row, raw)
    indexes = package_ir.local_indexes(modules, package_ir.CORE_MANIFEST in release.files or "crates/bolt-core/Cargo.toml" in release.files)
    counts = {k: modules[k]["definitions"] for k in indexes}
    expected = dict(modules=len(modules), indexed=sum(counts.values()), indexes=counts,
                    provider_markers=markers, binary_sha256=row["sha256"],
                    primary_sha256=modules["bh.ll"]["sha256"], verified=True,
                    ir_bytes=sum(item["bytes"] for item in modules.values()))
    return expected, modules, indexes


def readback_check(release, dist, llvm, report):
    """Bind an existing LLVMVerifyModule readback. Never load LLVM or parse IR here."""
    before = snapshot(llvm)
    ir_sha = fingerprint(llvm, 2 * 1024 * MIB)
    require(checksums(llvm.parent / "SHA256SUMS").get(llvm.name) == ir_sha, "LLVM ZIP checksum mismatch")
    targets = {}
    with zipfile.ZipFile(llvm) as bundle:
        require(len(bundle.namelist()) == len(set(bundle.namelist()))
                and all(info.orig_filename == info.filename and info.external_attr >> 16 == 0o100644
                        and info.compress_type == zipfile.ZIP_DEFLATED and not info.flag_bits & 1
                        for info in bundle.infolist()), "Duplicate or unexpected LLVM entry")
        expected = {"README.txt", "builds.jsonl"}
        require(bundle.getinfo("README.txt").file_size > 0, "Missing LLVM overview")

        def same(name, data):
            require(bundle.getinfo(name).file_size == len(data) and bundle.read(name) == data,
                    "Different LLVM record for " + name)

        same("builds.jsonl", release.files[release.platforms + "builds.jsonl"])
        for label in TARGETS:
            target, modules, indexes = llvm_target(release, label, dist.markers[label])
            targets[label] = target
            prefix = label + "/"
            same(prefix + "IR.json", release.files[release.series + "ir/" + label + ".json"])
            expected.add(prefix + "IR.json")
            for filename, row in modules.items():
                require(bundle.getinfo(prefix + filename).file_size == row["bytes"], "Wrong LLVM module length")
                expected.add(prefix + filename)
            for index in indexes.values():
                require(bundle.getinfo(prefix + index).file_size > 0, "Empty LLVM index")
                expected.add(prefix + index)
        for name in dist.common:
            if name == "THIRD_PARTY_NOTICES.txt" or name.startswith("licenses/"):
                require(bundle.getinfo(name).file_size <= 32 * MIB
                        and sha(bundle.read(name)) == dist.common[name], "Different LLVM notices")
                expected.add(name)
        require(set(bundle.namelist()) == expected, "Wrong LLVM member inventory")
    cli_sha = dist.archives[release.title + "-all.zip"]
    wanted = dict(schema="bolt.llvm.readback/1", build=release.header["revision"], source=dist.meta["source_revision"],
                  version=release.version, checker=release.checker, checker_source=release.identity,
                  ir_zip_sha256=ir_sha, cli_zip_sha256=cli_sha, verifier="LLVMVerifyModule",
                  compiler=release.header["tools"]["compiler"], llvm=platform.LLVM, targets=targets,
                  total_modules=sum(t["modules"] for t in targets.values()),
                  total_ir_bytes=sum(t["ir_bytes"] for t in targets.values()),
                  total_indexed=sum(t["indexed"] for t in targets.values()))
    raw = read(report)
    require(snapshot(llvm) == before, "LLVM ZIP changed during inspection")
    exact(parse(raw), wanted, "paired LLVM readback")
    return dict(report_sha256=sha(raw), ir_zip_sha256=ir_sha, cli_zip_sha256=cli_sha,
                modules=wanted["total_modules"], indexed=wanted["total_indexed"], ir_bytes=wanted["total_ir_bytes"],
                verifier_rerun=False)
