#!/usr/bin/env python3
"""Offline negative controls. Nothing here starts Bolt or a peer."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import walk


class Identity(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name)
        self.dest = self.root/"package"
        self.dest.mkdir()
        self.changes = [dict(path=str(self.root/s.name), name=s.alias, seal=str(i)*64,
                             patch_bytes=len(s.diff()), before=s.manifest(False), after=s.manifest(True))
                        for i, s in enumerate(walk.SOURCES, 1)]
        body = dict(changes=self.changes, patch=walk.PATCH, edits=1, runs=[])
        wire = json.dumps(body, separators=(",", ":")).encode()
        self.digest = walk.case.digest("bolt.sandbox.private/1", wire)
        self.task = "1"*32
        self.manifest = walk.expected_manifest(self.root, self.task, self.digest, self.changes)

    def validate(self, patch=walk.PATCH, stale_preview=False):
        # Regenerate the package seal after each mutation. Independent review
        # and file checks must still catch any changed destination or body.
        text, manifest = patch.encode(), walk.encode(self.manifest)
        seal = walk.case.digest("bolt.sandbox.export/1", text, manifest).encode()
        (self.dest/"change.patch").write_bytes(text)
        (self.dest/"sandbox.json").write_bytes(manifest)
        (self.dest/"COMPLETE").write_bytes(seal)
        preview = str(self.dest).encode() + (b"0"*64 if stale_preview else seal)
        walk.check_package(self.dest, self.root, self.task, self.digest, self.changes, preview, seal)

    def test_complete_package_and_mutations(self):
        self.validate()
        with self.assertRaises(ValueError):
            self.validate(stale_preview=True)
        with self.assertRaises(ValueError):
            self.validate(walk.PATCH.replace("+PRICE = 12", "+PRICE = 19"))
        with self.assertRaises(ValueError):
            self.validate(walk.PATCH.replace("folder1", "folder2"))
        self.manifest["task"] = "2"*32
        with self.assertRaises(ValueError):
            self.validate()

    def test_swapped_paths_or_seal(self):
        for key in ("path", "name", "seal", "before", "after"):
            changes = copy.deepcopy(self.changes)
            changes[0][key], changes[1][key] = changes[1][key], changes[0][key]
            with self.assertRaises(ValueError):
                walk.expected_manifest(self.root, self.task, self.digest, changes)

    def test_same_basename_distinct_paths(self):
        labels = [s.spelling(self.root) for s in walk.SOURCES]
        self.assertEqual(len(set(labels)), 3)
        self.assertTrue(labels[0].startswith("@/"))
        self.assertTrue(labels[1].startswith('@"~/Shared Rules/'))
        self.assertTrue(labels[2].startswith("@../../"))
        self.assertTrue(all(s.spelling(self.root, again=True) != first
                            for s, first in zip(walk.SOURCES, labels, strict=True)))

    def test_no_private_answer_after_downgrade(self):
        self.assertEqual(walk.narrow(dict(recent=[]))["path"], "rules.py")
        for marker in ("~/Shared Rules/", "../../services", "folder3/rules.py", "PRICE = 12",
                       walk.RESPONSES["follow"]):
            with self.assertRaises(ValueError):
                walk.narrow(dict(recent=[], conversation=[marker]))


if __name__ == "__main__":
    unittest.main()
