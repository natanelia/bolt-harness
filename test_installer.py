"""Offline checks for platform detection, setup instructions and the downloadable package."""
from pathlib import Path
import hashlib
import unittest

from installer_overlay import PKG, PORTABLE, SHA, home, overlay

ROOT = Path(__file__).parent/"dist"


class Installer(unittest.TestCase):
    def test_mac_primary_and_portable_alternative(self):
        body = (ROOT/"index.html").read_text()
        self.assertIn(f'href="downloads/{PKG}" data-os="macOS" download', body)
        self.assertEqual(body.count('data-os="macOS"'), 1)
        self.assertIn(f'href="downloads/{PORTABLE}" download>Portable Mac archive', body)
        self.assertIn("unsigned and unnotarized", body)
        self.assertIn('href="bedrock.html"', body)
        self.assertNotIn("bh chat", body)
        body = (ROOT/"bedrock.html").read_text()
        self.assertIn("AWS_BEARER_TOKEN_BEDROCK", body)
        self.assertIn("--allow-metered", body)
        with self.assertRaises(ValueError):
            home(body)

    def test_exact_download(self):
        downloads = ROOT/"downloads"
        digest = hashlib.sha256((downloads/PKG).read_bytes()).hexdigest()
        self.assertEqual(digest, SHA)
        self.assertIn(f"{digest}  {PKG}", (downloads/"SHA256SUMS").read_text().splitlines())
        with self.assertRaises(ValueError):
            list(overlay([], downloads/PORTABLE))
