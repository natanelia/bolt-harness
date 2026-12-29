#!/usr/bin/env python3
"""Stage or verify the static site from a reviewed Bolt website ZIP. No publishing or network access."""
import argparse
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import stat
from urllib.parse import unquote, urlparse
import zipfile

ROOT = Path(__file__).resolve().parent
MIB = 1024 ** 2
MAX_ASSET = 25 * MIB
PART = 8 * MIB
FORMATS = ("linux-arm64.tar.gz", "linux-x86_64.tar.gz", "macos-universal.tar.gz",
           "windows-arm64.zip", "windows-x86_64.zip", "source.zip", "linux-guest.tar.gz")


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def sha(data):
    return hashlib.sha256(data).hexdigest()


class References(HTMLParser):
    def __init__(self, data):
        super().__init__()
        self.refs = []
        self.ids = set()
        self.feed(data.decode("utf-8"))
        self.close()

    def handle_starttag(self, tag, attrs):
        props = dict(attrs)
        if "id" in props:
            self.ids.add(props["id"])
        for key in ("src", "href", "srcset"):
            if props.get(key):
                self.refs.append(urlparse(props[key]))


def links(pages, names):
    count = 0
    for source, page in pages.items():
        for ref in page.refs:
            if ref.scheme or ref.netloc:
                continue
            path = unquote(ref.path)
            target = source if not path else ("index.html" if path in ("/", "./") else path.lstrip("/"))
            require(target in names, f"{source} links to missing {target}")
            if target in pages and ref.fragment:
                require(unquote(ref.fragment) in pages[target].ids, f"Missing anchor in {target}")
            count += 1
    return count


def downloads(data, title):
    checks = {}
    for row in data.decode("ascii").splitlines():
        item = re.fullmatch(r"([0-9a-f]{64})  ([A-Za-z0-9_.-]+)", row)
        require(item and item[2] not in checks, "Invalid or duplicate checksum")
        checks[item[2]] = item[1]
    # Starting at alpha.10 the five app downloads omit the development
    # archives. The Linux guest and full source ZIP retain their own names.
    release = re.fullmatch(r"Bolt-5\.0\.0-alpha\.([0-9]+)-preview-", title)
    require(release, "Wrong package family")
    apps = "app-" if int(release[1]) >= 10 else ""
    expected = {title + apps + fmt for fmt in FORMATS[:5]}
    expected.update(title + fmt for fmt in FORMATS[5:])
    if int(release[1]) >= 13:
        expected.add(title.removesuffix("-preview-") + "-macos-universal.pkg")
    require(set(checks) == expected | {"bolt-measurements.zip"},
            "Wrong release or missing download")
    return checks


DOWNLOAD_COPY = {
    "guest": ("Linux guest", """<p class="eyebrow">Optional download for Linux x86-64</p>
<h1>Run tests with Bolt.</h1>
<p>The Linux guest lets Bolt run supported Python, JavaScript and TypeScript tests in isolation. You can still explore code and review changes without it.</p>
<button type="button" hidden id="get">Download guest · GUEST_SIZE</button>
<p id="note" role="status">Requires rootless Docker and seccomp.</p>
<a class="ready" hidden id="ready" download>Save the verified guest archive</a>""",
              '<p>Once the archive is verified, open <code>START.md</code> inside the Linux app and follow “Optional guest for Linux x86-64”. The full setup guide is in <code>docs/RUNNER.md</code> in the source ZIP.</p>'),
    "source": ("Source code", """<p class="eyebrow">Bolt source code</p>
<h1>Build Bolt yourself.</h1>
<p>Get the Rust source, test fixtures and build instructions for this release.</p>
<button type="button" hidden id="get">Download ZIP · GUEST_SIZE</button>
<p id="note" role="status">Your browser checks the ZIP before saving it.</p>
<a class="ready" hidden id="ready" download>Save the verified ZIP</a>""",
               '<p>Unzip and open <code>docs/BUILD.md</code> to get started.</p>'),
}


