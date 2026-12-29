"""Offline checks for platform detection, setup instructions and the downloadable package."""
from pathlib import Path
import hashlib
import unittest

from installer_overlay import home, overlay

ROOT = Path(__file__).parent/"dist"
PKG = "Bolt-5.0.0-alpha.14-macos-universal.pkg"
PKG_SHA256 = "0834cfc8a74865a09e41f5378bc5f2180b198f57a086197a245f6d9de38c560a"
PORTABLE = "Bolt-5.0.0-alpha.14-preview-app-macos-universal.tar.gz"


class Installer(unittest.TestCase):
    def test_bash_primary_and_portable_alternatives(self):
        body = (ROOT/"index.html").read_text()
        self.assertIn("curl -fsSL https://raw.githubusercontent.com/natanelia/bolt-harness/main/install.sh | bash", body)
        self.assertIn("~/.local/bin/bh", body)
        self.assertIn("Install Bolt", (ROOT/"bolt.js").read_text())
        self.assertIn(f'href="downloads/{PKG}" data-os="macOS" download', body)
        self.assertEqual(body.count('data-os="macOS"'), 1)
        self.assertIn(f'href="downloads/{PORTABLE}" download>Portable Mac archive', body)
        self.assertIn("unsigned and unnotarized", body)
        self.assertIn('href="bedrock.html"', body)
        self.assertNotIn("bh chat", body)
        body = (ROOT/"bedrock.html").read_text()
        for text in ("/login bedrock", "AWS profile", "AWS CLI v2", "hidden prompt", "/logout"):
            self.assertIn(text, body)
        self.assertNotIn("AWS_BEARER_TOKEN_BEDROCK", body)
        self.assertNotIn("--allow-metered", body)
        self.assertIn("AWS charges apply.", body)
        self.assertIn("~/.aws/config", body)
        self.assertIn("~/.aws/credentials", body)
        with self.assertRaises(ValueError):
            home(body)

    def test_exact_download(self):
        downloads = ROOT/"downloads"
        digest = hashlib.sha256((downloads/PKG).read_bytes()).hexdigest()
        self.assertEqual(digest, PKG_SHA256)
        self.assertTrue((downloads/PKG).read_bytes().startswith(b"xar!"))
        self.assertIn(f"{digest}  {PKG}", (downloads/"SHA256SUMS").read_text().splitlines())
        with self.assertRaises(ValueError):
            list(overlay([], downloads/PORTABLE))
