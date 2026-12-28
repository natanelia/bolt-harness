"""Load the proposed peer only from a private disposable copy."""
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = ROOT / "integrations/local/peer.py"
PEER = "8de03fc7cefc941ef758c63cf29e81221b050399ec6dece1e884ddfb63428d3a"
CANDIDATE = "aba6d2f52d8c2eb9802e960e63335fe0c4d9b6dd2aa05f6a274d6ce1a3e9beaa"


def load():
    original = SOURCE.read_bytes()
    if sha256(original).hexdigest() != PEER:
        raise ValueError("Review the new local peer before replay")
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        target = Path(tmp) / "peer.py"
        target.write_bytes(original)
        subprocess.run(["patch", "-s", "-F0", "peer.py"], input=(HERE / "peer.patch").read_bytes(),
                       check=True, cwd=tmp, timeout=5)
        if sha256(target.read_bytes()).hexdigest() != CANDIDATE:
            raise ValueError("The proposed peer changed")
        spec = importlib.util.spec_from_file_location("candidate_peer", target)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


def controller():
    return json.loads((HERE / "controller.json").read_bytes())


def actions(schema, op):
    return [b["properties"] for b in schema["properties"]["action"]["anyOf"]
            if b["properties"]["op"]["enum"] == [op]]