def parts(source, name, size, expected, kind="guest"):
    records = []
    digest = hashlib.sha256()
    while data := source.read(PART):
        key = f"downloads/{kind}-{len(records) + 1:02d}.bin"
        records.append(dict(url=key, size=len(data), sha256=sha(data)))
        digest.update(data)
        yield key, data
    require(sum(r["size"] for r in records) == size and digest.hexdigest() == expected,
            "Archive differs from the release")
    meta = dict(name=name, parts=records, bytes=size, sha256=expected)
    yield f"{kind}-meta.js", ("const guest = " + json.dumps(meta, separators=(",", ":")) + ";\n").encode()
    html = (ROOT / "guest-template.html").read_text(encoding="utf-8")
    title, intro, help_text = DOWNLOAD_COPY[kind]
    html = (html.replace("ARCHIVE_KIND", kind).replace("ARCHIVE_TITLE", title)
            .replace("ARCHIVE_INTRO", intro).replace("ARCHIVE_HELP", help_text))
    html = (html.replace("GUEST_FILE", name).replace("GUEST_SIZE", f"{size/MIB:.1f} MiB")
            .replace("GUEST_SHA", expected)
            .replace("GUEST_PARTS", " ".join(
                f'<a href="{record["url"]}" download>Part {i}</a>' for i, record in enumerate(records, 1))))
    yield f"{kind}.html", html.encode()
    if kind == "guest":
        yield "guest.js", (ROOT / "guest-source.js").read_bytes()


GALLERY = {"phone": 52, "desktop": 80}
SHOTS = {"answer", "draft", "patch", "welcome"}


def capture(path, data, release):
    """Only public terminal receipts can be JSON. Match every image to its capture."""
    m = re.fullmatch(r"assets/terminal/(phone|desktop)/capture\.json", path)
    require(m is not None and len(data) <= 16384, "Unexpected capture file")
    record = json.loads(data)
    require(isinstance(record, dict) and record.get("schema") == "bolt.chat-capture/1"
            and record.get("version") == release.removeprefix("Bolt-")
            and record.get("columns") == GALLERY[m[1]]
            and record.get("inference") is False
            and record.get("provider") == "scripted local peer"
            and isinstance(record.get("images"), dict) and set(record["images"]) == SHOTS,
            "Wrong terminal session or capture dimensions")
    images = {}
    for name, item in record["images"].items():
        require(isinstance(item, dict) and isinstance(item.get("sha256"), str)
                and re.fullmatch("[0-9a-f]{64}", item["sha256"]), "Invalid screenshot digest")
        images[f"assets/terminal/{m[1]}/{name}.svg"] = item["sha256"]
    return images


