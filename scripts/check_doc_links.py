#!/usr/bin/env python3
"""Check NymCode's local inline Markdown links, heading IDs and line references offline.

Reads tracked working files, or the extracted package when Git is absent.
--archive checks a trusted NymCode release ZIP or tarball without extraction.
"""
import argparse
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
import posixpath
import re
import subprocess
import tarfile
from urllib.parse import unquote, urlsplit
import zipfile

ROOT = Path(__file__).resolve().parents[1]
MAX_TEXT = 2 * 1024 * 1024
LINK = re.compile(r'\]\((<[^>]+>|[^\s)]+)(?:\s+"[^"]*")?\)')


class PageIds(HTMLParser):
    """Static HTML destinations. Ignore strings inside scripts and comments."""
    def __init__(self):
        super().__init__()
        self.ids = set()

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if name == "id" and value:
                if value in self.ids:
                    raise ValueError(f"Duplicate HTML id {value!r}")
                self.ids.add(value)


def parse(body):
    headings, links = set(), []
    fence = None
    for number, line in enumerate(body.decode("utf-8").splitlines(), 1):
        if fence:
            if re.fullmatch(r" {0,3}" + fence + r"\s*", line):
                fence = None
            continue
        if match := re.match(r" {0,3}(```+|~~~+)", line):
            fence = match[1] + "+"
            continue
        if match := re.match(r" {0,3}#{1,6}\s+(.+)", line):
            title = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", match[1])
            slug = re.sub(r"[^\w -]", "", title.strip().lower()).replace(" ", "-")
            key, n = slug, 0
            while key in headings:
                n += 1
                key = f"{slug}-{n}"
            headings.add(key)
        for target in LINK.findall(re.sub(r"`[^`]+`", "", line)):
            ref = urlsplit(target.strip("<>"))
            if not ref.scheme and not ref.netloc:
                links.append((number, unquote(ref.path), unquote(ref.fragment)))
    return headings, links


def audit(files, read=None):
    """Accept the packager's mapping of names to bytes, or names and a lazy reader."""
    read = files.__getitem__ if read is None else read
    files = set(files)
    if "README.md" not in files:
        raise ValueError("Missing root README.md")
    dirs = {str(d) for name in files for d in PurePosixPath(name).parents}
    docs = {p: parse(read(p)) for p in sorted(files)
            if p.endswith(".md") and not p.startswith("licenses/")}
    pages = {}
    errors, count = [], 0
    for source, (_, links) in docs.items():
        for line, path, fragment in links:
            count += 1
            dest = posixpath.normpath(posixpath.join(posixpath.dirname(source), path)) if path else source
            if dest not in files and dest not in dirs:
                errors.append(f"{source}:{line} missing {path}")
            elif fragment:
                span = re.fullmatch(r"L(\d+)(?:-L(\d+))?", fragment)
                if dest in files and dest.endswith(".html"):
                    if dest not in pages:
                        page = PageIds()
                        page.feed(read(dest).decode("utf-8"))
                        page.close()
                        pages[dest] = page.ids
                    valid = fragment in pages[dest]
                elif span and dest in files:
                    valid = 1 <= int(span[1]) <= int(span[2] or span[1]) <= len(read(dest).splitlines())
                else:
                    valid = dest in docs and fragment in docs[dest][0]
                if not valid:
                    errors.append(f"{source}:{line} missing {path}#{fragment}")
    if errors:
        raise ValueError("\n".join(errors))
    return len(docs), count


def archive(path):
    zipped = zipfile.is_zipfile(path)
    with (zipfile.ZipFile(path) if zipped else tarfile.open(path)) as package:
        entries = ([e.filename for e in package.infolist() if not e.is_dir()] if zipped
                   else [e.name for e in package if e.isfile()])
        roots = {p.partition("/")[0] for p in entries}
        if (len(roots) != 1 or len(set(entries)) != len(entries)
                or any("/" not in p or p.startswith("/") or ".." in PurePosixPath(p).parts for p in entries)):
            raise ValueError("Expected one package directory with unique filenames")
        prefix = roots.pop() + "/"

        def read(name):
            member = prefix + name
            with (package.open(member) if zipped else package.extractfile(member)) as f:
                data = f.read(MAX_TEXT + 1)
                if len(data) > MAX_TEXT:
                    raise ValueError("Oversized documentation or source excerpt target")
                return data

        return audit([p.removeprefix(prefix) for p in entries], read)


def local(root):
    if (root / ".git").exists():
        tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=root)
        paths = (root / name for name in tracked.decode().split("\0") if name)
    else:
        paths = root.rglob("*")
    names = {p.relative_to(root).as_posix() for p in paths if not p.is_symlink() and p.is_file()}
    return audit(names, lambda name: (root / name).read_bytes())


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--archive", type=Path)
    args = cli.parse_args()
    try:
        docs, count = archive(args.archive) if args.archive else local(ROOT)
    except (OSError, ValueError, tarfile.TarError, zipfile.BadZipFile, subprocess.CalledProcessError) as error:
        cli.error(str(error))
    print(f"Checked {count} relative links in {docs} Markdown files.")
