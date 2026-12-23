"""Build deterministic platform ZIPs and a source archive. Requires Go and Python 3.10+."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
VERSION = re.search(r'const Version = "([^"]+)"', (ROOT / "internal/cli/cli.go").read_text()).group(1)
TARGETS = {
    f"{name}-{cpu}": (system, arch)
    for name, system in (("linux", "linux"), ("macos", "darwin"), ("windows", "windows"))
    for cpu, arch in (("x64", "amd64"), ("arm64", "arm64"))
}


def invoke(*args, **kwargs):
    return subprocess.check_output(args, cwd=ROOT, **kwargs).decode().strip()


def archive(dest, members):
    with ZipFile(dest, "w", compression=ZIP_DEFLATED, compresslevel=9) as bundle:
        for name, data, mode in sorted(members):
            entry = ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = (0o100000 | mode) << 16
            bundle.writestr(entry, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(dest) as bundle:
        assert not bundle.testzip()
    print(f"{dest.name}  {dest.stat().st_size:,} bytes", flush=True)
    return dest


def files(*patterns):
    for pattern in patterns:
        for f in ROOT.glob(pattern):
            if f.is_file() and not f.is_symlink():
                yield f.relative_to(ROOT).as_posix(), f.read_bytes(), 0o644


def build(dest, name, host):
    system, arch = TARGETS[name]
    suffix = ".exe" if system == "windows" else ""
    with tempfile.TemporaryDirectory() as folder:
        binary = Path(folder) / ("bh" + suffix)
        env = dict(os.environ, GOOS=system, GOARCH=arch, CGO_ENABLED="0")
        invoke("go", "build", "-mod=readonly", "-buildvcs=false", "-trimpath",
               "-ldflags=-s -w -buildid=", "-o", str(binary), "./cmd/bh", env=env)
        info = invoke("go", "version", "-m", str(binary))
        if f"GOOS={system}" not in info or f"GOARCH={arch}" not in info:
            raise RuntimeError(f"Incorrect target for {name}")
        data = binary.read_bytes()
        if host == (system, arch):
            assert invoke(str(binary), "version").startswith("bh " + VERSION)
            assert json.loads(invoke(str(binary), "demo", "--json"))["status"] == "pass"
        members = list(files("README.md", "THIRD_PARTY_NOTICES.txt", "examples/*.json", "docs/*.md"))
        members.append((binary.name, data, 0o755))
        members.append(("BINARY.sha256", f"{sha256(data).hexdigest()}  {binary.name}\n".encode(), 0o644))
        return archive(dest / f"bh-{VERSION}-{name}.zip", members)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=[*TARGETS, "all", "source"], default="all")
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    dest = args.out.resolve()
    dest.mkdir(parents=True, exist_ok=True)
    host = tuple(invoke("go", "env", "GOHOSTOS", "GOHOSTARCH").splitlines())
    invoke("go", "mod", "verify")
    products = []
    for name in TARGETS:
        if args.target in ("all", name):
            products.append(build(dest, name, host))
    if args.target in ("source", "all"):
        sources = files("README.md", "THIRD_PARTY_NOTICES.txt", ".gitignore", ".gitattributes",
                        "go.mod", "go.sum", "cmd/**/*.go", "internal/**/*.go", ".github/workflows/*.yml",
                        "docs/*.md", "examples/*.json", "scripts/*.py")
        products.append(archive(dest / f"bh-{VERSION}-source.zip",
                                [(f"bolt/{n}", data, mode) for n, data, mode in sources]))
    manifest = "".join(f"{sha256(f.read_bytes()).hexdigest()}  {f.name}\n" for f in sorted(products))
    (dest / "SHA256SUMS.txt").write_bytes(manifest.encode())


if __name__ == "__main__":
    main()
