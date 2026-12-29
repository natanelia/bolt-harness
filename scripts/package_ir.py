#!/usr/bin/env python3
"""Verify and assemble a release IR archive from one or more reviewed matrix captures."""
import argparse
import json
from pathlib import Path
import re
import shutil
import zipfile

from capture_ir import compatible_triple, zip_entry
from index_ir import index
from package import TARGETS, inspect_native, notices, require, sha, stream_digest


def check_manifest(header, row, raw):
    """Validate the link between build, controller, dependencies and native executable."""
    meta = row["llvm_ir"]
    label = row["label"]
    manifest = json.loads(raw)
    require(sha(raw) == meta["manifest_sha256"] and manifest["schema"] == "bolt.llvm/1"
            and manifest["revision"] == header["revision"] and manifest["profile"] == "release"
            and manifest["checkpoint"] is header["checkpoint"]
            and manifest["binary_sha256"] == row["sha256"]
            and manifest["target"] == row["target"] == TARGETS[label]
            and manifest["platform"] == label and manifest["controller"] in ("bh.ll", "nymcode.ll"),
            "LLVM manifest does not match the build")
    controller = manifest["controller"]
    entries = manifest["modules"]
    paths = {m["path"]:m for m in entries}
    require(len(paths) == len(entries) == meta["modules"] > 1 and controller in paths,
            "Incomplete or duplicate LLVM modules")
    for name, module in paths.items():
        require(re.fullmatch(controller[:-3] + r"[-a-zA-Z0-9_.]*\.ll",module["file"])
                and (name == controller or name == "modules/"+module["file"])
                and module["bytes"] > 0 and re.fullmatch("[0-9a-f]{64}",module["sha256"])
                and module["verified"] is True and module["verifier"] == "LLVMVerifyModule"
                and min(module["definitions"],module["declarations"]) >= 0
                and module["rustc"] == header["tools"]["compiler"] and module["llvm"] == meta["llvm"]
                and compatible_triple(row["target"],meta["triple"],module["target"]),
                "Unverified or inconsistent LLVM module")
    primary = paths[controller]
    require(primary["target"] == meta["triple"] and primary["sha256"] == meta["controller_sha256"] and primary["bytes"] == meta["controller_bytes"]
            and primary["definitions"] == meta["definitions"] > 0
            and primary["declarations"] == meta["declarations"], "Incorrect controller counts or digest")
    return paths


CORE_MANIFEST = "crates/nymcode-core/Cargo.toml"


def local_indexes(modules, with_core):
    """Map first-party modules to their independent, module-relative function indexes."""
    legacy = "bh.ll" in modules
    tables = {"bh.ll" if legacy else "nymcode.ll": "functions.tsv"}
    core = [name for name in modules if name.startswith("modules/bh.bolt_core-" if legacy else "modules/nymcode.nymcode_core-")]
    require(len(core) == int(with_core), "Expected one module per Bolt crate" if legacy else "Expected one module per NymCode crate")
    if core:
        path, = core
        prefix = r"modules/bh\.bolt_core" if legacy else r"modules/nymcode\.nymcode_core"
        crate = "bolt_core" if legacy else "nymcode_core"
        require(re.fullmatch(prefix + r"-[0-9a-f]+\." + crate + r"\.[0-9a-f]+-cgu\.0\.rcgu\.o\.rcgu\.ll",
                             path) and modules[path]["definitions"] > 0,
                "Missing definitions or unexpected module name for nymcode-core")
        tables[path] = "core-functions.tsv"
    return tables


def check_records(source, evidence, header, rows):
    """Require the exact per-target records needed to read back a paired CLI and IR release."""
    require([row["label"] for row in rows] == list(TARGETS)
            and all("llvm_ir" in row for row in rows),
            "Expected the combined six-target capture from package_ir.py")
    directory = evidence.removesuffix("platforms/") + "ir/"
    for row in rows:
        path = directory + row["label"] + ".json"
        require(path in source, "Missing committed LLVM manifest " + path)
        modules = check_manifest(header, row, source[path])
        local_indexes(modules, CORE_MANIFEST in source or "crates/bolt-core/Cargo.toml" in source)


def gather(captures):
    header, builds, inputs = None, {}, None
    for root in captures:
        current, *rows = map(json.loads,(root/"builds.jsonl").read_bytes().splitlines())
        revision = (root/"revision").read_text().strip()
        source = {p.relative_to(root/"src"):sha(p.read_bytes()) for p in (root/"src").rglob("*")
                  if p.is_file() and not p.is_symlink()}
        if header is None:
            header, inputs = current, source
        require(header == current and header["schema"] == "bolt.build/1" and source == inputs and inputs
                and re.fullmatch("[0-9a-f]{40}",revision) and revision == header["revision"] and rows,
                "Build sources, compiler, profile or revision differ")
        for row in rows:
            label, target = row["label"], row["target"]
            require(label not in builds and target == TARGETS[label] and row["exit"] == 0
                    and row["image_override"] is None, "Duplicate, unsuccessful or unexpected target")
            binary = root/"bin"/target/("nymcode.exe" if "windows" in target else "nymcode")
            data = binary.read_bytes()
            require(row["sha256"] == sha(data) and len(data) == row["bytes"] and
                    all(row[k] == v for k,v in inspect_native(label,data).items()), "Wrong executable")
            archive = root/"ir"/(label+".zip")
            with archive.open("rb") as f:
                require(stream_digest(f) == row["llvm_ir"]["sha256"],"LLVM capture digest mismatch")
            builds[label] = row, binary, archive
    require(builds.keys() == TARGETS.keys(),"Need all six supported targets")
    return header, builds


