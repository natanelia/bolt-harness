#!/usr/bin/env python3
"""Read back trusted, locally built NymCode CLI and LLVM archives with rustc's matching LLVM."""
import argparse
import json
from pathlib import Path
import re
import shutil
import struct
import tempfile
import zipfile

from index_ir import index
from package import (TARGETS, check_smoke, checker_input, controller_identity, inspect_native,
                     package_version, platform_dir, require, sha, stream_digest)
from package_ir import CORE_MANIFEST, check_manifest, local_indexes
from verify_ir import verify


# A release inventory check. The login, signed-out trace and guest fixtures
# separately exercise behavior. String presence alone cannot establish it.
DIRECT_MARKERS = (
    "dynamic_agent_client", "chatgpt.tokens.use.direct",
    "https://auth.openai.com/api/accounts/authorize",
    "https://auth.openai.com/.well-known/jwks.json",
    "https://auth.openai.com/api/accounts/oauth/token",
    "https://auth.openai.com/api/accounts/oauth/revoke",
    "https://api.openai.com/v1/models", "https://api.openai.com/v1/responses",
)
PLATFORM_MARKERS = {
    "linux": ("/usr/bin/secret-tool","/usr/bin/xdg-open"),
    "macos": ("SecKeychainAddGenericPassword","SecKeychainFindGenericPassword",
              "SecKeychainItemFreeContent","/usr/bin/open"),
    "windows": ("CryptProtectData","CryptUnprotectData","ShellExecuteW"),
}


def check_provider(platform,binary):
    local = PLATFORM_MARKERS[platform.split("-")[0]]
    require(all(name.encode() in binary for name in (*DIRECT_MARKERS,*local)),
            "Missing production endpoint, browser or credential-store marker on "+platform)
    require(all(x not in binary for x in (b"BOLT_UNIT_PORT",b"BOLT_UNIT_ARGS",b"BOLT_TEST_CHAT_PORT",b"BOLT_TEST_CONVERSE_PORT",
                                         b"NYMCODE_UNIT_PORT",b"NYMCODE_UNIT_ARGS",
                                         b"NYMCODE_TEST_CHAT_PORT",b"NYMCODE_TEST_CONVERSE_PORT",
                                         b"isolated_broker_process",b"temporary-fixture")),
            "Test-only provider marker in release build")
    return dict(endpoints=6,local=list(local),test_markers=False)


def executables(cli, prefix, build, command="nymcode"):
    bodies = {}
    for name,record in build["executables"].items():
        path = prefix+"bin/"+name+"/"+command+(".exe" if name.startswith("windows") else "")
        data = cli.read(path)
        require(sha(data)==record["sha256"] and len(data)==record["bytes"],"Wrong executable digest")
        if name!="macos-universal":
            bodies[name] = data
            continue
        require(struct.unpack_from(">II",data)==(0xCAFEBABE,2),"Expected a two-slice macOS executable")
        previous = 48
        for i in range(2):
            cpu,_,offset,length,align = struct.unpack_from(">5I",data,8+20*i)
            require(align==14 and offset%16384==0 and offset>=previous and 0<length<=len(data)-offset,
                    "Invalid slice size or alignment")
            arch = {0x100000C:"arm64",0x1000007:"x86_64"}[cpu]
            bodies["macos-"+arch] = data[offset:offset+length]
            previous = offset+length
    require(set(bodies)==set(TARGETS),"Missing platform binary")
    return bodies


def check_source(cli, prefix, build, binaries):
    """Recompute the receipt identity from archived source, independently of BUILD.json."""
    require(build["schema"] == "bolt.distribution/1" and type(build["checkpoint"]) is bool
            and all(re.fullmatch("[0-9a-f]{40}", build[k]) for k in ("source_revision", "build_revision")),
            "Invalid distribution metadata")
    source = {}
    for path in cli.namelist():
        if path.startswith(prefix) and checker_input(name := path[len(prefix):]):
            source[name] = cli.read(path)
    version = package_version(source)
    require(version == build["version"], "Package version differs from the archived controller")
    # These two archived previews shipped the lane fixtures as examples,
    # before the checker itself started compiling them into its identity.
    if version in ("5.0.0-alpha.5", "5.0.0-alpha.6") and CORE_MANIFEST not in source:
        source = {k: v for k, v in source.items() if not k.startswith("tests/fixtures/lanes/")}
    image, identity, checker = controller_identity(source, binaries, build["checkpoint"])
    require(build["checker_source"] == identity and build["checker"] == checker
            and build.get("guest_image", image) == image, "Packaged checker or guest identity mismatch")


def check_index(path,table,count):
    with path.open("rb") as stream:
        require(index(stream,count)==table,"Wrong function index")
        for line in table.decode().splitlines()[1:]:
            _,_,offset,length,_,symbol = line.split("\t")
            stream.seek(int(offset))
            first = stream.readline()
            require(first.startswith(b"define ") and b"@"+symbol.encode()+b"(" in first,
                    "Function header does not match its index")
            end = int(offset)+int(length)
            stream.seek(end-min(4,int(length)))
            require(stream.read(min(4,int(length))).rstrip().endswith(b"}"),"Wrong definition end")


