"""Exercise the real installer template with inert fixture bytes and private HOME."""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from package_bash import build, payload


@unittest.skipUnless(os.name == "posix" and os.geteuid() != 0, "Runs as a regular Unix user")
class Installer(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "home with spaces"
        self.home.mkdir()
        self.link = self.home/".local/bin/nymcode"
        self.out = self.home/"bundle"
        self.fixture = {"nymcode": b"fixture", "licenses/example": b"notice"}
        self.records = [(x, self.fixture) for x in ("linux-x86_64", "linux-arm64", "macos-universal")]
        with contextlib.redirect_stdout(io.StringIO()):
            build(self.records, self.out)
        self.src = (self.out/"nymcode.sh").read_bytes()

    def invoke(self, *args, script=None, ok=True):
        p = subprocess.run(["bash", "-s", "--", *args], input=self.src if script is None else script,
                           cwd=self.home, env=dict(HOME=str(self.home), PATH="/usr/bin:/bin"),
                           capture_output=True, timeout=10)
        self.assertEqual(p.returncode == 0, ok, p.stderr)
        return p.stdout

    def test_reinstall_upgrade_and_downgrade(self):
        self.invoke("--verify")
        self.assertFalse(self.link.parent.exists())
        self.invoke()
        first = self.link.resolve()
        self.invoke()
        self.assertEqual(first, self.link.resolve())
        self.assertEqual(first.read_bytes(), b"fixture")
        self.assertEqual((first.parent/"licenses/example").read_bytes(), b"notice")
        self.invoke(script=self.src.replace(b"alpha.16", b"alpha.17"))
        self.assertNotEqual(first, self.link.resolve())
        self.assertTrue(first.is_file())
        self.invoke(ok=False)

    def test_reject_changed_binary(self):
        self.invoke()
        self.link.write_bytes(b"changed")
        self.invoke(ok=False)
        self.assertEqual(self.link.read_bytes(), b"changed")

    def test_preserve_existing_file_and_links(self):
        self.link.parent.mkdir(parents=True)
        self.link.write_bytes(b"other")
        self.invoke(ok=False)
        self.assertEqual(self.link.read_bytes(), b"other")
        self.link.unlink()
        self.link.symlink_to("other")
        self.invoke(ok=False)
        self.assertEqual(os.readlink(self.link), "other")

    def test_reject_partial_or_corrupt_transfer(self):
        self.invoke(script=self.src[:len(self.src)//2], ok=False)
        self.invoke(script=self.src.replace(b"archive_sha=", b"archive_sha=f"), ok=False)
        self.assertFalse(self.link.parent.exists())

    def test_origin_and_reproducibility(self):
        self.assertEqual(payload(self.fixture), payload(self.fixture))
        for url in ["http://example.org", "https://example.org/$HOME", "https://example.org/user?query"]:
            with self.assertRaises(ValueError):
                build(self.records, self.home/"other", url)
        with contextlib.redirect_stdout(io.StringIO()):
            build(self.records, self.home/"http", "https://example.org/releases")
        boot = (self.home/"http/install.sh").read_text()
        self.assertIn("--proto =https", boot)
        self.assertNotIn("<<'NYMCODE_PAYLOAD'", boot)
