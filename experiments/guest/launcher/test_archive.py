#!/usr/bin/env python3
"""Public launcher records must round trip byte for byte without private state."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from archive import NAMES, Invalid, decode, encode


class Archive(unittest.TestCase):
    def setUp(self):
        self.data = {n: "" if n.endswith(".stderr") else '[1, "·"]\r\n' for n in NAMES}

    def test_exact_public_set(self):
        self.assertEqual(len(self.data), 241)
        self.assertEqual(decode(encode(self.data)), self.data)
        for name in ("../outside", "0-per_task/state/a.bolt", "0-per_task/run.stderr"):
            with self.subTest(name=name), self.assertRaises(Invalid):
                decode(encode({**self.data, name: "unexpected"}))

    def test_empty_stderr_is_required(self):
        del self.data["0-per_check/run.stderr"]
        with self.assertRaises(Invalid):
            decode(encode(self.data))

    def test_duplicate_streams(self):
        body = encode(self.data)
        with self.assertRaises(Invalid):
            decode(b'{"results.jsonl":"discarded",' + body[1:])


if __name__ == "__main__":
    unittest.main()
