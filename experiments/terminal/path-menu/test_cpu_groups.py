"""Corruption, resealing and mixing the CPU clocks cannot replace paired traces."""
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from cpu_groups import audit, encode


class Cpu(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "record.json"
        shutil.copyfile(HERE / "clock-a.jsonl", self.path.with_suffix(".jsonl"))
        self.data = json.loads((HERE / "clock-a.json").read_bytes())
        self.data.pop("sha256")

    def write(self):
        tag = hashlib.sha256(encode(self.data)).hexdigest()
        self.path.write_bytes(encode(dict(**self.data, sha256=tag)))

    def test_audit(self):
        self.write()
        result = audit(self.path)
        self.assertEqual(result["n"], 100)
        self.assertEqual(set(result["group_cpu_ms"]), {"first", "candidate"})

    def test_wrong_pair(self):
        self.write()
        shutil.copyfile(HERE / "clock-b.jsonl", self.path.with_suffix(".jsonl"))
        with self.assertRaisesRegex(ValueError, "Mismatched"):
            audit(self.path)

    def test_missing_trial(self):
        self.data["cpu_ns"].pop()
        self.write()
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            audit(self.path)

    def test_backwards(self):
        self.data["cpu_ns"][3][2] = 0
        self.write()
        with self.assertRaisesRegex(ValueError, "counter mismatch"):
            audit(self.path)

    def test_wrong_arm(self):
        self.data["cpu_ns"][1][1] = "first"
        self.write()
        with self.assertRaisesRegex(ValueError, "counter mismatch"):
            audit(self.path)

    def test_impossible_cpu(self):
        self.data["cpu_ns"][1][-1] += 100_000_000
        self.write()
        with self.assertRaisesRegex(ValueError, "contradicts"):
            audit(self.path)


if __name__ == "__main__":
    unittest.main()
