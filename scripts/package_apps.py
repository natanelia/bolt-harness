#!/usr/bin/env python3
"""Make small platform downloads from an audited full preview, or verify them without extraction."""
import argparse
import calendar
import io
import json
from pathlib import Path
import stat
import sys
import tarfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_package_examples as packages
import check_release14 as release
import package
from package import SUMS, checksums, require, sha

TITLE = f"NymCode-{release.VERSION}-preview-app"
START = "docs/APP.md"
KEEP = {"BUILD.json", "THIRD_PARTY_NOTICES.txt", START, "scripts/check_install.py", "scripts/check_host.py",
        "scripts/check_host_cancel.py", "scripts/check_vouchers.py"}
GUEST_FIXTURE = {"tests/fixtures/lanes/" + item for item in ("acceptance.json", "correct.patch", "graph.py")}
FOLDERS = ("licenses/", "examples/", "integrations/", "tests/fixtures/lanes/")
LIMIT = 24 * 1024 * 1024


def app_title(version):
    package.platform_dir(version, True)  # Validate before using a version in any pathname.
    # Earlier app archives are immutable and still carry their original filename.
    brand = "Bolt" if version in {"5.0.0-alpha.10", "5.0.0-alpha.11", "5.0.0-alpha.12"} else "NymCode"
    return f"{brand}-{version}-preview-app"


def archive_name(target, version=release.VERSION):
    require(target in packages.TARGETS, "Unknown app target")
    return app_title(version) + "-" + target + packages.suffix(target)


def program(target):
    return "nymcode.exe" if target.startswith("windows") else "nymcode"


def select(common):
    """Map public names to original paths. No scripts, source, docs or reports outside the list."""
    selected = {("START.md" if k == START else k): k for k in common if k in KEEP or k.startswith(FOLDERS)}
    require(KEEP | packages.EXAMPLES | GUEST_FIXTURE | {"examples/addons/vouchers.json", "integrations/local/peer.py"} <=
            set(selected.values()) and any(k.startswith("licenses/") for k in selected),
            "Missing app examples, instructions, installer or notices")
    return selected


def files(distribution, bundle):
    """Only the previously checked all-platform ZIP supplies bytes and archive timestamps."""
    require(bundle.meta["version"] == release.VERSION, "Build apps from the matching release")
    name = release.TITLE + "-all.zip"
    raw = release.read(distribution / name, 64 * release.MIB)
    require(sha(raw) == bundle.archives[name], "Combined package changed")
    prefix = name[:-4] + "/"
    with zipfile.ZipFile(io.BytesIO(raw)) as source:
        epoch = calendar.timegm(source.getinfo(prefix + "BUILD.json").date_time)
        shared = {k: source.read(prefix + v) for k, v in select(bundle.common).items()}
        programs = {t: source.read(f"{prefix}bin/{t}/{program(t)}") for t in packages.TARGETS}
    return epoch, shared, programs


def inspect(raw, target, manifest, include=False):
    """Validate every member and mode, never map names from an archive onto disk."""
    wanted = {key: manifest.common[original] for key, original in select(manifest.common).items()}
    binary = program(target)
    info = manifest.meta["executables"][target]
    wanted[binary] = info["sha256"]
    prefix = app_title(manifest.meta["version"]) + "-" + target + "/"
    retained = {}
    total = 0
    for path, mode, size, stream in packages.members(raw, target):
        name = path.removeprefix(prefix)
        require(path.startswith(prefix) and name in wanted, "Unexpected or duplicate app member")
        require(mode == (0o755 if package.executable(name) else 0o644), "Wrong app permissions")
        total += size
        require(0 <= size <= LIMIT and total <= 2 * LIMIT, "Excessive app contents")
        data = stream.read(size + 1)
        require(len(data) == size and wanted.pop(name) == sha(data), "App member differs from full preview")
        if name == binary:
            require(len(data) == info["bytes"], "Wrong executable size")
        if include:
            retained[name] = data
    require(not wanted, "Missing app contents")
    return retained


def check(apps, bundle):
    require(stat.S_ISDIR(apps.lstat().st_mode), "Expected an ordinary app directory")
    names = {archive_name(t, bundle.meta["version"]): t for t in packages.TARGETS}
    pins = checksums(apps / SUMS)
    require(names.keys() == pins.keys() and {p.name for p in apps.iterdir()} == {SUMS, *names},
            "Unexpected or missing app downloads")
    for name, target in names.items():
        raw = release.read(apps / name, LIMIT)
        require(pins[name] == sha(raw), "Wrong app checksum")
        inspect(raw, target, bundle)
    require(pins == checksums(apps / SUMS), "App checksums changed")
    return pins


def make(apps, distribution, bundle):
    epoch, common, programs = files(distribution, bundle)
    apps.mkdir(mode=0o700, exist_ok=False)
    sums = {}
    for target, body in sorted(programs.items()):
        item = package.make_archive(apps, TITLE + "-" + target, {**common, program(target): body}, epoch,
                                    target.startswith("windows"))
        sums[item.name] = sha(release.read(item, LIMIT))
    with (apps / SUMS).open("x", encoding="ascii", newline="\n") as stream:
        for name, digest in sorted(sums.items()):
            stream.write(f"{digest}  {name}\n")
    require(check(apps, bundle) == sums, "Newly written app checksum mismatch")


def audited(distribution):
    current = release.records()
    bundle = release.distribution(current, distribution)
    # Web downloads must include the same current installation tests and
    # first-run guide as this tree, even if the core Rust version is unchanged.
    for name in KEEP - {"BUILD.json", "THIRD_PARTY_NOTICES.txt"}:
        require(bundle.common.get(name) == sha(release.read(release.ROOT / name)), "Stale app instructions or test")
    return bundle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--distribution", type=Path, required=True, help="Audited full distribution")
    command = parser.add_mutually_exclusive_group(required=True)
    command.add_argument("--out", type=Path, help="New app folder")
    command.add_argument("--verify", type=Path, help="Already packaged apps")
    args = parser.parse_args()
    try:
        bundle = audited(args.distribution)
        apps = args.out or args.verify
        if args.out:
            make(apps, args.distribution, bundle)
        else:
            check(apps, bundle)
        result = {}
        for target in packages.TARGETS:
            name = archive_name(target)
            full = release.TITLE + "-" + target + packages.suffix(target)
            result[target] = dict(full_bytes=(args.distribution / full).stat().st_size,
                                  app_bytes=(apps / name).stat().st_size, binary=bundle.meta["executables"][target])
        print(json.dumps(result, sort_keys=True))
    except (OSError, KeyError, ValueError, TypeError, tarfile.TarError, zipfile.BadZipFile) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
