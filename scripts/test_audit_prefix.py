"""Permission replay must select the recorder for this release. No model required."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest

import audit_prefix as gate
import check_release11 as release

LAB = gate.ROOT / "experiments/local/permission-prefix"
OLD = gate.ROOT / "evidence/alpha10/prefix"
NEW = release.LAB / "prefix"


def replay(name, path):
    driver = LAB / gate.DRIVERS[name]
    return subprocess.run([sys.executable, "-ISB", driver, "--audit", path],
                          cwd=gate.ROOT, stdin=subprocess.DEVNULL, timeout=10, capture_output=True)


def encode(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


class PermissionControls(unittest.TestCase):
    def test_scripted_controls_cannot_claim_decoder_calls(self):
        result = replay(release.VERSION, NEW / "scripted.jsonl")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), dict(form="scripted", pairs=16, questions=18,
                                                         stable_envelopes=1, scripted_requests=36,
                                                         scopes=2, decoder_calls=0))

    def test_preserve_historical_script(self):
        self.assertEqual(replay("5.0.0-alpha.10", OLD / "scripted.jsonl").returncode, 0)
        for version, control in [(release.VERSION, OLD), ("5.0.0-alpha.10", NEW)]:
            with self.subTest(version=version):
                self.assertNotEqual(replay(version, control / "scripted.jsonl").returncode, 0)

    def test_tampered_inputs_even_with_new_digest(self):
        control = (NEW / "scripted.jsonl").read_bytes()
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "control.jsonl"
            for key in ("peer", "driver", "scope", "envelope"):
                with self.subTest(key=key):
                    header, *rows, tail = map(json.loads, control.splitlines())
                    if key == "driver":
                        del header["config"]["drivers"]["experiments/local/permission-prefix/preview11.py"]
                    elif key == "scope":
                        rows[-1]["epoch"] = 0
                    elif key == "peer":
                        header["config"]["peer"] = "e" * 64
                    else:
                        for row in rows:
                            row["prefix"] = "a" * 64
                    body = b"".join(map(encode, [header, *rows]))
                    path.write_bytes(body + encode(dict(tail, digest=hashlib.sha256(body).hexdigest())))
                    result = replay(release.VERSION, path)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse(result.stdout)
                    self.assertIn(b"Prefix observation failed", result.stderr)

    def test_cannot_substitute_an_older_paired_run(self):
        current = SimpleNamespace(version=release.VERSION, linux={"sha256": release.EXECUTABLE})
        with self.assertRaisesRegex(ValueError, "Wrong controller"):
            gate.prefix_check(current, OLD, None)
