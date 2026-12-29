#!/usr/bin/env python3
"""Check local NymCode CLI releases. No executable runs without --run-linux and a trusted --sha256.

    python3 -EsB scripts/check_package_examples.py "$LINUX_TAR" --siblings
    python3 -EsB scripts/check_package_examples.py "$LINUX_TAR" --sha256 "$TRUSTED" --run-linux

Use --siblings in the distribution directory to compare all seven CLI/source archives.
Use only a trusted build and an independently trusted checksum. The examples run on the host.
"""
import argparse
import io
import json
import os
from pathlib import Path
import platform
import posixpath
import re
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import zipfile

from package import (check_binary_source, checker_input, executable, inspect_native, package_version,
                     require, sha, source_fingerprint, universal)


LINUX = "linux-x86_64"
TARGETS = (LINUX, "linux-arm64", "macos-universal", "windows-x86_64", "windows-arm64")
PACKAGES = (*TARGETS, "all", "source")
BASE = "examples/checkout"
SOURCE = "shop/pricing.py"
PACK = "examples/addons/source.json"
SKILL = "integrations/addons/review-pricing/SKILL.md"
SERVER = "integrations/mcp/checkout.py"
HANDBOOK = "integrations/addons/handbook.py"
PROFILE = "integrations/addons/handbook.json"
REFERENCE = "integrations/addons/library/reference.py"
GUIDES = {"README.md", "docs/MCP_CLIENT.md", "docs/MCP_QUICKSTART.md", "docs/SKILLS.md",
          "docs/CODE_MODE.md", "docs/EXTENSIONS.md", "integrations/addons/library/README.md"}
CHECKOUT = {f"{BASE}/{f}" for f in (SOURCE, "shop/shipping.py", "acceptance.json", "tests/test_checkout.py")}
EXAMPLES = CHECKOUT | {PACK, SKILL, SERVER, HANDBOOK, PROFILE, REFERENCE}
REQUIRED = GUIDES | EXAMPLES | {"BUILD.json", "compare.sh", "docs/RUNNER.md", "docs/CHATGPT.md"}
MIB = 1 << 20
# Keep the command fixed here. A packaged guide is never executable input.
RULE_AND_TOTAL = ("code", "--base", BASE, "--read", SOURCE, "--extension", PACK, "--program", """
  const rule = await tools.extension({name:'source.definition',input:{query:'Vouchers are for'}});
  const total = await tools.read({path:rule.path,start:7,end:7});
  return {rule:rule,total:total};
""")


def suffix(target):
    return ".zip" if target.startswith("windows") or target in ("source", "all") else ".tar.gz"


def identify(path):
    for target in PACKAGES:
        tail = "-" + target + suffix(target)
        if path.name.endswith(tail):
            title = path.name[:-len(tail)]
            require(re.fullmatch(r"NymCode-[0-9][0-9a-z.-]*", title), "Unexpected release name")
            return title, target
    raise ValueError("Expected a standalone, combined or source NymCode CLI archive")


def binaries(target, command="nymcode"):
    names = {k: command + ".exe" if k.startswith("windows") else command for k in TARGETS}
    if target == "all":
        return {f"bin/{k}/{name}": k for k, name in names.items()}
    return {} if target == "source" else {names[target]: target}


def members(blob, target):
    """Inspect file entries directly. Never use extractall or create paths from input names."""
    if suffix(target) == ".zip":
        with zipfile.ZipFile(io.BytesIO(blob)) as archive:
            for item in archive.infolist():
                mode = item.external_attr >> 16
                require(item.orig_filename == item.filename and stat.S_ISREG(mode) and
                        item.compress_type == zipfile.ZIP_DEFLATED and not item.flag_bits & 1,
                        "Unexpected ZIP entry")
                with archive.open(item) as stream:
                    yield item.filename, stat.S_IMODE(mode), item.file_size, stream
    else:
        with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as archive:
            for item in archive:
                require(item.type == tarfile.REGTYPE and item.sparse is None and not item.linkname,
                        "Unexpected TAR entry")
                with archive.extractfile(item) as stream:
                    yield item.name, item.mode, item.size, stream


