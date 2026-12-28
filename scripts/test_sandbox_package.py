"""Exercise the cross-folder demo's independent package reader against bad packages."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import check_sandbox as case


class PrivateDiff(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.package = self.root / "review"
        self.package.mkdir()
        self.patch = b""
        self.task = "1" * 32
        self.record = {"sandboxed": {"digest": "d" * 64}}
        self.mapping = dict(schema="bolt.sandbox.export/1", task=self.task, verified=False, host_changes=False,
                            paths="private copies", changes=[], report_digest="d"*64)
        self.pair("project/total.py", "project/total.py", case.ENTRY, case.ENTRY.replace("+ 2", "+ 3"))
        self.pair("folder1/rate.py", "other/rate.py", case.SOURCE, "RATE = 60\n")
        self.preview = self.seal()

    def pair(self, name, source, before, after):
        path = self.root / source
        path.parent.mkdir()
        path.write_text(before)
        mode = path.stat().st_mode & 0o7777

        def manifest(value):
            encoded = value.encode()
            content = case.digest("bolt.file/1", encoded)
            revision = case.digest("bolt.working/1", name.encode(), b"file", mode.to_bytes(4, "big"), content.encode())
            return dict(path=name, mode=mode, present=True, bytes=len(encoded), content=content, revision=revision)

        n = len(before.splitlines())
        diff = f"--- a/{name}\n+++ b/{name}\n@@ -1,{n} +1,{n} @@\n"
        diff += "".join("-" + s for s in before.splitlines(keepends=True))
        diff += "".join("+" + s for s in after.splitlines(keepends=True))
        encoded = diff.encode()
        self.patch += encoded
        self.mapping["changes"].append(dict(path=str(path), name=name, patch_bytes=len(encoded),
                                             before=manifest(before), after=manifest(after)))

    def seal(self):
        self.mapping["patch_digest"] = case.digest("bolt.patch/1", json.dumps(self.patch.decode()).encode())
        data = json.dumps(self.mapping).encode()
        seal = case.digest("bolt.sandbox.export/1", self.patch, data).encode()
        (self.package / "COMPLETE").write_bytes(seal)
        (self.package / "sandbox.json").write_bytes(data)
        (self.package / "change.patch").write_bytes(self.patch)
        return seal

    def check(self, preview):
        case.check_package(self.package, self.root, preview, self.task, self.record)

    def test_preserves_approved_identity_and_inventory(self):
        self.check(self.preview)
        with self.assertRaises(ValueError):
            self.check(b"0" * 64)
        (self.package / "other.patch").write_bytes(b"")
        with self.assertRaises(ValueError):
            self.check(self.preview)

    def test_rehashed_wrong_change_does_not_count(self):
        self.patch = self.patch.replace(b"RATE = 60", b"RATE = 61")
        with self.assertRaisesRegex(ValueError, "reviewed change"):
            self.check(self.seal())

    def test_rehashed_wrong_parent_or_metadata_does_not_count(self):
        for key, value in (("name", "folder1/other.py"), ("path", "/wrong"), ("patch_bytes", 2)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                item = self.mapping["changes"][1]
                old = item[key]
                item[key] = value
                try:
                    self.check(self.seal())
                finally:
                    item[key] = old
        self.mapping["changes"][0]["after"]["content"] = "e"*64
        with self.assertRaisesRegex(ValueError, "revision"):
            self.check(self.seal())

    def test_unverified_cannot_be_upgraded(self):
        for key, value in (("verified", True), ("host_changes", 0), ("report_digest", "e" * 64)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                old = self.mapping[key]
                self.mapping[key] = value
                try:
                    self.check(self.seal())
                finally:
                    self.mapping[key] = old


if __name__ == "__main__":
    unittest.main()
