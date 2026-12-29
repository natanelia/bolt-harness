"""Offline checks for the shipped site and the raw open-chat samples."""
from pathlib import Path
import json
import re
import unittest

from bash_overlay import COMMAND, metrics

ROOT = Path(__file__).parent/"dist"


class Installer(unittest.TestCase):
    def test_single_install_path(self):
        body = (ROOT/"index.html").read_text()
        self.assertEqual(body.count(COMMAND), 1)
        self.assertIn('href="https://github.com/natanelia/bolt-harness/blob/main/install.sh"', body)
        self.assertIn('href="#download"', body)
        self.assertIn("~/.local/bin/bh", body)
        self.assertIn("unsigned and unnotarized", body)
        self.assertNotIn("bh chat", body)
        self.assertNotIn("platform-list", (ROOT/"bolt.js").read_text())
        self.assertIn('id="copy-install"', body)
        for page in ROOT.glob("*.html"):
            self.assertNotRegex(page.read_text(), r"\.pkg|preview-app-|platform-list|download>Download Bolt Local|Download alpha.14")
        downloads = ROOT/"downloads"
        for path in downloads.iterdir():
            self.assertNotIn(path.suffix, {".pkg", ".gz", ".exe", ".dmg", ".msi"})
            if path.suffix == ".zip":
                self.assertEqual(path.name, "bolt-measurements.zip")
        files = {line.split("  ")[1] for line in (downloads/"SHA256SUMS").read_text().splitlines()}
        self.assertEqual(files, {"bolt-measurements.zip", "Bolt-5.0.0-alpha.14-preview-source.zip",
                                 "Bolt-5.0.0-alpha.14-preview-linux-guest.tar.gz"})

    def test_both_homepage_sections_match_the_study(self):
        raw = (ROOT/"assets/open-chats.txt").read_bytes()
        data = json.loads(raw)
        rows = data["samples"]
        self.assertEqual(data["version"], "5.0.0-alpha.14")
        self.assertEqual(len(rows), 100)
        self.assertTrue(all(len(row["ten_kib"]) == 10 for row in rows))
        body = (ROOT/"index.html").read_text()
        hero = body.split('id="headline"', 1)[1].split('</section>', 1)[0]
        speed = body.split('id="speed"', 1)[1].split('</section>', 1)[0]
        study = (ROOT/"measurements.html").read_text().split('id="open-chats"', 1)[1].split('</section>', 1)[0]
        for values, scale, unit in (([r["prompt_ns"] for r in rows], 1e6, "ms"),
                                    ([sum(r["ten_kib"]) for r in rows], 1024, "MiB")):
            median, p95 = (f"{sorted(values)[i]/scale:.2f} {unit}" for i in (49, 94))
            for section in (hero, speed):
                self.assertIn(median, re.sub("<[^>]*>", "", section))
                self.assertIn('href="measurements.html#open-chats"', section)
                self.assertIn("10 idle chats combined", section)
                self.assertIn("alpha.14", section)
            self.assertIn(f"<td>{median}</td><td>{p95}</td>", study)
        with self.assertRaises(ValueError):
            metrics(raw + b" ")

    def test_bedrock_setup(self):
        self.assertIn('href="bedrock.html"', (ROOT/"index.html").read_text())
        body = (ROOT/"bedrock.html").read_text()
        for text in ("/login bedrock", "AWS profile", "AWS CLI v2", "hidden prompt", "/logout",
                     "AWS charges apply.", "~/.aws/config", "~/.aws/credentials"):
            self.assertIn(text, body)
        self.assertNotIn("AWS_BEARER_TOKEN_BEDROCK", body)
        self.assertNotIn("--allow-metered", body)