def native(key, data, identity):
    if key != "macos-universal":
        check_binary_source(data, identity)
        inspect_native(key, data)
        return
    slices = {}
    for i, name in enumerate(("macos-x86_64", "macos-arm64")):
        offset, size = struct.unpack_from(">II", data, 16 + i * 20)
        image = data[offset:offset + size]
        check_binary_source(image, identity)
        inspect_native(name, image)
        slices[name] = image
    require(data == universal(slices), "Wrong universal macOS package")


def inventory(blob, title, target):
    prefix = f"{title}-{target}/"
    brand = "Bolt" if title.startswith("Bolt-") else "NymCode"
    expected = binaries(target, "bh" if brand == "Bolt" else "nymcode")
    retained, common, seen = {}, {}, set()
    total = 0
    for stored, mode, size, stream in members(blob, target):
        name = stored.removeprefix(prefix)
        require(stored != name and re.fullmatch(r"[a-zA-Z0-9_./-]{1,512}", name)
                and all(part and not part.endswith(".") for part in name.split("/"))
                and name.lower() not in seen and len(seen) < 4096, "Invalid or duplicate package path")
        seen.add(name.lower())
        total += size
        require(0 <= size <= 32*MIB and total <= 256*MIB, "Oversized package contents")
        require(mode == (0o755 if executable(name) else 0o644), "Wrong archive permissions")
        data = stream.read(size + 1)
        require(len(data) == size, "Incomplete package member")
        if name not in expected:
            require(name.lower() not in ("nymcode", "nymcode.exe", "bh", "bh.exe") and not name.lower().startswith("bin/"),
                    "Unexpected CLI path")
            common[name] = sha(data)
        if name in expected or name in REQUIRED or checker_input(name):
            retained[name] = data
    missing = (REQUIRED | expected.keys()) - retained.keys()
    require(not missing, f"Missing package entries {sorted(missing)}")
    require(all(retained[name] for name in REQUIRED), "Empty packaged example or guide")
    for guide in GUIDES:
        for link in re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", retained[guide].decode()):
            if link.startswith("https://"):
                continue
            dest = posixpath.normpath(posixpath.join(posixpath.dirname(guide), link))
            require(dest in common or any(k.startswith(dest + "/") for k in common),
                    f"Broken local link in {guide}")
    build = json.loads(retained["BUILD.json"])
    version = package_version(retained)
    identity = source_fingerprint(retained)
    require(build["schema"] == "bolt.distribution/1" and build["version"] == version
            and type(build["checkpoint"]) is bool and build["checker_source"] == identity
            and title == f"{brand}-{version}" + ("-preview" if build["checkpoint"] else "")
            and set(build["executables"]) == set(TARGETS), "Wrong version or distribution identity")
    for meta in build["executables"].values():
        require(type(meta["bytes"]) is int and meta["bytes"] > 0 and re.fullmatch("[a-f0-9]{64}", meta["sha256"]),
                "Missing binary size or identity")
    for name, key in expected.items():
        data = retained[name]
        require(build["executables"][key] == {"bytes": len(data), "sha256": sha(data)},
                f"Wrong binary for {key}")
        native(key, data, identity)
    return common, retained


def terminal(output):
    event = json.loads(output)
    require(event["schema"] == "bolt.event/1" and event["event"] == "terminal"
            and event["status"] == "answered" and event["exit"] == 0, "Incomplete NymCode answer")
    return event["result"]


def snapshot(project):
    records = {}
    for path in project.rglob("*"):
        info = path.lstat()
        require(stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode), "Unexpected fixture entry")
        content = sha(path.read_bytes()) if stat.S_ISREG(info.st_mode) else None
        records[path.relative_to(project)] = (info.st_mode, info.st_ino, info.st_ctime_ns, content)
    return records


