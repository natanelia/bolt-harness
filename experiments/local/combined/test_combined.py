"""Verify the loader used by the combined launcher, including failed loads and cancellation."""
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent/"activation")]
import candidate
import test_variant as controls


class Combined(controls.Loader):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(dir="/tmp")
        cls.addClassCleanup(tmp.cleanup)
        cls.root = candidate.materialize(Path(tmp.name)/"bundle")
        cls.folder = cls.root/candidate.LOCAL
        if candidate.hashes(cls.root) != candidate.sources()["candidate"]:
            raise ValueError("Unexpected launcher inputs")

    def prepare(self, choice):
        self.assertEqual(choice, "single")
        self.peer = controls.fetch(self.folder/"peer.py")
        self.chat = controls.fetch(self.folder/"chat.py")
        self.pending = self.chat.LazyModel(self.peer, self.fd, self.model,
                                           SimpleNamespace(reuse_prefix=False, guided=False, threads=2))

    # The mapped-only treatment remains experimental. Its two tests
    # do not describe the options in the proposed build.
    test_mapping_applies_to_one_instance = None
    test_reject_unsupported_cpu_route = None

    def test_one_full_hash_per_activation(self):
        from unittest.mock import patch
        import hashlib
        actual = hashlib.sha256
        observed = []

        class Counter:
            def __init__(self):
                self.inner = actual()
                self.bytes = 0
                observed.append(self)

            def update(self, data):
                self.inner.update(data)
                self.bytes += len(data)

            def hexdigest(self):
                return self.inner.hexdigest()

        with patch.object(self.peer.hashlib, "sha256", Counter):
            self.start()
            self.start()
        self.assertEqual([digest.bytes for digest in observed], [len(self.data)])

    def test_single_verification_checks_during_large_read(self):
        points = []

        def check():
            points.append(self.init)
        self.check = check
        self.start()
        self.assertGreaterEqual(points.count(0), 3)

    def test_cannot_reuse_the_installation_path(self):
        with self.assertRaises(FileExistsError):
            candidate.materialize(self.root)

    def test_both_pins_at_boundary(self):
        self.assertEqual(candidate.sha(self.folder/"peer.py"),
                         "6815ad820039c5df82c4388a61b5a2fc22b36047eb2ae4ea1e82d111f9fb17ae")
        self.assertEqual(candidate.sha(self.folder/"chat.py"),
                         "d0916d33e7b8b43fadab7cf7d332a3d308349fe4fb67b160cb8c2f8f6633f096")


if __name__ == "__main__":
    unittest.main()
