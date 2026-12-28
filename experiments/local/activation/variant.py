"""Build disposable local loaders for one pinned CPU model."""
import hashlib
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SCOPE = Path("integrations/local")
ARMS = ("released", "single", "mapped")
MODEL = "cc324af070c2ecbfd324a30884d2f951a7ff756aba85cb811a6ec436933bb046"
HASHES = {
    "released": ("e30588f0b52b2bdf6ce6f262ca5a3dede4c56d8c6f10f761f3cd5405301f9148",
                 "8de03fc7cefc941ef758c63cf29e81221b050399ec6dece1e884ddfb63428d3a"),
    "single": ("4cbccaf9cd1594d050e50595adf7bea385e3a8e21961b3f50cbb506a79b563c7",
               "6815ad820039c5df82c4388a61b5a2fc22b36047eb2ae4ea1e82d111f9fb17ae"),
    "mapped": ("4cbccaf9cd1594d050e50595adf7bea385e3a8e21961b3f50cbb506a79b563c7",
               "86b82ac62759ac7c4347400ea2782c53b3b4a8f9fdb1675ae9898d7a6067ffd9"),
}
FILES = ("chat.py", "peer.py")


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def digest(f):
    with f.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(folder, name):
    require(tuple(digest(folder / k) for k in FILES) == HASHES[name], "Changed loader")


def build(base, arm):
    """Apply only the chosen patches under a new directory, never in the checkout."""
    require(arm in ARMS, "Unknown trial")
    verify(ROOT / SCOPE, "released")
    base.mkdir(mode=0o700)
    folder = base / SCOPE
    folder.mkdir(mode=0o700, parents=True)
    for k in FILES:
        (folder / k).write_bytes((ROOT/SCOPE/k).read_bytes())
    for patch in ("verified.patch", "mapped.patch")[:ARMS.index(arm)]:
        subprocess.run(["git", "apply", "--whitespace=error", HERE / patch],
                       cwd=base, stdin=subprocess.DEVNULL, timeout=10, check=True)
    verify(folder, arm)
    return folder