def smoke(files, version):
    modern = re.fullmatch(r"5\.0\.0-alpha\.([1-9][0-9]*)", version)
    has_profiles = modern is not None and int(modern[1]) >= 8
    with tempfile.TemporaryDirectory(prefix="nymcode example run ") as temp:
        home = Path(temp).resolve()
        root = home / "NymCode CLI"
        for name in EXAMPLES | {"nymcode"}:
            dest = root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(files[name])
        nymcode = root / "nymcode"
        nymcode.chmod(0o500)
        before = snapshot(root / BASE)
        env = dict(HOME=str(home), TMPDIR=str(home), PATH="", LANG="C.UTF-8", TERM="dumb")
        if "NYMCODE_MANAGED_POLICY" in os.environ:
            policy = os.environ["NYMCODE_MANAGED_POLICY"]
            require(os.path.isabs(policy), "Managed policy must be absolute for the temporary project")
            env["NYMCODE_MANAGED_POLICY"] = policy

        def run(*command):
            result = subprocess.run(command, cwd=root, env=env, stdin=subprocess.DEVNULL,
                                    capture_output=True, timeout=25)
            label = "nymcode " + command[1] if command[0] == nymcode else command[2].name
            require(result.returncode == 0 and not result.stderr,
                    f"Packaged example failed ({label}, exit {result.returncode})")
            return result.stdout

        def demo(script, *args):
            return run(sys.executable, "-ISB", root / script, nymcode, *args)

        preview_command = "addons" if has_profiles else "skills"
        preview = terminal(run(nymcode, preview_command, "--json", "--base", BASE, "--skill", SKILL,
                               "--extension", PACK, "--code-mode"))
        plan = preview["addons"]
        require([s["name"] for s in plan["skills"]] == ["review-pricing"] and plan["code_mode"] is True
                and [p["name"] for p in plan["extensions"]] == ["source"]
                and [tool["name"] for tool in preview["tools"]] == ["source.definition"],
                "Missing reviewed skill or extension")
        example = 'return await tools.extension({name:"source.definition", input:{query:"def invoice_total"}});'
        result = terminal(run(nymcode, "code", "--json", "--base", BASE, "--read", SOURCE,
                              "--extension", PACK, "--program", example))
        span = result["value"]
        require(result["advisory"] is True and result["calls"] == 3 and span["path"] == SOURCE
                and span["start"] == span["end"] == 4 and span["editable"] is False and span["span"]
                and span["text"] == "def invoice_total(items, voucher_cents):\n",
                "Wrong Code Mode definition or scope")
        if has_profiles:
            choices = run(nymcode, "extensions", "--print", "--base", BASE, "--extension", PACK)
            require(b"source.definition" in choices and b"--call" in choices and b"await tools." not in choices,
                    "Plain preview omitted callable names or exposed an implementation")
            direct = terminal(run(nymcode, "code", "--json", "--base", BASE, "--read", SOURCE,
                                  "--extension", PACK, "--call", "source.definition",
                                  "--input", '{"query":"def invoice_total"}'))
            require(direct["tool"] == "extension" and direct["name"] == "source.definition"
                    and direct["value"] == span and direct["revision"] == result["revision"]
                    and direct["calls"] == 2 and direct["advisory"] is True
                    and "code_mode" not in direct["addons"], "Wrong named extension result or grants")
            count = terminal(run(nymcode, "code", "--json", "--base", BASE, "--read", SOURCE,
                                 "--extension", PACK, "--call", "source.definition",
                                 "--input", '{"query":"voucher_cents"}'))
            require(count["calls"] == 1 and count["value"] == dict(matches=2),
                    "Ambiguous terms must not return a line")
            line = terminal(run(nymcode, "code", "--json", "--base", BASE, "--read", SOURCE,
                                "--program", "return await tools.read({path:'shop/pricing.py',start:7,end:7});"))
            require(line["value"]["text"] == files[f"{BASE}/{SOURCE}"].decode().splitlines(True)[6]
                    and line["value"]["editable"] is False, "Wrong shipping line in the quickstart")
            require(preview["tools"][0]["description"] == json.loads(files[PACK])["tools"][0]["description"],
                    "Missing extension input description")
            pair = terminal(run(nymcode, *RULE_AND_TOTAL, "--json"))
            rule, total = pair["value"]["rule"], pair["value"]["total"]
            require(pair["advisory"] is True and pair["revision"] == direct["revision"]
                    and pair["calls"] == 4 and rule["span"] and total["span"] and rule["span"] != total["span"]
                    and rule["path"] == total["path"] == SOURCE
                    and rule["editable"] is False and total["editable"] is False
                    and rule["start"] == rule["end"] == 5 and total["start"] == total["end"] == 7
                    and rule["text"] == files[f"{BASE}/{SOURCE}"].decode().splitlines(True)[4]
                    and total["text"] == line["value"]["text"], "Wrong voucher rule or calculation")
            created = terminal(run(nymcode, "session", "new", "--json", "--base", BASE, "--state", "demo-state"))
            listed = terminal(run(nymcode, "sessions", "--json", "--base", BASE, "--state", "demo-state"))
            require(listed["sessions"] == [dict(session=created["session"], turns=0, latest=None, recorded=None)]
                    and not listed["current"] and not listed["context_restored"],
                    "Quickstart session was missing or unexpectedly populated")
        require(json.loads(demo(SERVER, "--config")) == dict(command=str(nymcode), args=[
            "mcp", "--bare", "--base", str(root / BASE), "--read", SOURCE]), "Wrong server command")
        require(b"shop/pricing.py:7" in demo(SERVER), "Missing MCP server citation")
        require(json.loads(demo(HANDBOOK, "--probe"))["inventory"] == json.loads(files[PROFILE])["inventory"],
                "Changed handbook tool inventory")
        require(b"One MCP call, two cited source spans, zero model calls." in demo(HANDBOOK),
                "Missing MCP client evidence")
        reference = terminal(demo(REFERENCE, "--base", str(root / BASE), "--probe"))
        require([tool["name"] for tool in reference["tools"]] == ["reference.read"], "Wrong reference tool")
        if has_profiles:
            rule = home / "shipping rule.txt"
            rule.write_text("A voucher only covers merchandise.", encoding="utf-8")
            rule.chmod(0o600)
            match = terminal(demo(REFERENCE, "--base", str(root / BASE), "--check-profile",
                                  "--reference", str(rule)))
            require(match["profile_matches"] is True and match["tool_invoked"] is False
                    and match["selection"]["tool"] == "reference.read"
                    and match["selection"]["inventory"] == match["inventory"] == reference["inventory"],
                    "Reference preflight did not confirm the selected inventory")
        require(snapshot(root / BASE) == before, "Packaged checkout changed")


