"""Exercise portable package checks with inert byte strings. No CLI or account."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import check_host as host


class PackageChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="nymcode package tests ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.exe = self.root / "nymcode.exe"
        self.manifest = self.root / "BUILD.json"
        self.files = {key: ("fixture/" + key).encode() for key in host.TARGETS}
        executables = {key: dict(bytes=len(body), sha256=hashlib.sha256(body).hexdigest())
                       for key, body in self.files.items()}
        self.build = dict(schema="bolt.distribution/1", version="5.0.0-alpha.8",
                          checkpoint=True, checker="f" * 64, executables=executables,
                          guest_image="sha256:" + "a" * 64)
        self.write("windows-arm64")

    def write(self, label):
        self.exe.write_bytes(self.files[label])
        self.manifest.write_text(json.dumps(self.build), encoding="utf-8")

    def doctor(self, target):
        return dict(host=target, version=self.build["version"], image=self.build["guest_image"],
                    guest_profile="linux-amd64/qemu-checkpoint/1")

    def test_target_matrix(self):
        for label, target in (
            ("windows-x86_64", "windows-x86_64"), ("windows-arm64", "windows-aarch64"),
            ("linux-x86_64", "linux-x86_64"), ("linux-arm64", "linux-aarch64"),
            ("macos-universal", "macos-x86_64"), ("macos-universal", "macos-aarch64"),
        ):
            with self.subTest(target=target):
                self.write(label)
                build, actual, identity = host.package(self.exe, self.manifest)
                self.assertEqual(actual, label)
                self.assertEqual(identity, self.build["executables"][label]["sha256"])
                host.check_profile(self.doctor(target), build, actual)

    def test_prelaunch(self):
        with mock.patch.object(host.subprocess, "run") as launch:
            self.exe.write_bytes(b"x" * self.exe.stat().st_size)
            with self.assertRaisesRegex(RuntimeError, "Executable"):
                host.verify(self.exe, self.root, self.manifest)
            launch.assert_not_called()

    def test_wrong_length(self):
        self.build["executables"]["windows-arm64"]["bytes"] += 1
        self.write("windows-arm64")
        with self.assertRaisesRegex(RuntimeError, "Executable"):
            host.package(self.exe, self.manifest)

    def test_ambiguous_package(self):
        self.build["executables"]["windows-x86_64"] = self.build["executables"]["windows-arm64"]
        self.write("windows-arm64")
        with self.assertRaisesRegex(RuntimeError, "Executable"):
            host.package(self.exe, self.manifest)

    def test_malformed(self):
        for field, value in (("schema", ""), ("checker", "a"), ("checkpoint", 1), ("executables", {})):
            with self.subTest(field=field), self.assertRaisesRegex(RuntimeError, "Expected a NymCode"):
                self.manifest.write_text(json.dumps({**self.build, field: value}))
                host.package(self.exe, self.manifest)
        for text in ('{"version":"1","version":"2"}', " " * 65537):
            with self.assertRaisesRegex(RuntimeError, "BUILD.json"):
                self.manifest.write_text(text)
                host.package(self.exe, self.manifest)

    def test_profile_drift(self):
        doctor = self.doctor("windows-aarch64")
        for field, value in (("host", "windows-x86_64"), ("version", "old"),
                             ("guest_profile", "linux-amd64/qemu-project/1"), ("image", "different")):
            with self.subTest(field=field), self.assertRaisesRegex(RuntimeError, "BUILD.json"):
                host.check_profile({**doctor, field: value}, self.build, "windows-arm64")
        doctor["guest_profile"] = "linux-amd64/qemu-project/1"
        host.check_profile(doctor, dict(self.build, checkpoint=False), "windows-arm64")

    def test_delivery_drift(self):
        checker = self.build["checker"]
        grade = dict(contract="contract", passed=3, total=3, skips=0, failures=[])
        expected = dict(checker=checker, base="base", contract="contract", candidate="revision",
                        patch_digest="digest", before=dict(grade, baseline=True, revision="base"),
                        after=dict(grade, baseline=False, revision="revision"), usage={"decisions": 0})
        host.check_delivery(expected, expected, expected, checker)
        for key in expected:
            with self.subTest(field=key), self.assertRaisesRegex(RuntimeError, "replay"):
                changed = {**expected, key: {"decisions": 1}}
                host.check_delivery(expected, expected, changed, checker)
        with self.assertRaisesRegex(RuntimeError, "replay"):
            host.check_delivery(expected, expected, expected, "f" * 63 + "e")
        for change in (dict(total=2, passed=2), dict(not_run=["case"]), dict(skips=1),
                       dict(contract="other"), dict(revision="base"), dict(baseline=True)):
            # Agreement between all paths cannot make a missing check pass.
            with self.subTest(change=change), self.assertRaisesRegex(RuntimeError, "Missing required"):
                altered = dict(expected, after={**expected["after"], **change})
                host.check_delivery(altered, altered, altered, checker)


if __name__ == "__main__":
    unittest.main()
