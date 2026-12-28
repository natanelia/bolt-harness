#!/usr/bin/env python3
"""Check alpha.10 release artifacts and selected evidence offline. Never execute a package."""
import argparse
from dataclasses import dataclass
import gzip
import io
import json
import os
from pathlib import Path
import re
import stat
import struct
import tarfile
import zipfile
import zlib

import archived10
import audit_platforms as platform
import audit_platforms8
import check_alpha9
import check_package_examples as examples
import check_upgrade10 as upgrade
import package
import package_ir
from package import ROOT, TARGETS, require, sha
from package_site import checksums
import verify_release

VERSION = upgrade.CURRENT
TITLE = f"Bolt-{VERSION}-preview"
PLATFORMS = package.platform_dir(VERSION, True)
SERIES = PLATFORMS.removesuffix("platforms/")
LAB = ROOT / SERIES
LINUX = "linux-x86_64"
MIB = 1 << 20
SIGNING = "Developer build. No publisher signing or notarization."
EVIDENCE = ("upgrade", "host", "cli", "residency", "churn", "soak", "typing", "welcome", "continuous", "flood",
            "sandbox", "absence", "permissions", "recovery", "checkout", "witness", "prefix")
CHECKS = ("inputs", "binary", "capture", "build", "dist", "guest", "llvm", *EVIDENCE)
read = platform.read
parse = upgrade.parse
encode = upgrade.canonical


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


ARCHIVE = "4cfc3ebec129336b1365b6017d467c30dc2ad2442011c84cac57c2c6c1defc04"
ARCHIVED_CONTROLLER = "d893691cdd8aa414b46f7cd577969747e1479185"


def historical_inputs():
    # Never derive historical trust from a caller-supplied records directory.
    # This is the compressed controller transcript from the release checkout.
    raw = read(LAB / "inputs.json.gz", 2 * MIB)
    require(sha(raw) == ARCHIVE, "Changed alpha.10 input archive")
    saved = decode_inputs(raw)
    require(set(saved) == {"source", "controller"} and saved["controller"] == ARCHIVED_CONTROLLER,
            "Unexpected historical controller")
    files = {name: body.encode() for name, body in saved["source"].items()}
    require(package.package_version(files) == VERSION, "Wrong archived controller release")
    return files


def input_files():
    if platform.version_at(ROOT) != VERSION:
        return historical_inputs()
    files = platform.current_inputs(ROOT)
    files["scripts/smoke.sh"] = read(ROOT / "scripts/smoke.sh")
    for folder in ("guest", "examples", "tests/fixtures/lanes"):
        for path in (ROOT / folder).rglob("*"):
            if path.is_file() and "__pycache__" not in path.parts:
                files[path.relative_to(ROOT).as_posix()] = read(path)
    require(package.package_version(files) == VERSION, "Requires the matching alpha.10 source tree")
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

    @property
    def builds(self):
        return self.path / "platforms/builds.jsonl"

    @property
    def linux(self):
        row = self.rows[LINUX]
        return dict(sha256=row["sha256"], bytes=row["bytes"])

    def summary(self):
        targets = {label: check_alpha9.target(row, self.files.get(PLATFORMS + label + ".txt"))
                   for label, row in self.rows.items()}
        digests = {name: sha(data) for name, data in self.files.items()}
        return dict(revision=self.header["revision"], checker=self.checker, checker_source=self.identity,
                    guest_pin=self.image, tools=self.header["tools"], targets=targets,
                    builds_sha256=digests[PLATFORMS + "builds.jsonl"], records_sha256=sha(encode(digests)))


def records(path, inputs=None):
    files = input_files()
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
    files[PLATFORMS + "builds.jsonl"] = trace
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
        files[SERIES + "ir/" + label + ".json"] = ir
        if label in smoke:
            files[PLATFORMS + label + ".txt"] = read(path / "platforms" / (label + ".txt"))
    package_ir.check_records(files, PLATFORMS, header, rows)
    for key in ("sha256", "controller_sha256"):
        require(len({r["llvm_ir"][key] for r in rows}) == len(TARGETS), "Duplicate IR identity")
    require(len({r["sha256"] for r in rows}) == len(TARGETS), "Duplicate executable identity")
    audit_platforms8.smoke(files, builds, VERSION)
    require(re.search(rb"^Linux \S+ x86_64$", files[PLATFORMS + LINUX + ".txt"], re.M),
            "Missing native Linux kernel record")
    return Records(path, header, builds, files, image.decode(), identity, checker, pin)