def check_tables(ir, platform, modules, with_core):
    tables = local_indexes(modules, with_core)
    actual = {n for n in ir.namelist() if n.startswith(platform+"/") and n.endswith(".tsv")}
    require(actual == {platform+"/"+f for f in tables.values()}, "Mismatched index inventory")
    return tables


def target(platform,work,ir,header,row,raw,binary,with_core):
    require(sha(binary)==row["sha256"] and len(binary)==row["bytes"] and
            all(row[k]==v for k,v in inspect_native(platform,binary).items()),"Native executable differs from build")
    modules = check_manifest(header,row,raw)
    actual = {n for n in ir.namelist() if n.startswith(platform+"/") and n.endswith(".ll")}
    require(actual=={platform+"/"+k for k in modules},"Mismatched module inventory")
    tables = check_tables(ir, platform, modules, with_core)
    for key,expected in modules.items():
        name = platform+"/"+key
        require(ir.getinfo(name).file_size==expected["bytes"],"Wrong module size")
        # One fixed temporary path. Never extract an archive-supplied pathname.
        with ir.open(name) as src, work.open("wb") as dst:
            shutil.copyfileobj(src,dst,1024*1024)
        result = verify(work,dependency=key!="nymcode.ll")
        require(all(expected[k]==v for k,v in result.items() if k!="file"),
                "LLVM verifier or digest differs from the capture")
        if key in tables:
            check_index(work, ir.read(platform+"/"+tables[key]), expected["definitions"])
    counts = {key: modules[key]["definitions"] for key in tables}
    return dict(modules=len(modules), indexed=sum(counts.values()), indexes=counts,
                provider_markers=check_provider(platform,binary),
                binary_sha256=row["sha256"],primary_sha256=modules["nymcode.ll"]["sha256"],
                verified=True,ir_bytes=sum(r["bytes"] for r in modules.values()))


def readback(archive,modules):
    sums = {}
    for path in (archive,modules):
        with path.open("rb") as stream:
            sums[path] = stream_digest(stream)
        require(sums[path]+"  "+path.name in (path.parent/"SHA256SUMS").read_text().splitlines(),
                "Missing or different ZIP checksum")
    outputs = {}
    with tempfile.TemporaryDirectory(prefix="nymcode-readback-") as tmp, \
            zipfile.ZipFile(archive) as cli,zipfile.ZipFile(modules) as ir:
        for bundle in (cli,ir):
            require(len(bundle.namelist())==len(set(bundle.namelist())),"Duplicate ZIP entries")
        prefix = archive.stem+"/"
        build = json.loads(cli.read(prefix+"BUILD.json"))
        reports = platform_dir(build["version"], build["checkpoint"])
        require(build["platform_evidence"] == reports, "Evidence belongs to another release")
        evidence = prefix + reports.removesuffix("platforms/")
        trace = ir.read("builds.jsonl")
        require(cli.read(evidence+"platforms/builds.jsonl")==trace,"Different CLI and IR builds")
        header,*rows = map(json.loads,trace.splitlines())
        require(header["schema"] == "bolt.build/1" and header["revision"] == build["build_revision"]
                and header["checkpoint"] is build["checkpoint"] and [r["label"] for r in rows] == list(TARGETS)
                and all(r["exit"] == 0 and r["image_override"] is None for r in rows),
                "Different revision, profile or platform set")
        binaries = executables(cli,prefix,build)
        check_source(cli, prefix, build, binaries)
        with_core = prefix+CORE_MANIFEST in cli.namelist()
        scripts = {"scripts/smoke.sh": cli.read(prefix+"scripts/smoke.sh")}
        for row in rows:
            label = row["label"]
            if not label.startswith("macos"):
                path = reports + label + ".txt"
                check_smoke({**scripts, path: cli.read(prefix+path)}, build["version"],
                            build["checkpoint"], label, sha(binaries[label]))
            raw = ir.read(label+"/IR.json")
            require(cli.read(evidence+"ir/"+label+".json")==raw,"Different module records")
            r = outputs[label] = target(label,Path(tmp)/"module.ll",ir,header,row,raw,binaries[label],with_core)
            print(label,r["modules"],"modules and",r["indexed"],"definitions verified",flush=True)
    return dict(schema="bolt.llvm.readback/1",build=build["build_revision"],source=build["source_revision"],
                version=build["version"],checker=build["checker"],checker_source=build["checker_source"],
                ir_zip_sha256=sums[modules],cli_zip_sha256=sums[archive],verifier="LLVMVerifyModule",
                compiler=header["tools"]["compiler"],llvm=rows[0]["llvm_ir"]["llvm"],targets=outputs,
                total_modules=sum(r["modules"] for r in outputs.values()),
                total_ir_bytes=sum(r["ir_bytes"] for r in outputs.values()),
                total_indexed=sum(r["indexed"] for r in outputs.values()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cli",type=Path,help="All-platform preview ZIP, with adjacent SHA256SUMS")
    parser.add_argument("ir",type=Path,help="All-target release IR ZIP, with adjacent SHA256SUMS")
    parser.add_argument("--out",type=Path,required=True)
    args = parser.parse_args()
    report = readback(args.cli,args.ir)
    with args.out.open("x",encoding="utf-8") as dest:
        dest.write(json.dumps(report,indent=2,sort_keys=True)+"\n")


if __name__=="__main__":
    main()