def assets(archive, bundle):
    match = re.fullmatch(r"(Bolt-5\.0\.0-alpha\.[0-9]+)-website\.zip", bundle.name)
    require(match, "Expected an original Bolt website package filename")
    prefix = bundle.stem + "/"
    title = match[1] + "-preview-"
    guest = title + "linux-guest.tar.gz"
    items = archive.infolist()
    require(1 <= len(items) <= 160 and len(set(archive.namelist())) == len(items), "Invalid ZIP inventory")
    for item in items:
        require(item.filename.startswith(prefix) and item.compress_type == zipfile.ZIP_STORED
                and stat.S_ISREG(item.external_attr >> 16) and item.file_size == item.compress_size
                and 0 < item.file_size < 192 * MIB, "Expected bounded uncompressed release files")
    checksum = prefix + "downloads/SHA256SUMS"
    require(archive.getinfo(checksum).file_size < 4096, "Unexpected checksum size")
    captured, pictures = {}, {}
    code = title + "source.zip"
    split_code = archive.getinfo(prefix + "downloads/" + code).file_size >= MAX_ASSET
    pending = downloads(archive.read(checksum), title)
    for item in items:
        path = item.filename[len(prefix):]
        require(all(re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", p) for p in path.split("/")),
                "Invalid ZIP path")
        if split_code and path == "downloads/" + code:
            with archive.open(item) as source:
                yield from parts(source, code, item.file_size, pending.pop(code), "source")
            continue
        if path == "downloads/" + guest:
            with archive.open(item) as source:
                yield from parts(source, guest, item.file_size, pending.pop(guest))
            continue
        require(item.file_size < MAX_ASSET, "Asset too large for this host")
        data = archive.read(item)
        if path.startswith("downloads/"):
            if item.filename != checksum:
                require(pending.pop(path[len("downloads/"):]) == sha(data), "Wrong download digest")
        elif path.endswith(".json"):
            captured.update(capture(path, data, match[1]))
        else:
            require(Path(path).suffix in (".html", ".js", ".css", ".woff2", ".txt", ".webp", ".svg"),
                    "Unexpected content type for " + path)
            if path.startswith("assets/terminal/"):
                pictures[path] = sha(data)
            if path == "index.html":
                old = ('href="downloads/' + guest + '" download').encode()
                require(data.count(old) == 2, "Check the changed Linux guest links")
                data = data.replace(old, b'href="guest.html"')
            if split_code and path.endswith(".html"):
                old = ('href="downloads/' + code + '"').encode()
                if path == "index.html":
                    require(data.count(old) == 1, "Check the changed source link")
                data = re.sub(re.escape(old) + rb'([^>]*) download(?=[ >])', rb'href="source.html"\1', data)
            # The alpha.8 website ZIP predates the explicitly signed-out tour.
            if match[1] == "Bolt-5.0.0-alpha.8" and path in ("index.html", "bolt.js"):
                data = data.replace(b" chat --base tests/fixtures/lanes", b" chat --bare --base tests/fixtures/lanes")
                data = data.replace(b'To ask ChatGPT about it, run <code id="login">./bh login</code> before starting chat.',
                                    b'This demo selects no account. For a live question, exit, run <code id="login">./bh login</code> and replace <code>--bare</code> with <code>--account default</code>.')
        yield path, data
    require(not pending, "Release is missing a download")
    if int(match[1].split(".")[-1]) >= 10 or captured:
        require(len(captured) == len(SHOTS) * len(GALLERY) and captured == pictures,
                "Screenshot content differs from the two recorded sessions")


def stage(bundle, digest, destination, verify, local=None, measurements=None, installer=None, bash=False):
    require(bool(local) == bool(measurements), "Supply the local archive and measurements together")
    require(stat.S_ISREG(bundle.lstat().st_mode) and bundle.stat().st_size < 320 * MIB,
            "Expected a bounded local website ZIP")
    require(not destination.is_symlink(), "Refusing a linked output folder")
    with bundle.open("rb") as source:
        require(hashlib.file_digest(source, "sha256").hexdigest() == digest, "Website ZIP checksum differs")
        if not verify:
            destination.mkdir(mode=0o700)  # Never replace an existing site.
        require(destination.is_dir(), "Missing site folder")
        if verify:
            require(not any(p.is_symlink() for p in destination.rglob("*")), "Unexpected link in static site")
        pages, names, folded = {}, set(), set()
        with zipfile.ZipFile(source) as archive:
            items = assets(archive, bundle)
            if local:
                import sys
                sys.path.insert(0, str(ROOT))
                from local_overlay import overlay
                items = overlay(items, local, measurements)
            if installer:
                require(bundle.name == "Bolt-5.0.0-alpha.12-website.zip",
                        "Only alpha.12 needs the separate installer overlay")
                import sys
                sys.path.insert(0, str(ROOT))
                from installer_overlay import overlay as install
                items = install(items, installer)
            if bash:
                import sys
                sys.path.insert(0, str(ROOT))
                from bash_overlay import overlay as add_bash
                items = add_bash(items)
            for path, data in items:
                require(path.casefold() not in folded and 0 < len(data) < MAX_ASSET, "Collision or oversized asset")
                folded.add(path.casefold())
                names.add(path)
                if path.endswith(".html"):
                    pages[path] = References(data)
                out = destination / path
                if not verify:
                    out.parent.mkdir(exist_ok=True, parents=True)
                    with out.open("xb") as target:
                        target.write(data)
                require(stat.S_ISREG(out.lstat().st_mode) and out.stat().st_size == len(data),
                        "Wrong file type or length for " + path)
                with out.open("rb") as target:
                    require(hashlib.file_digest(target, "sha256").hexdigest() == sha(data), "Modified file " + path)
        source.seek(0)
        require(hashlib.file_digest(source, "sha256").hexdigest() == digest, "Website ZIP changed")
    disk = set()
    for item in destination.rglob("*"):
        require(not item.is_symlink(), "Unexpected link in the static site")
        if not item.is_dir():
            disk.add(item.relative_to(destination).as_posix())
    require(disk == names and {"index.html", "checkout.html", "measurements.html", "guest.html"} <= pages.keys(),
            "Unexpected files or missing page")
    packages = sum(name.endswith((".pkg", ".tar.gz", ".zip")) for name in names if name.startswith("downloads/"))
    print(f"Verified {len(names)} files, {links(pages, names)} local references and {packages} unsplit archive(s).")


if __name__ == "__main__":
    command = argparse.ArgumentParser(description=__doc__)
    command.add_argument("bundle", type=Path)
    command.add_argument("--sha256", required=True, help="Trusted SHA-256 of the complete website ZIP")
    command.add_argument("--local", type=Path, help="Pinned companion archive")
    command.add_argument("--measurements", type=Path, help="Matching startup trial")
    command.add_argument("--bash", action="store_true", help="Show the public GitHub Bash installer")
    command.add_argument("--mac-installer", type=Path, help="Verified universal alpha.12 package")
    mode = command.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path, help="Create a new directory and check its contents")
    mode.add_argument("--verify", type=Path, help="Compare an existing directory byte for byte")
    args = command.parse_args()
    os.umask(0o077)
    try:
        stage(args.bundle, args.sha256, args.out or args.verify, args.verify is not None, args.local, args.measurements, args.mac_installer, args.bash)
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as err:
        command.error(str(err))
