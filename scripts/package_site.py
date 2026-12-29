#!/usr/bin/env python3
"""Bundle committed NymCode web assets and the linked downloads. Never publish or run a CLI."""
import argparse
import hashlib
from html.parser import HTMLParser
import io
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import subprocess
import tarfile
import tempfile
import zipfile

import site_cli
import site_evidence
import site_release9
import site_preview
from check_package_examples import TARGETS, suffix
from package import ROOT, SUMS, checksums, package_version, require, sha, stream_digest

MEASUREMENTS = "nymcode-measurements.zip"


class DownloadLinks(HTMLParser):
    def __init__(self, site):
        super().__init__()
        self.files = set()
        for page in sorted(name for name in site if name.endswith(".html")):
            self.feed(site[page].decode())
        self.close()

    def handle_starttag(self, tag, attrs):
        link = dict(attrs).get("href") or ""
        if tag == "a" and link.startswith("downloads/"):
            self.files.add(link.removeprefix("downloads/"))


def safe(name):
    return all(re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", part) and
               not part.endswith(".") and not PureWindowsPath(part).is_reserved()
               for part in name.split("/"))


def committed():
    # Limit the Git snapshot to the site and version metadata. Ignore the running preview.
    raw = subprocess.check_output(["git", "archive", "--format=tar", "HEAD", "--", "Cargo.toml",
                                   "Cargo.lock", "website", ":(exclude)website/downloads"], cwd=ROOT)
    files = {}
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
        for item in archive:
            if item.isdir() or item.name == "website/.gitignore" or item.name.startswith("website/downloads/"):
                continue
            require(item.isfile() and safe(item.name) and item.name not in files, "Unexpected website member")
            files[item.name] = archive.extractfile(item).read()
    version = package_version(files)
    site = {name.removeprefix("website/"): data for name, data in files.items() if name.startswith("website/")}
    return version, site


def verify_inputs(source, measurements, site, evidence):
    """Match measurement data and web assets to the exact released source, without extraction."""
    results, files = site_evidence.inputs()
    require(site_evidence.verify_site(results) == sha(site["measurement-data.js"]),
            "Committed charts differ from the audited measurements")
    expected = {p.relative_to(ROOT).as_posix(): p for p in files}
    with measurements.open("rb") as raw, zipfile.ZipFile(source) as release, zipfile.ZipFile(raw) as data:
        raw.seek(0)
        digest = stream_digest(raw)
        prefix = source.stem + "/"
        for archive in (release, data):
            require(len(archive.namelist()) == len(set(archive.namelist())), "Duplicate ZIP entry")
        for name, body in site.items():
            with release.open(prefix + "website/" + name) as stream:
                require(stream_digest(stream) == sha(body), "Committed site differs from release")
        for path in [*site_cli.verify(site), *site_release9.verify(site), *site_preview.verify(site)]:
            with release.open(prefix + path.relative_to(ROOT).as_posix()) as saved, path.open("rb") as measured:
                require(stream_digest(saved) == stream_digest(measured), "Current study report differs from release")
        require(any(n.startswith(evidence) for n in data.namelist()), "Missing measurement evidence")
        require(set(data.namelist()) == expected.keys(), "Measurement ZIP differs from audited file set")
        for info in data.infolist():
            name = info.filename
            require(safe(name) and (name.startswith((evidence, "docs/")) or name in (
                        "tests/checkout-review/contract.json", "tests/checkout-review/alternate.patch"))
                    and name == info.orig_filename and stat.S_IFMT(info.external_attr >> 16) in (0, stat.S_IFREG),
                    "Unexpected measurement entry")
            with data.open(info) as measured, release.open(prefix + name) as saved, expected[name].open("rb") as audited:
                require(stream_digest(measured) == stream_digest(saved) == stream_digest(audited),
                        "Measurement differs from release or audited input")
    return digest


def member(name):
    info = zipfile.ZipInfo(name)  # Fixed timestamp and ZIP_STORED, including the large guest.
    info.create_system = 3
    info.external_attr = (stat.S_IFREG | 0o644) << 16
    return info


def verify(path, expected):
    with zipfile.ZipFile(path) as archive:
        require(archive.namelist() == list(expected), "Missing, duplicate or unexpected site files")
        for info in archive.infolist():
            require(safe(info.filename) and info.filename == info.orig_filename
                    and info.compress_type == zipfile.ZIP_STORED and stat.S_ISREG(info.external_attr >> 16),
                    "Unexpected site ZIP entry")
            with archive.open(info) as stream:
                require(stream_digest(stream) == expected[info.filename], "Website readback failed")