def collect(captures, zig, out):
    header, builds = gather(captures)
    extra = notices(zig)
    out.mkdir(mode=0o700,parents=True,exist_ok=False)
    shutil.copytree(captures[0]/"src",out/"src",symlinks=True)
    (out/"revision").write_text(header["revision"]+"\n",encoding="ascii")
    (out/"ir").mkdir(mode=0o700)
    lines = [header, *[builds[name][0] for name in TARGETS]]
    trace = b"".join((json.dumps(row,sort_keys=True)+"\n").encode() for row in lines)
    (out/"builds.jsonl").write_bytes(trace)
    extra["builds.jsonl"] = trace
    with_core = (out/"src"/CORE_MANIFEST).is_file()
    core_help = ("core-functions.tsv addresses the separate modules/nymcode.nymcode_core-*.ll module.\n"
                 if with_core else "")
    extra["README.txt"] = (
        "NymCode release LLVM IR\n\n"
        "Open <platform>/nymcode.ll for the optimized Rust controller.\n"
        "functions.tsv lists the inclusive line numbers and zero-based byte ranges within nymcode.ll.\n"
        f"{core_help}The modules/ directory contains the remaining ThinLTO outputs.\n"
        "Each IR.json lists file digests, verifier, target, counts and native binary digest.\n"
        "builds.jsonl includes the digest of each original per-target capture ZIP.\n"
        "The files here are decompressed and repacked under the platform directory.\n"
        "Use the matching LLVM release listed in IR.json. No linking is required for inspection.\n"
        "Verification checks LLVM structure. It does not establish behavior or native OS support.\n"
        "Build revision "+header["revision"]+"\n").encode()
    path = out/"all-llvm-ir.zip"
    digests = {}
    with zipfile.ZipFile(path,"x") as bundle:
        for name,body in sorted(extra.items()):
            bundle.writestr(zip_entry(name),body)
            digests[name] = sha(body)
        for label in TARGETS:
            row, binary, archive = builds[label]
            copy = out/"bin"/row["target"]/binary.name
            copy.parent.mkdir(parents=True,mode=0o700)
            shutil.copy(binary,copy)
            with zipfile.ZipFile(archive) as src:
                raw = src.read("IR.json")
                modules = check_manifest(header,row,raw)
                require(len(src.namelist()) == len(modules)+1
                        and set(src.namelist()) == modules.keys()|{"IR.json"}, "Missing module or extra entry")
                (out/"ir"/(label+".json")).write_bytes(raw)
                for name,m in sorted(modules.items()):
                    dest = label+"/"+name
                    require(src.getinfo(name).file_size == m["bytes"],"Wrong IR length")
                    with src.open(name) as reader,bundle.open(zip_entry(dest),"w") as writer:
                        shutil.copyfileobj(reader,writer,1024*1024)
                    digests[dest] = m["sha256"]
                for module, filename in local_indexes(modules, with_core).items():
                    with src.open(module) as stream:
                        table = index(stream, modules[module]["definitions"])
                    dest = label+"/"+filename
                    bundle.writestr(zip_entry(dest), table)
                    digests[dest] = sha(table)
                bundle.writestr(zip_entry(label+"/IR.json"),raw)
                digests[label+"/IR.json"] = sha(raw)
                print(label,len(modules),"modules",row["llvm_ir"]["definitions"],"controller definitions",flush=True)
    with zipfile.ZipFile(path) as bundle:
        require(len(bundle.namelist()) == len(digests) and set(bundle.namelist()) == digests.keys(),
                "Incomplete IR bundle")
        for name,digest in digests.items():
            with bundle.open(name) as entry:
                require(stream_digest(entry) == digest,"IR bundle data mismatch in "+name)
    with path.open("rb") as stream:
        print(path.name,path.stat().st_size,stream_digest(stream))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture",type=Path,required=True,action="append",help="Matrix capture. Repeat for split builds.")
    parser.add_argument("--zig",type=Path,required=True,help="Zig distribution containing license notices")
    parser.add_argument("--out",type=Path,required=True,help="Fresh directory for IR archive and combined CLI capture")
    args = parser.parse_args()
    collect(args.capture,args.zig,args.out)
