"""Tie the new CLI, prompt and file charts to the same reviewed release."""
import json
import unittest
from unittest.mock import patch

import site_release9 as site


class ReleaseCli(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = site.inputs()
        cls.page = site.TARGET.with_name("measurements.html").read_bytes()
        cls.home = site.TARGET.with_name("index.html").read_bytes()
        cls.chart = site.TARGET.read_bytes()

    def test_release_only(self):
        data, paths = self.result
        expected = {site.release.LAB / "cli" / name for name in site.NAMES}
        expected.add(site.release.LAB / "terminal/start.jsonl")
        expected.update(site.release.LAB / "files" / name for name in (
            "excerpts.jsonl", "read-peak.jsonl", "find-128-1.jsonl", "find-8192-1.jsonl", "find-32768-1.jsonl",
            "find-4096-1.jsonl", "find-4096-1024.jsonl", "find-4096-8192.jsonl"))
        self.assertEqual(paths, sorted(expected))
        self.assertEqual(set(data), {"commands", "mcp", "bh", "chat", "tui", "small", "medium",
                                     "large", "flat", "folder", "tree", "excerpts"})
        self.assertIn("registration only", data["mcp"])
        self.assertEqual([view["id"] for view in data["commands"][:3]], ["read-task", "edit-task", "terminal"])
        for view in data["commands"]:
            self.assertEqual(view["rounds"], 100)
            tools = {tool["id"]: tool for tool in view["tools"]}
            self.assertEqual(tools.keys(), site.charts.NAMES.keys())
            self.assertEqual(tools["bolt"]["version"], site.charts.PROMPT_VERSION)
            if view["id"] in ("read-task", "edit-task"):
                self.assertIsNone(tools["agy"]["series"])

    def test_prompt_and_memory_come_from_the_right_arms(self):
        data, _ = self.result
        records = (site.release.LAB / "terminal/start.jsonl").read_bytes().splitlines()[1:-1]
        rows = [r for r in map(json.loads, records) if r["cycle"] and r["form"] == "bh"]
        bh = data["bh"]
        self.assertEqual((bh["revision"], bh["earlier"]), ("f0a380a", "0fe0e4b"))
        for arm, memory in (("trial", "memory"), ("control", "controlMemory")):
            self.assertEqual(bh[arm], [r["start_ns"] for r in rows if r["arm"] == arm])
            self.assertEqual(bh[memory], [r["prompt"]["Pss"] for r in rows if r["arm"] == arm])
        for key, name, scale, unit in (("time", "trial", 1e6, "ms"), ("pss", "memory", 1024, "MiB")):
            values = sorted(bh[name])
            for index, suffix in ((49, ""), (94, "95")):
                number = f"{values[index] / scale:.2f}"
                self.assertIn(f'data-prompt="{key}{suffix}">{number} {unit}'.encode(), self.page)
                if index == 49:
                    self.assertIn(f'data-measure="{key}">{number}</span> <small>{unit}</small>'.encode(), self.home)
        records = (site.release.LAB / "files/read-peak.jsonl").read_bytes().splitlines()[1:-1]
        rss = sorted(r["maxrss_kib"] for r in map(json.loads, records) if r["trial"] and r["arm"] == "bolt")
        self.assertEqual(len(rss), 100)
        self.assertEqual(data["excerpts"]["peakRssKib"], dict(p50=rss[49], p95=rss[94]))

    def test_prompt_display_and_archive_links_must_be_fresh(self):
        original = {"index.html": self.home, "measurements.html": self.page, site.TARGET.name: self.chart}
        for name, token in (("index.html", b'data-measure="time">'),
                            ("measurements.html", b'data-prompt="pss95">'),
                            ("measurements.html", b"evidence/alpha9/terminal/start.jsonl"),
                            ("index.html", b"measurements.html#prompt")):
            with self.subTest(name=name, token=token), self.assertRaises(ValueError):
                changed = original[name].replace(token, token + b"1" if token.endswith(b">") else b"changed")
                site.verify({**original, name: changed}, self.result)

    def test_packaging_checks_array_script_order_and_evidence_location(self):
        def check(page, data=self.chart):
            return site.verify({"index.html": self.home, "measurements.html": page, site.TARGET.name: data}, self.result)

        self.assertEqual(check(self.page), self.result[1])
        script = b'<script src="cli-release.js" defer></script>'
        for page in (self.page + script, self.page.replace(script, b"") + script,
                     self.page.replace(b"evidence/alpha9/cli", b"evidence/alpha8/cli"),
                     self.page.replace(b"evidence/alpha9/files", b"evidence/alpha8/files")):
            with self.assertRaises(ValueError):
                check(page)
        with self.assertRaisesRegex(ValueError, "Stale"):
            check(self.page, site.TARGET.with_name("cli-study.js").read_bytes())

    def test_changing_downloads_cannot_relabel_old_samples(self):
        self.assertNotEqual(site.charts.PROMPT_VERSION, site.charts.DOWNLOAD_VERSION)
        with patch.object(site.charts, "PROMPT_VERSION", site.charts.DOWNLOAD_VERSION):
            with self.assertRaisesRegex(ValueError, "prompt and CLI"):
                site.inputs()

    def test_no_old_study_fallback(self):
        with patch.object(site.release, "audit", side_effect=ValueError("missing release")):
            with self.assertRaisesRegex(ValueError, "missing release"):
                site.inputs()


if __name__ == "__main__":
    unittest.main()
