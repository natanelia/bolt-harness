"""Installation checks only run the chosen release and bind every report to it."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import check_install as install


class Install(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "test package"
        self.root.mkdir()
        self.binary = self.root / ("nymcode.exe" if os.name == "nt" else "nymcode")
        self.binary.write_bytes(b"sample")
        self.binary.chmod(0o700)
        self.digest = install.binary_id(self.binary)
        self.build = dict(schema="bolt.distribution/1", checkpoint=True, checker="1" * 64, version="test",
                          executables={label: {} for label in install.host.TARGETS})
        self.build["executables"]["linux-x86_64"].update(bytes=6, sha256=self.digest)
        self.manifest = self.root / "BUILD.json"
        self.manifest.write_text(json.dumps(self.build))
        self.portable = dict(binary_sha256=self.digest, bh_version="test", bh_target="linux-x86_64",
                             host="Linux", machine="x86_64", os_release="test")
        self.stop = dict(self.portable, manifest_checked=True)
        self.review = dict(binary=self.digest)
        self.enterContext(mock.patch.dict(os.environ, clear=True))
        self.enterContext(mock.patch("subprocess.Popen", side_effect=AssertionError("unexpected launch")))
        self.check = self.enterContext(mock.patch.object(install.host, "verify", return_value=self.portable))
        self.enterContext(mock.patch.object(install.vouchers, "exercise", return_value=self.review))
        self.enterContext(mock.patch.object(install, "citation", return_value={}))
        self.enterContext(mock.patch.object(install.cancel, "exercise", return_value=self.stop))

    def test_all_reports_share_one_build(self):
        result = install.exercise(self.root)
        self.assertEqual(result["translation"], "not assessed")
        self.assertEqual(result["platform"], "linux-x86_64")
        self.assertEqual(result["build_sha256"], install.binary_id(self.manifest))
        for obj, k in ((self.portable, "machine"), (self.stop, "bh_target"),
                       (self.review, "binary"), (self.stop, "manifest_checked")):
            with self.subTest(field=k), mock.patch.dict(obj, {k: "other"}), self.assertRaisesRegex(
                    RuntimeError, "disagree"):
                install.exercise(self.root)

    def test_refuse_unknown_file_or_inherited_context_before_launch(self):
        for name in ("NYMCODE_MANAGED_POLICY", "NYMCODE_MCP_FD"):
            with mock.patch.dict(os.environ, {name: ""}), self.assertRaises(RuntimeError):
                install.exercise(self.root)
        self.binary.write_bytes(b"change")
        with self.assertRaisesRegex(RuntimeError, "match"):
            install.exercise(self.root)
        self.binary.unlink()
        with self.assertRaisesRegex(RuntimeError, "Missing"):
            install.exercise(self.root)
        self.check.assert_not_called()

    def test_recheck_the_exact_manifest_after_all_steps(self):
        def changed(_):
            with self.manifest.open("a") as stream:
                stream.write("\n")
            return {}
        install.citation.side_effect = changed
        with self.assertRaisesRegex(RuntimeError, "Package changed"):
            install.exercise(self.root)

    def test_never_announce_passing_if_a_later_step_fails(self):
        out = self.root.parent / "report.json"
        install.cancel.exercise.side_effect = RuntimeError("cancel failed")
        with mock.patch.object(install, "ROOT", self.root), mock.patch.object(
                install.sys, "argv", ["check_install.py", "--out", str(out)]), mock.patch(
                "sys.stdout") as output, mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            install.main()
        output.write.assert_not_called()
        self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
