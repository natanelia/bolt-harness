"""The local decoder study has a fresh permission boundary and a fixed offline driver."""
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

import check_release10 as gate


class LocalPrefix(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.release = gate.records(gate.LAB)

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "prefix"
        shutil.copytree(gate.LAB / "prefix", self.path)
        self.script = self.path / "scripted.jsonl"
        self.native = self.path / "paired.jsonl"

    def test_replay(self):
        data = gate.observation(self.release, "prefix", self.path, None)
        self.assertEqual(data["decoder_calls"], 72)
        self.assertFalse(data["provider_cache_observed"])
        self.assertEqual(data["breakdown"]["after_forget"]["hits"], 0)
        self.assertEqual(data["breakdown"]["changed"]["requests"], 12)
        self.assertEqual(data["retain"]["cached_input_tokens"] + data["retain"]["evaluated"],
                         data["retain"]["input_tokens"])
        self.assertFalse(data["bundled"])

    def test_missing_or_malformed_boundary(self):
        content = self.native.read_bytes()
        for invalid in (b'[]\n', content.rsplit(b"\n", 2)[0] + b"\n", self.script.read_bytes()):
            self.native.write_bytes(invalid)
            with self.assertRaises(ValueError):
                gate.prefix_check(self.release, self.path, None)
        self.native.write_bytes(content)
        self.script.write_bytes(self.script.read_bytes() + b" ")
        with self.assertRaises(ValueError):
            gate.prefix_check(self.release, self.path, None)

    def test_package_pin(self):
        header = json.loads(self.native.read_bytes().splitlines()[0])["config"]
        files = {gate.SERIES + "prefix/" + k.name: gate.sha(k.read_bytes()) for k in (self.native, self.script)}
        files.update(header["drivers"])
        bundle = SimpleNamespace(common=files)
        with self.assertRaises(ValueError):
            gate.prefix_check(self.release, self.path, bundle)
        files["integrations/local/peer.py"] = header["peer"]
        self.assertTrue(gate.prefix_check(self.release, self.path, bundle)["bundled"])
        del files[gate.SERIES + "prefix/scripted.jsonl"]
        with self.assertRaises(ValueError):
            gate.prefix_check(self.release, self.path, bundle)