def installer_pin(version, package, archives):
    """Bind the separate installer receipt to the exact portable app."""
    name = f"NymCode-{version}-macos-universal.pkg"
    portable = f"NymCode-{version}-preview-app-macos-universal.tar.gz"
    require(version == "5.0.0-alpha.14" and package.name == name, "Wrong installer release")
    report = json.loads((ROOT / "evidence/alpha14/downloads/installer.json").read_bytes())
    require(report["file"] == name and report["version"] == version
            and archives.get(portable) == report["app_sha256"]
            and package.stat().st_size == report["bytes"], "Installer differs from the recorded app")
    return report["sha256"]


def package(distribution, measurements, out, apps=None, installer=None):
    require(not out.resolve().is_relative_to(ROOT / "website"), "Keep output outside the preview")
    require(not out.exists() and out.suffix.lower() == ".zip", "Choose a fresh ZIP path")
    version, site = committed()
    evidence = site_evidence.study_scope(version, site)
    prefix = f"NymCode-{version}-website/"
    title = f"NymCode-{version}-preview-"
    platforms = {title + ("app-" if apps else "") + target + suffix(target) for target in TARGETS}
    downloads = platforms | {title + "source.zip", title + "linux-guest.tar.gz"}
    extra = {f"NymCode-{version}-macos-universal.pkg"} if installer else set()
    require(DownloadLinks(site).files == downloads | {MEASUREMENTS, SUMS} | extra,
            "Site download links differ from this preview")
    require(len(site) == len(set(name.lower() for name in site)), "Ambiguous website paths")
    sums = checksums(distribution / SUMS)
    if apps:
        import package_apps
        full = package_apps.audited(distribution)
        require(all(sums.get(n) == digest for n, digest in full.archives.items()),
                "Website distribution changed during audit")
        verified = package_apps.check(apps, full)
        require(verified.keys() == platforms and not sums.keys() & platforms, "Wrong compact app inventory")
        sums.update(verified)
    require(downloads <= sums.keys(), "Missing release checksum")
    paths = {n: (apps if apps and n in platforms else distribution) / n for n in downloads}
    paths[MEASUREMENTS] = measurements
    if installer:
        require(apps and not sums.keys() & extra, "A Mac installer needs the paired compact apps")
        sums[installer.name] = installer_pin(version, installer, sums)
        paths[installer.name] = installer
    for path in paths.values():
        require(stat.S_ISREG(path.lstat().st_mode) and path.stat().st_size > 0, "Missing or linked download")
    sums[MEASUREMENTS] = verify_inputs(paths[title + "source.zip"], measurements, site, evidence)

    expected = {}
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        staged = Path(tmp) / "site.zip"
        with zipfile.ZipFile(staged, "x") as bundle:
            for name in sorted(site):
                bundle.writestr(member(prefix + name), site[name])
                expected[prefix + name] = sha(site[name])
            lines = []
            for name, path in sorted(paths.items()):
                info = member(prefix + "downloads/" + name)
                info.file_size = path.stat().st_size
                digest = hashlib.sha256()
                with path.open("rb") as src, bundle.open(info, "w") as dst:
                    for chunk in iter(lambda: src.read(1024 * 1024), b""):
                        digest.update(chunk)
                        dst.write(chunk)
                value = digest.hexdigest()
                require(value == sums[name], "Wrong checksum for " + name)
                lines.append(f"{value}  {name}\n")
                expected[info.filename] = value
            body = "".join(lines).encode("ascii")
            index = prefix + "downloads/" + SUMS
            bundle.writestr(member(index), body)
            expected[index] = sha(body)
        verify(staged, expected)
        os.link(staged, out)  # No replacement even if the destination appeared during readback.
    return prefix


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--distribution", type=Path, required=True, help="Local preview folder including SHA256SUMS")
    p.add_argument("--apps", type=Path, help="Compact app directory from package_apps.py")
    p.add_argument("--mac-installer", type=Path, help="Universal .pkg paired with the compact app")
    p.add_argument("--measurements", type=Path, required=True, help="ZIP generated by site_evidence.py")
    p.add_argument("--out", type=Path, required=True, help="Fresh ZIP outside the website folder")
    args = p.parse_args()
    try:
        folder = package(args.distribution, args.measurements, args.out, args.apps, args.mac_installer)
    except (KeyError, ValueError, OSError, subprocess.CalledProcessError, tarfile.TarError, zipfile.BadZipFile) as exc:
        p.error(str(exc))
    print(f"Verified downloads and all site assets in {args.out}. Open {folder}index.html after extraction.")
