"""Frozen eight-task protocol shared only by these new captures."""
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import os
from pathlib import Path
import resource
import sys


HERE = Path(__file__).resolve()
SCRIPTS = HERE.parents[3] / "scripts"
PEER = "8de03fc7cefc941ef758c63cf29e81221b050399ec6dece1e884ddfb63428d3a"
MODEL = "cc324af070c2ecbfd324a30884d2f951a7ff756aba85cb811a6ec436933bb046"
FIXTURE = "e94008f303aec2832f9578dab2c5715f2912695f80179295d02745e0300a2f82"
CPUS = [2, 3]
DRIVERS = {
    "local_transfer.py": "acf0f5d8ce205df325b1615741b72cefb01f7e7b5ac99380c6089412a046300e",
    "local_pi_transfer.py": "f75397e0f04460feac0cdb9a367ea150d6b52b1a8b823040c583f3a49eaa4c32",
    "bench_release_decodes.py": "741b3b793faf8c6b51b14cc74cf876252b2696fb959bb27bf0f6e877df97c20a",
}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def load(name):
    """Modify a private instance only. The historical modules keep their old identities."""
    path = SCRIPTS / name
    if digest(path) != DRIVERS[name]:
        raise ValueError("Changed transfer driver")
    spec = spec_from_file_location("_transfer10_" + path.stem, path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check(project):
    project.require(project.MODEL == MODEL and len(project.TRIALS) == 8
                    and project.sha(project.wire(project.CASES)) == FIXTURE
                    and digest(project.lab.PEER) == PEER, "Changed model, peer or projects")


def capture_host():
    if (not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode
            or sys.platform != "linux" or os.uname().machine != "x86_64"
            or sorted(os.sched_getaffinity(0)) != CPUS):
        raise ValueError("Use taskset -c 2,3 and isolated Python -IB on Linux x86-64")
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