def check(path, digest=None, run_linux=False, siblings=False):
    title, first = identify(path)
    if run_linux:
        require(first == LINUX and sys.platform == "linux" and platform.machine() == "x86_64",
                "Execution requires the Linux x86-64 CLI on a native Linux x86-64 host")
        require(digest and re.fullmatch("[0-9a-f]{64}", digest), "Execution requires a trusted --sha256")
    order = [first] + ([key for key in PACKAGES if key != first] if siblings else [])
    reference = selected = None
    for target in order:
        src = path.with_name(f"{title}-{target}{suffix(target)}")
        require(src.is_file(), f"Missing CLI package for {target}")
        with src.open("rb") as stream:
            blob = stream.read(64*MIB + 1)
        require(len(blob) <= 64*MIB, "Oversized CLI package")
        if target == first and digest is not None:
            require(sha(blob) == digest, "Archive SHA-256 mismatch")
        common, data = inventory(blob, title, target)
        if target == first:
            reference = common
            if run_linux:
                # Only bytes already matched to the caller's digest can be executed.
                selected = {name: data[name] for name in EXAMPLES | {"nymcode"}}
                version = package_version(data)
        require(common == reference, f"Shared files differ in {target}")
        del blob, data
    if run_linux:
        smoke(selected, version)
    return order


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--siblings", action="store_true", help="Check all seven CLI/source archives together")
    parser.add_argument("--sha256", help="Expected lowercase SHA-256 for the specified archive")
    parser.add_argument("--run-linux", action="store_true", help="Run bundled local Linux x86-64 examples")
    args = parser.parse_args()
    try:
        order = check(args.archive, args.sha256, args.run_linux, args.siblings)
    except (OSError, EOFError, ValueError, KeyError, TypeError, IndexError, struct.error,
            tarfile.TarError, zipfile.BadZipFile, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"Package check failed. {error}\n")
    print("Checked " + ", ".join(order))
    if args.run_linux:
        print("Skill, Code Mode, extension, MCP server, handbook and reference probe passed. Checkout unchanged.")
    else:
        print("Read-only archive inspection. No packaged code ran.")


if __name__ == "__main__":
    main()