def receipt_inputs(binary):
    """Recheck the original platform and source, even for a copied result."""
    original = records(LAB, LAB / "inputs.json.gz")
    require(binary == original.linux["sha256"] == archived10.LINUX
            and original.header["revision"] == ARCHIVED_CONTROLLER and original.inputs_sha256 == ARCHIVE,
            "Unexpected alpha.10 Linux executable or source")
    return original.files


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
    revision, binaries = package.checked_builds(capture, release.files, VERSION, True)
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
            and upgrade.HEX.fullmatch(universal["sha256"]), "Invalid universal manifest")
    targets["macos-universal"] = mac or dict(bytes=universal["bytes"], sha256=universal["sha256"])
    expected = dict(schema="bolt.distribution/1", version=VERSION, build_revision=release.header["revision"],
                    source_revision=meta["source_revision"], executables=targets, platform_evidence=PLATFORMS,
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
    names = {label: TITLE + "-" + label + examples.suffix(label) for label in examples.PACKAGES}
    before = {name: snapshot(folder / name) for name in names.values()}
    for label, name in names.items():
        blob = read(folder / name, 64 * MIB)
        require(sha(blob) == sums.get(name), "Missing or different package checksum for " + label)
        hashes[name] = sums[name]
        shared, selected = examples.inventory(blob, TITLE, label)
        del blob
        if common is None:
            common = shared
            meta = check_metadata(selected["BUILD.json"], release, mac)
            require(all(common.get(k) == sha(data) for k, data in release.files.items()),
                    "Packaged source, platform records or smoke fixtures differ")
            if SERIES + "inputs.json.gz" in common:
                require(common[SERIES + "inputs.json.gz"] == release.inputs_sha256, "Different bundled inputs")
        require(shared == common, "Shared files differ in " + label)
        if label == "all":
            bodies = verify_release.executables(Entries(selected), "", meta)
            markers = {key: native(release, key, body) for key, body in bodies.items()}
            del bodies
        del selected
    guest = TITLE + "-linux-guest.tar.gz"
    if "guest_image" in meta:
        archive = folder / guest
        before[guest] = snapshot(archive)
        hashes[guest] = fingerprint(archive, 512 * MIB)
        require(sums.get(guest) == hashes[guest], "Missing or different guest archive checksum")
        package.check_guest(archive, release.image)
    else:
        require(guest not in sums and not os.path.lexists(folder / guest), "Undeclared Linux guest")
    require(not any(name.startswith(TITLE + "-") and name not in hashes
                    and name != TITLE + "-all-llvm-ir.zip" for name in sums), "Unexpected preview checksum entry")
    require(sums == checksums(folder / "SHA256SUMS")
            and all(snapshot(folder / name) == stamp for name, stamp in before.items()),
            "Distribution changed during inspection")
    return Distribution(meta, common, hashes, markers)


def llvm_target(release, label, markers):
    row = release.rows[label]
    raw = release.files[SERIES + "ir/" + label + ".json"]
    modules = package_ir.check_manifest(release.header, row, raw)
    indexes = package_ir.local_indexes(modules, package_ir.CORE_MANIFEST in release.files)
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

        same("builds.jsonl", release.files[PLATFORMS + "builds.jsonl"])
        for label in TARGETS:
            target, modules, indexes = llvm_target(release, label, dist.markers[label])
            targets[label] = target
            prefix = label + "/"
            same(prefix + "IR.json", release.files[SERIES + "ir/" + label + ".json"])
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
    cli_sha = dist.archives[TITLE + "-all.zip"]
    wanted = dict(schema="bolt.llvm.readback/1", build=release.header["revision"], source=dist.meta["source_revision"],
                  version=VERSION, checker=release.checker, checker_source=release.identity,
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


def cli_study(release, path):
    """Bind a seven-file capture to the source, build log and checker without BUILD.json."""
    from cli10_report import lab
    result = lab.audit(path, 100)
    require(result["status"] == "complete" and result["rounds"] == 100 and result["study"] == "100-round"
            and result["closest"] and result["checker"] == release.checker, "Incomplete or unrelated CLI study")
    exact(result["binaries"]["bolt"], dict(release.linux, version="bh " + VERSION), "CLI executable")
    receipt = lab.read_record(path / "receipt.json")
    exact(receipt, lab.receipt(path, lab.hashes(path), result), "CLI capture")
    return result, receipt


def cli_check(release, path, dist):
    from cli10_report import lab
    result, receipt = cli_study(release, path)
    files = {lab.filename(k): v for k, v in receipt["files"].items()}
    files.update({"plan.json": receipt["plan"], "receipt.json": sha(lab.cli.encode(receipt))})
    bundled = dist and any(SERIES + "cli/" + name in dist.common for name in files)
    if bundled:
        require(all(dist.common.get(SERIES + "cli/" + k) == v for k, v in files.items()),
                "Packaged CLI records differ")
    return dict(sha256=sha(encode(files)), bundled=bool(bundled), rounds=100, scripted_providers=True,
                commands=sorted(result["quality"]),
                task_arms=sorted(k for k, r in result["quality"].items() if r["read"] and r["edit"]))


def host_check(release, raw):
    from audit_addons import HOST
    kernel, = re.findall(rb"^Linux (\S+) x86_64$", release.files[PLATFORMS + LINUX + ".txt"], re.M)
    wanted = dict(schema="bolt.host-check/1", host="Linux", machine="x86_64", os_release=kernel.decode(),
                  binary_sha256=release.linux["sha256"], bh_version=VERSION, bh_target=LINUX, passed=HOST,
                  scope="local CLI and text contracts only", inference=False, guest=False)
    exact(parse(raw), wanted, "native host check")
    return dict(checks=len(HOST), kernel=kernel.decode(), scope=wanted["scope"])


def recovery_check(release, raw):
    import bench_recovery10 as resume
    require(0 < len(raw) <= 2 * MIB, "Oversized recovery series")
    report = parse(raw)
    checksum = report.pop("sha256")
    require(checksum == resume.digest(report), "Damaged recovery report")
    result = resume.audit(report)
    plan = report["protocol"]
    exact(plan["build"], dict(sha256=release.linux["sha256"], version="bh " + VERSION,
                              revision=release.header["revision"]), "recovery executable")
    return dict(trials=plan["cycles"], sessions=plan["sessions"], turns=plan["turns"],
                p95_below_target=result["p95_below_target"],
                wall_ns={key: value["wall_ns"] for key, value in result["summary"].items()})


def permissions_check(release, raw):
    report = parse(raw)
    changes = report["matrix"]["transitions"]
    require(type(changes) is list and sorted(changes) == sorted(a + b for a in "rysf" for b in "rysf")
            and all(a[-1] == b[0] for a, b in zip(changes, changes[1:])), "Incomplete permission walk")
    expected = dict(schema="bolt.permissions-test/2", binary=release.linux["sha256"],
                    script=sha(read(ROOT / "formal/check_permissions_runtime.py")), inference=False,
                    matrix=dict(transitions=changes, generations=17, requests=55, stable_envelopes=1,
                                cache_reporting="unavailable"), prior_span="expired", late_reply="blocked",
                    child="stopped on downgrade and regrant, exit 6, no retry")
    exact(report, expected, "permission transition checks")
    return dict(transitions=len(changes), stable_envelopes=1, scope="Scripted provider. Cache hits unknown.")


def sandbox_identity(release):
    kernel, = re.findall(rb"^Linux (\S+) x86_64$", release.files[PLATFORMS + LINUX + ".txt"], re.M)
    return dict(host="Linux", machine="x86_64", kernel=kernel.decode(), inference=False,
                binary=release.linux["sha256"], checker=release.checker)


def absence_check(release, raw):
    expected = dict(schema="bolt.sandbox-absence/1", **sandbox_identity(release), guest=False,
                    driver=sha(read(Path(__file__).with_name("check_sandbox_absence.py"))),
                    fixture=sha(read(Path(__file__).with_name("check_sandbox.py"))),
                    absence=dict(operations=["inspect", "run"], exit=2, local_control=True, source_unchanged=True,
                                 draft_retained=True, fallback=False, verified=False, attempts=0,
                                 script_exits=[], recovered=True))
    exact(parse(raw), expected, "missing guest check")
    return dict(exit=2, draft_retained=True, scope="Refused execution without a guest. Local view recovered.")


def sandbox_check(release, raw):
    """Require the supported guest runs as well as the no-execution and private edit cases."""
    cases = [
        ("Test both carried changes", 0, [0]),
        ("Test both", 1, [0]),
        ("Test both script failure", 0, [7]),
        ("Test both JavaScript files", 1, [0, 0]),
    ]
    # changed_files counts a new diff in this receipt. A guest can read a
    # previous draft without claiming that it wrote another private revision.
    runs = [dict(case=name, guest_profile="linux-amd64/qemu-checkpoint/1", image=release.image,
                 private_edits=edits, changed_files=2 * edits, attempts=len(exits),
                 script_exits=exits, verified=False, host_changes=False, exit=5)
            for name, edits, exits in cases]
    expected = dict(schema="bolt.sandbox-check/1", **sandbox_identity(release),
                    driver=sha(read(Path(__file__).with_name("check_sandbox.py"))),
                    tasks=42, synthetic_decisions=113, status_by_exit={"0": 16, "2": 11, "5": 15},
                    guest=True, guest_runs=runs,
                    export=dict(files=2, manifest=True, preview_seal=True, unchanged=True, stale_refused=True))
    exact(parse(raw), expected, "sandboxed guest and export checks")
    return dict(tasks=expected["tasks"], scripted_decisions=expected["synthetic_decisions"],
                guest_runs=sum(row["attempts"] for row in runs), export_files=expected["export"]["files"],
                scope="Cross-folder drafts, offline Python, TypeScript and JavaScript, and explicit export")


def typing_check(release, raw):
    import bench_typing10 as typing
    report = parse(raw)
    checksum = report.pop("checksum")
    require(sha(typing.encode(report).encode()) == checksum, "Typing report checksum mismatch")
    plan = report["plan"]
    require(report["sha256"]["candidate"] == release.linux["sha256"]
            and plan["pairs"] >= 100 and plan["sizes"] == list(typing.SIZES), "Wrong typing plan or candidate")
    for host in (report["before"], report["after"]):
        require(host["arch"] == "x86_64" and host["managed_policy"] is False and host["linux"] and host["cpu"],
                "Unexpected typing host")
    stats = typing.verify(report)
    return dict(pairs_per_size=plan["pairs"], control_sha256=report["sha256"]["control"],
                candidate={size: {k: data["candidate"][k] for k in
                           ("ready_ns", "first_ns", "append_ns", "pss_ready_kib")} for size, data in stats.items()})


class Log:
    """All passes of an existing JSONL auditor read the same bounded, unambiguous bytes."""
    def __init__(self, raw):
        require(raw.endswith(b"\n"), "Torn capture")
        self.raw = raw
        self.warm = {}
        for line in io.BytesIO(raw):
            row = parse(line)
            require(isinstance(row, dict), "Expected a JSON object")
            for field in ("at_ns", "elapsed_ns", "duration_ns", "round", "sessions"):
                require(field not in row or type(row[field]) is int, "Invalid timing or count")
            if row.get("event") == "warm":
                self.warm[row["sessions"]] = row["warm"]
        self.header = parse(raw.partition(b"\n")[0])

    def open(self, mode):
        require(mode == "rb", "Read-only replay")
        return io.BytesIO(self.raw)


def welcome_check(release, path, raw, continuous):
    # The underlying reader also replays historical series. Require the
    # current PTY protocol as well as the exact executable in this report.
    import bench_welcome10 as welcome
    from bench_typing10 import CONTROL_SHA256, distribution
    log = Log(raw)
    h = log.header
    require(h["schema"] == (welcome.CONTINUOUS if continuous else welcome.SCHEMA)
            and h["platform"][2] == "x86_64" and h["cycles"] >= 100
            and h["binaries"] == {"control": CONTROL_SHA256, "trial": release.linux["sha256"]},
            "Wrong welcome binaries or workload")
    samples = welcome.audit(path, require_continuous=continuous)
    key = "elapsed_ns" if continuous else "start_ns"
    candidate = {form: distribution(row[key] for row in samples[form, "trial"]) for form in welcome.FORMS}
    return dict(pairs_per_form=h["cycles"], copies=h["copies"], metric=key, candidate=candidate)


def churn_check(release, raw, paced):
    import check_churn
    log = Log(raw)
    h = log.header
    require(h["binary"] == release.linux["sha256"] and h["machine"] == "x86_64"
            and h["script"] == check_churn.PAGED == sha(read(ROOT / "scripts/bench_churn.py"))
            and all(type(h[k]) is int for k in ("cycles", "interval_ms", "pages", "size_mib"))
            and (h["interval_ms"] > 0) == paced and h["size_mib"] == 4
            and (paced or h["cycles"] >= 100), "Wrong terminal churn build or workload")
    replay = check_churn.audit(log)
    arms = replay["samples"]
    require(replay["complete"] and [r["sessions"] for r in arms] == ([10] if paced else [1, 10]),
            "Incomplete terminal churn capture")
    for r in arms:
        for i, start in enumerate(log.warm[r["sessions"]]):
            require(start["Pss"] + r["pss_growth_kib"][i] > 0 and start["fds"] + r["fds_growth"][i] > 0
                    and start["threads"] + r["threads_growth"][i] > 0, "Impossible final process counter")
        require(max(r["pss_growth_kib"]) < 2048 and max(r["fds_growth"]) <= 0
                and max(r["threads_growth"]) <= 0 and min(r["approx_process_hwm_kib"]) > 0,
                "Investigate quiescent growth before promotion")
    return dict(sessions=[a["sessions"] for a in arms], cycles=h["cycles"], pages_per_read=h["pages"],
                interval_ms=h["interval_ms"], duration_ns=[a["duration_ns"] for a in arms],
                planned_48_hours=h["interval_ms"] * h["cycles"] >= 48 * 60 * 60 * 1000,
                max_final_pss_growth_kib=max(max(a["pss_growth_kib"]) for a in arms),
                max_extra_fds=max(a["max_fd_delta"] for a in arms))


def flood_check(release, raw):
    import bench_flood_chat as pressure
    log = Log(raw)
    head = log.header
    require(head.get("machine") == "x86_64" and head.get("binary") == release.linux["sha256"],
            "Wrong release or platform for output pressure")
    result = pressure.audit(log, profile="full")
    require(result["samples"] == 100 and head["mib"] == 500, "Missing full pressure series")
    return dict(mib_per_trial=head["mib"], frame_bytes=head["controls"]["block"],
                samples=result["samples"], intervals_ns=result["intervals_ns"], flags=result["flags"],
                max_hwm_kib=result["max_hwm_kib"], active_pss_kib=result["active_pss_kib"],
                retained_delta=result["retained_delta"])


def checkout_check(release, path, dist):
    """Bind the repair, model-free replay and the wider acceptance boundary."""
    import check_pricing10 as grading
    from check_pricing_boundaries import CASES
    names = [grading.REPAIR, "pricing/report.json", "pricing/checkout.patch",
             *(f"pricing/{case}.jsonl" for case in CASES)]
    require(not path.is_symlink() and not (path / "offline").is_symlink(), "Linked checkout records")
    files = {name: sha(read(path / name, MIB)) for name in names}
    result = grading.replay(path, release)
    require(all(sha(read(path / name, MIB)) == digest for name, digest in files.items()),
            "Checkout records changed during replay")
    exact([result[k] for k in ("original_alternate", "expanded_alternate", "expanded_repair")],
          [["verified", 4, 4], ["failed", 16, 18], ["verified", 18, 18]], "checkout judgments")
    bundled = dist and any(SERIES + name in dist.common for name in files)
    if bundled:
        require(all(dist.common.get(SERIES + k) == v for k, v in files.items()),
                "Packaged repair and follow-ups differ")
    return dict(sha256=sha(encode(files)), bundled=bool(bundled), scripted=True, **result)


def prefix_check(release, path, dist):
    """Check the paired captures without opening a socket or loading a model."""
    import subprocess
    import sys
    require(not path.is_symlink(), "Linked local prefix directory")
    scripted, paired = path / "scripted.jsonl", path / "paired.jsonl"
    data = {p: read(p, 128 * 1024) for p in (scripted, paired)}
    header = parse(data[paired].partition(b"\n")[0])
    cfg = header.get("config") if isinstance(header, dict) else None
    require(isinstance(cfg, dict) and cfg.get("binary") == release.linux["sha256"]
            and cfg.get("scripted") == sha(data[scripted]), "Wrong controller or preflight for the local prefix trial")
    # The prefix replay uses its own import path and checks the identities of
    # the recorder, peer, protocol, route, model and controller. Never load code
    # from the supplied observation directory.
    script = ROOT / "experiments/local/permission-prefix/prefix.py"
    try:
        replay = subprocess.run([sys.executable, "-ISB", script, "--audit", paired.resolve(),
                                 "--scripted", scripted.resolve()], timeout=20, stdin=subprocess.DEVNULL,
                                capture_output=True, cwd=ROOT)
    except subprocess.TimeoutExpired:
        raise ValueError("Local prefix replay timed out") from None
    require(replay.returncode == 0 and len(replay.stdout) < 8192, "Incomplete local prefix replay")
    summary = parse(replay.stdout)
    exact([summary[k] for k in ("form", "questions", "pairs", "decoder_calls", "stable_envelopes", "scopes")],
          ["paired", 18, 16, 72, 1, 2], "permission coverage")
    samples = summary["breakdown"]
    exact([samples[k]["requests"] for k in ("changed", "reselected", "within_task", "initial", "after_forget")],
          [12, 4, 18, 1, 1], "permission transition types")
    for boundary in ("initial", "after_forget"):
        require(samples[boundary]["cached_input_tokens"] == 0, "Reused prompt at a cold boundary")
    require(all(read(p, 128 * 1024) == raw for p, raw in data.items()), "Local prefix captures changed")
    files = {SERIES + "prefix/" + p.name: sha(raw) for p, raw in data.items()}
    bundled = dist and any(k in dist.common for k in files)
    if bundled:
        require(all(dist.common.get(k) == v for k, v in files.items())
                and dist.common.get("integrations/local/peer.py") == cfg["peer"]
                and all(dist.common.get(k) == v for k, v in cfg["drivers"].items()),
                "Packaged prefix evidence or its peer differs")
    return dict(sha256=sha(encode(files)), bundled=bool(bundled), script_actions=True,
                provider_cache_observed=False, local_model=cfg["model_identity"], **summary)


def witness_check(release, path, dist):
    """Reconcile an independent guest probe, task traces and add-on grants."""
    import audit_lanes as lanes
    import audit_offline as offline
    names = ["offline/doctor-guest.json", "offline/agent-addons.json", "lanes/report.json",
             "lanes/scripted.trace.jsonl", "lanes/correct.trace.jsonl",
             *(f"lanes/{case}.jsonl" for case in lanes.CASES)]
    require(all(not item.is_symlink() for item in (path, path / "offline", path / "lanes", path / "platforms"))
            and read(path / "platforms/builds.jsonl") == release.files[PLATFORMS + "builds.jsonl"],
            "Different build manifest or linked witness directory")
    files = {name: sha(read(path / name, 2 * MIB)) for name in names}
    timing = lanes.audit(path / "lanes")
    index = parse(read(path / "lanes/report.json"))
    require(index["binary"] == release.linux["sha256"] and index["checker"] == release.checker,
            "Different lane witness or checker")
    approved = lanes.stream(path / "lanes", "correct", index["tasks"]["correct"])[-1]["receipt"]
    probe = parse(read(path / "offline/doctor-guest.json"))
    keys = ("status", "checker", "contract", "base", "candidate", "patch_digest", "before",
            "after", "usage", "host_changes", "unresolved_effects", "runner")
    elapsed, first = probe["elapsed_us"], probe["first_eligible_us"]
    require(type(elapsed) is type(first) is int and 0 < first <= elapsed <= 155_000_000,
            "Invalid guest probe timing")
    exact(probe, dict(schema="bolt.guest-probe/1", sha256=release.linux["sha256"], replayed=True,
                      probe=dict(route="guest", fixture="lanes", inference=False, guest_verified=True,
                                 entitlement="unknown"), elapsed_us=elapsed, first_eligible_us=first,
                      **{k: approved[k] for k in keys}), "installed guest probe")
    # This preview has a different peer from both the older captures and current development.
    selection = offline.expected(release.linux["sha256"], None)["agent-addons.json"]
    selection["inputs"] = {name: archived10.recorder(ROOT / name) for name in offline.INPUTS}
    exact(parse(read(path / "offline/agent-addons.json")), selection, "add-on authority")
    require(all(sha(read(path / k, 2 * MIB)) == v for k, v in files.items()),
            "Lane records changed during replay")
    bundled = dist and any(SERIES + name in dist.common for name in files)
    if bundled:
        require(all(dist.common.get(SERIES + k) == v for k, v in files.items()),
                "Packaged lane records differ")
    return dict(sha256=sha(encode(files)), bundled=bool(bundled), checker=index["checker"],
                candidate=approved["candidate"], passed=approved["after"]["passed"], timing=timing,
                probe_us=elapsed, trials=len(index["tasks"]), scripted=True)


def observation(release, name, path, dist):
    if name == "prefix":
        return prefix_check(release, path, dist)
    if name == "witness":
        return witness_check(release, path, dist)
    if name == "checkout":
        return checkout_check(release, path, dist)
    if name == "cli":
        return cli_check(release, path, dist)
    raw = read(path, 8 * MIB)
    if name == "upgrade":
        result = upgrade.audit(path, release.builds)
        require(result["alpha10_sha256"] == release.linux["sha256"]
                and result["alpha10_checker"] == release.checker
                and result["alpha10_builds_sha256"] == sha(release.files[PLATFORMS + "builds.jsonl"]),
                "Upgrade used a different build or checker")
        summary = dict(commands=len(result["outcomes"]), exports=len(result["exports"]),
                       scope="Private inline journals and disposable rollback only")
    elif name == "residency":
        import bench_terminal_residency
        result = bench_terminal_residency.audit(path)
        require(result["profile"] == "release" and result["cycles"] >= 100 and result["drivers_match"]
                and result["arch"] == "x86_64" and result["version"] == VERSION and result["retention_guard"] is True
                and result["binary"] == release.linux["sha256"]
                and parse(raw.partition(b"\n")[0])["binary_bytes"] == release.linux["bytes"],
                "Wrong release, profile or retention result")
        summary = {key: result[key] for key in ("cycles", "prompt_ns", "first_key_ns", "after_view_key_ns",
                   "peak_prompt_pss_kib", "max_idle_pss_kib", "max_100_read_growth_kib", "max_extra_fds",
                   "check_idle_memory", "check_prompt_memory")}
    elif name == "host":
        summary = host_check(release, raw)
    elif name == "recovery":
        summary = recovery_check(release, raw)
    elif name == "permissions":
        summary = permissions_check(release, raw)
    elif name == "absence":
        summary = absence_check(release, raw)
    elif name == "sandbox":
        summary = sandbox_check(release, raw)
    elif name == "flood":
        summary = flood_check(release, raw)
    elif name == "typing":
        summary = typing_check(release, raw)
    elif name in ("churn", "soak"):
        summary = churn_check(release, raw, name == "soak")
    else:
        require(name in ("welcome", "continuous"), "Unknown release observation")
        summary = welcome_check(release, path, raw, name == "continuous")
    if name in ("upgrade", "residency", "welcome", "continuous"):
        require(read(path, 8 * MIB) == raw, "Recording changed during replay")
    digest = sha(raw)
    bundled = False
    if dist and path.resolve().is_relative_to(release.path.resolve()):
        key = SERIES + path.resolve().relative_to(release.path.resolve()).as_posix()
        if key in dist.common:
            require(dist.common[key] == digest, "Packaged observation differs for " + name)
            bundled = True
    return dict(sha256=digest, bundled=bundled, **summary)


OPEN = (
    "Native Apple Silicon and separate native qualification of other targets",
    "Independent reproducible builds, publisher signing and Apple notarization",
    "Clean installation, direct-save recovery and broad upgrade coverage",
    "Terminal emulator latency, resume performance and evidence loss under real tool pressure",
    "48-hour whole-workload soak, two weeks of use and incident review",
    "Live provider entitlement, paid usage and measured provider cache behavior",
    "Matched live tasks, independent grading and regression follow-up",
)


def investigations(checked):
    warnings = []
    for key, below in checked.get("recovery", {}).get("p95_below_target", {}).items():
        if not below:
            warnings.append(f"Checkpoint benchmark {key} reached or exceeded its p95 target.")
    for flag in checked.get("flood", {}).get("flags", []):
        warnings.append(f"The PTY flood tripped the {flag} guard.")
    typing = checked.get("typing", {})
    for size, values in typing.get("candidate", {}).items():
        if values["ready_ns"]["p95"] >= 10_000_000:
            warnings.append(f"{size} typing fixture reached or exceeded 10 ms p95 to the prompt.")
    if "residency" in checked:
        sample = checked["residency"]
        if sample["check_idle_memory"] or sample["check_prompt_memory"]:
            warnings.append("A controller PSS sample exceeded the PRD investigation threshold.")
        if sample["prompt_ns"]["p95"] >= 10_000_000:
            warnings.append("The residency fixture reached or exceeded 10 ms p95 to the prompt.")
    return warnings


def audit(records_dir=LAB, *, inputs=None, capture=None, binary=None, build=None, dist=None,
          llvm=None, readback=None, required=(), expect=None, **evidence):
    require(set(evidence) <= set(EVIDENCE), "Unknown evidence input")
    require((llvm is None) == (readback is None) and (not llvm or dist),
            "Pair --llvm and --readback with --dist")
    release = records(records_dir, inputs)
    summary = release.summary()
    checked = {}
    if release.inputs_sha256:
        checked["inputs"] = dict(sha256=release.inputs_sha256)
    if binary:
        native(release, LINUX, read(binary, 32 * MIB))
        checked["binary"] = release.linux
    mac = None
    if capture:
        mac = capture_check(release, capture)
        checked["capture"] = dict(executable_targets=list(TARGETS), macos_universal=mac)
    bundle = distribution(release, dist, mac) if dist else None
    if bundle:
        checked["dist"] = dict(archives=bundle.archives, executable_targets=list(bundle.markers))
        if "guest_image" in bundle.meta:
            checked["guest"] = dict(image=release.image, launched=False)
    if build is None and os.path.lexists(ROOT / "BUILD.json"):
        build = ROOT / "BUILD.json"
    meta = bundle.meta if bundle else None
    if build:
        raw = read(build)
        meta = check_metadata(raw, release, mac)
        if bundle:
            require(sha(raw) == bundle.common["BUILD.json"], "Standalone BUILD.json differs from packages")
    if meta:
        checked["build"] = dict(source_revision=meta["source_revision"],
                                sha256=bundle.common["BUILD.json"] if bundle else sha(raw),
                                macos_universal=meta["executables"]["macos-universal"],
                                macos_bytes_checked=bool(capture or bundle))
    if llvm:
        checked["llvm"] = readback_check(release, bundle, llvm, readback)
    for name in EVIDENCE:
        if evidence.get(name) is not None:
            checked[name] = observation(release, name, evidence[name], bundle)
    missing = sorted(set(required) - checked.keys())
    require(not missing, "Missing requested checks for " + ", ".join(missing))
    require(records(records_dir, inputs) == release, "Release records changed during audit")
    result = dict(schema="bolt.release-check/1", version=VERSION, profile="unsigned checkpoint preview",
                  platform_records=summary, checked=checked, not_checked=sorted(set(CHECKS) - checked.keys()),
                  verifier_sha256=sha(read(Path(__file__))), publisher_authenticated=False, live_comparison=False,
                  production_ready=False, investigations=investigations(checked), open_production_gates=list(OPEN))
    stamp = sha(encode(result))
    require(expect is None or expect == stamp, "Audit differs from the supplied evidence pin")
    return dict(result, evidence_sha256=stamp)


def render(result):
    report = result["platform_records"]
    checked = result["checked"]
    lines = [f"Bolt {VERSION} · unsigned checkpoint preview", f"Controller revision  {report['revision']}",
             f"Checker              {report['checker']}", f"Evidence SHA-256     {result['evidence_sha256']}",
             "Matched six build records and LLVM manifests. No controller or guest ran.",
             "Recorded smoke checks cover native Linux x86-64 and three compatibility environments.",
             "Neither macOS slice has a runtime smoke check."]
    if "dist" in checked:
        lines.append(f"Read back {len(checked['dist']['archives'])} archives and six controller slices.")
    if "llvm" in checked:
        lines.append(f"Matched a prior LLVM readback for {checked['llvm']['modules']} modules.")
    lines.extend("Investigate  " + item for item in result["investigations"])
    lines += ["Additional checks    " + (", ".join(sorted(checked)) or "none"),
              "Not checked          " + (", ".join(result["not_checked"]) or "none"),
              "", "Production gates remain open."]
    lines.extend("  - " + gate for gate in result["open_production_gates"])
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("--records", dest="records_dir", default=LAB, type=Path, help="Root containing platforms/ and ir/")
    p.add_argument("--inputs", type=Path, help="Source snapshot. Defaults to inputs.json.gz under --records if present")
    p.add_argument("--capture", type=Path, help="Combined package_ir.py capture with all six native files")
    p.add_argument("--binary", type=Path, help="Additional Linux x86-64 executable")
    p.add_argument("--build", type=Path, help="Standalone BUILD.json. Checked automatically at the package root")
    p.add_argument("--dist", type=Path, help="package.py output with SHA256SUMS")
    p.add_argument("--llvm", type=Path, help="Paired all-target LLVM ZIP with adjacent SHA256SUMS")
    p.add_argument("--readback", type=Path, help="Prior verify_release.py report for --dist and --llvm")
    for name in EVIDENCE:
        p.add_argument("--" + name, type=Path, metavar="DIR" if name in ("cli", "checkout", "witness", "prefix") else "FILE",
                       help="Explicit alpha.10 " + name + " recording")
    p.add_argument("--require", dest="required", nargs="+", metavar="NAME", choices=CHECKS, action="extend", default=[],
                   help="Require selected checks from " + ", ".join(CHECKS))
    p.add_argument("--expect", help="Reviewed evidence SHA-256 from the same selection")
    p.add_argument("--json", action="store_true", help="Print the machine-readable report")
    args = vars(p.parse_args(argv))
    machine = args.pop("json")
    try:
        result = audit(**args)
        print(json.dumps(result, sort_keys=True, indent=2, allow_nan=False) if machine else render(result))
    except (OSError, ValueError, TypeError, AttributeError, KeyError, IndexError, AssertionError, RuntimeError,
            EOFError, OverflowError, RecursionError, StopIteration, struct.error, tarfile.TarError,
            zipfile.BadZipFile, zlib.error) as error:
        p.exit(1, "Release report withheld. " + ascii(str(error))[:500] + "\n")


if __name__ == "__main__":
    main()
