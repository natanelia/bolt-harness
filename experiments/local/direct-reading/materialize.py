"""Build a research copy from the pinned sources. Never edit the product or an existing install."""
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = "c637d852162739bb023e2ea4219f7809dbd13360"
CHAT = "a1a93f9950586b637fae626b53e0b621525f38b34aa1b7d96ae177d8da003c8d"
PEER = "dbe827527d3f0f05191ef0d0e5703ea3f7e382ba8abeea07dea44444c937da48"
TERMINAL = "d144fa43158cc59c3a1118e4da124da20fbb8dfb75962005a26f8ef369493da9"


def load(path):
    return subprocess.check_output(["git", "show", BASE + ":integrations/local/" + path],
                                   cwd=ROOT, timeout=12, env=dict(os.environ, GIT_NO_LAZY_FETCH="1"))


def create(original):
    assert sha256(original).hexdigest() == CHAT
    new = (HERE/"choice.py").read_bytes()
    fn = b"def at_decoder("
    hook = b"        return call(permitted(peer, request, guided), checkpoint)"
    binding = (b"        reduced = permitted(peer, request, guided)\n"
               b"        if guided:\n"
               b"            return call(reduced, checkpoint)\n"
               b"        return select_answer(peer, call, request, reduced, checkpoint)")
    assert original.count(fn) == original.count(hook) == 1
    content = original.replace(hook, binding).replace(fn, new+b"\n\n"+fn)
    compile(content, "chat.py", "exec")
    return content


def main():
    assert __debug__ and sys.flags.isolated and sys.dont_write_bytecode and len(sys.argv) == 3
    out = Path(sys.argv[1]).absolute()
    binary = Path(sys.argv[2]).read_bytes()
    assert sha256(binary).hexdigest() == TERMINAL
    os.umask(0o077)
    out.mkdir(mode=0o700)
    (out/"bh").write_bytes(binary)
    (out/"bh").chmod(0o500)
    folder = out/"integrations/local"
    (folder/"native/src").mkdir(parents=True)
    for name in ("checks.rs", "main.rs", "setup.rs", "supervision.rs"):
        file = "native/src/" + name
        (folder/file).write_bytes(load(file))
    for file in ("native/Cargo.toml", "native/Cargo.lock", "peer.py"):
        (folder/file).write_bytes(load(file))
    assert sha256((folder/"peer.py").read_bytes()).hexdigest() == PEER
    script = create(load("chat.py"))
    (folder/"chat.py").write_bytes(script)
    print(sha256(script).hexdigest())


if __name__ == "__main__":
    main()
