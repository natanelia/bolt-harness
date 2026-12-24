"""Collect the LLVM modules emitted in one fresh Cargo target directory."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import zipfile

from package import require, stream_digest
from verify_ir import verify


def zip_entry(name):
    entry = zipfile.ZipInfo(name)
    entry.compress_type = zipfile.ZIP_DEFLATED
    entry.external_attr = 0o100644 << 16
    return entry


def capture_ir(release, archive, revision, label, target, binary_sha, checkpoint):
    """Verify the actual ThinLTO modules from the executable build, one at a time."""
    modules, paths = [], set()
    archive.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    primary = None
    with zipfile.ZipFile(archive, "x") as z:
        for path in sorted(release.rglob("bh*.ll")):
            require(not path.is_symlink() and re.fullmatch(r"[-a-zA-Z0-9_.]+",path.name),
                    "Unexpected LLVM module path")
            with path.open("rb") as source:
                head = source.read(256)
            controller = re.search(rb'(?m)^source_filename = "bh\.[a-f0-9]+-cgu\.\d+"$', head)
            name = "bh.ll" if controller else "modules/"+path.name
            require(name not in paths, "Duplicate LLVM module")
            paths.add(name)
            row = verify(path,dependency=not controller)
            row["path"] = name
            modules.append(row)
            if controller:
                primary = row
            with path.open("rb") as src, z.open(zip_entry(name),"w") as dst:
                shutil.copyfileobj(src,dst)
        require(primary and len(modules)>1, "Expected a controller module and ThinLTO dependencies")
        require(all(m["llvm"]==primary["llvm"] and m["target"]==primary["target"] for m in modules),
                "Incompatible modules in LLVM capture")
        manifest = dict(schema="bolt.llvm/1", revision=revision, platform=label, target=target,
                        profile="release", checkpoint=checkpoint, binary_sha256=binary_sha,
                        controller="bh.ll", modules=modules)
        encoded = (json.dumps(manifest,sort_keys=True,indent=2)+"\n").encode()
        z.writestr(zip_entry("IR.json"),encoded)
    with zipfile.ZipFile(archive) as z:
        require(set(z.namelist())==paths|{"IR.json"} and z.read("IR.json")==encoded,"IR manifest mismatch")
        for row in modules:
            with z.open(row["path"]) as src:
                require(stream_digest(src)==row["sha256"],"IR module mismatch")
    with archive.open("rb") as src:
        sha = stream_digest(src)
    return dict(modules=len(modules),llvm=primary["llvm"],triple=primary["target"],
                sha256=sha,manifest_sha256=hashlib.sha256(encoded).hexdigest(),
                controller_sha256=primary["sha256"],controller_bytes=primary["bytes"],
                definitions=primary["definitions"],declarations=primary["declarations"])
