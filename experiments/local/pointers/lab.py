#!/usr/bin/env python3
"""Run a pinned variation on the marked-file study. Extract only the named, trusted Git objects."""
from contextlib import contextmanager
import io
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = "22da34acbdd349c6a0523182169af9c6b90b929a"
TOOLS = Path("experiments/local/marked")
FRESH = TOOLS.parent / "fresh-sandbox"
LAB = TOOLS.parent / "pointers"
FILES = [TOOLS/v for v in ("study.py", "decode.py", "adapter.py")]
FILES += [FRESH/v for v in ("run.py","worker.py","grade.py","cases.py")]
FILES += [Path("integrations/local")/v for v in ("chat.py","peer.py")]
FILES += [Path("scripts")/v for v in ("check_chat.py","check_statusline.py")]


@contextmanager
def prepare(holdout):
    suite = "pointer-holdout" if holdout else "marked-holdout"
    files = FILES + [TOOLS.parent/suite/k for k in ("cases.json","grade.py")]
    raw = subprocess.check_output(["git","archive","--format=tar",BASE,"--", *files], cwd=ROOT)
    with tempfile.TemporaryDirectory(prefix="bolt-pointers-", dir="/tmp") as tmp:
        root = Path(tmp)
        with tarfile.open(fileobj=io.BytesIO(raw),mode="r:") as archive:
            for name in files:
                part = archive.getmember(name.as_posix())
                if not part.isfile() or part.size > 512*1024:
                    raise ValueError("Unexpected Git input")
                dest = root / name
                dest.parent.mkdir(parents=True,exist_ok=True)
                dest.write_bytes(archive.extractfile(part).read())
        for name in ("choice.py","lab.py"):
            (root/TOOLS/name).write_bytes((HERE/name).read_bytes())
        subprocess.run(["git", "apply", "--whitespace=error", str(HERE/"method.patch")],
                       input=b"", check=True, cwd=root)
        if holdout:
            src = root / TOOLS / "study.py"
            text = src.read_text()
            for old,new in (
                    ('"marked-holdout"', '"pointer-holdout"'),
                    ("5d9bdc6438c5c727f550def4f2806cce31ca89b3eef033d6be2c1a62fb3cfa6b",
                     "e9a2f47b28a37e2447ea4e7f03a0033bb1132360daa001781026edf812d278ea"),
                    ("0ff28b2b7ffc9583bdc3c9ac919df65f2793365cffc0bb31f67e3260ae355b54",
                     "009789fad11be825d5dd5f2fa95bd160adfb8c6fb74d79927e4f645936295569")):
                if text.count(old)!=1:
                    raise ValueError("Missing binding")
                text=text.replace(old,new)
            src.write_text(text)
        yield root/TOOLS/"study.py"


def main():
    argv = sys.argv[1:]
    holdout = "--holdout" in argv
    if holdout:
        argv.remove("--holdout")
        if "--dev" in argv:
            raise ValueError("Choose only one suite")
    if not sys.flags.isolated or not sys.dont_write_bytecode or __debug__ is False:
        raise ValueError("Use python3 -IB")
    with prepare(holdout) as driver:
        result = subprocess.run([sys.executable,"-IB" if "--capture" in argv else "-ISB",driver,*argv],
                                env={"PATH":os.defpath,"LANG":"C.UTF-8"})
        return result.returncode


if __name__ == "__main__":
    sys.exit(main())
