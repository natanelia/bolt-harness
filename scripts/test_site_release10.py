"""Read the recorded Linux trial independently from the chart builder."""
import json
import unittest
from unittest.mock import patch

import site_release10 as site


class WebsitePreview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch("subprocess.Popen", side_effect=AssertionError("Web audit executed a process")):
            cls.result = site.inputs()
        cls.web = {n: site.TARGET.with_name(n).read_bytes()
                   for n in ("measurements.html", "index.html", site.TARGET.name)}

    def test_fourth_search_arm_is_separate_from_the_default(self):
        data, paths = self.result
        self.assertEqual({p.name for p in paths if p.parent.name == "cli"}, site.NAMES)
        self.assertEqual({p.name for p in paths if p.parent.name == "files"},
                         {p.name for p in (site.ROOT / "files").glob("*.jsonl")})
        self.assertEqual(len(paths), len(set(paths)))
        self.assertIn(site.ROOT / "inputs.json.gz", paths)
        self.assertIn(site.ROOT / "platforms/builds.jsonl", paths)
        self.assertNotIn("mcp", data)
        self.assertEqual([k for k, v in data.items() if isinstance(v, dict) and "parallel" in v], ["tree"])
        lines = (site.ROOT / "files/find-4096-8192.jsonl").read_bytes().splitlines()
        rows = list(map(json.loads, lines[1:-1]))
        for arm in ("group", "codex4", "rg4", "parallel"):
            self.assertEqual(data["tree"][arm], [r["ns"] for r in rows if r["trial"] and r["arm"] == arm])
        for view in data["commands"]:
            tools = {t["id"]: t for t in view["tools"]}
            self.assertEqual(tools.keys(), site.charts.NAMES.keys())
            self.assertEqual(tools["bolt"]["version"], "5.0.0-alpha.10")
            self.assertEqual(view["rounds"], 100)
            if view["id"] in ("read-task", "edit-task"):
                self.assertIsNone(tools["agy"]["series"])

    def test_both_pages_match_identical_launch_records(self):
        data, _ = self.result
        prompt = data["bh"]
        self.assertEqual((prompt["revision"], prompt["earlier"]), ("d893691", "f0a380a"))
        rows = (site.ROOT / "interactive/welcome.jsonl").read_bytes().splitlines()[1:-1]
        launches = [r for r in map(json.loads, rows) if r["cycle"] and r["form"] == "bh"]
        for arm, memory in (("trial", "memory"), ("control", "controlMemory")):
            self.assertEqual(prompt[arm], [r["start_ns"] for r in launches if r["arm"] == arm])
            self.assertEqual(prompt[memory], [r["prompt"]["Pss"] for r in launches if r["arm"] == arm])
        for key, series, scale, unit in (("time", "trial", 1e6, "ms"), ("pss", "memory", 1024, "MiB")):
            values = sorted(prompt[series])
            for i, suffix in ((49, ""), (94, "95")):
                shown = f"{values[i] / scale:.2f}"
                self.assertIn(f'data-prompt="{key}{suffix}">{shown} {unit}'.encode(), self.web["measurements.html"])
                if not suffix:
                    self.assertIn(f'data-measure="{key}">{shown}</span> <small>{unit}</small>'.encode(),
                                  self.web["index.html"])

    def test_wrong_statistics_source_or_study_cannot_ship(self):
        self.assertEqual(site.verify(self.web, self.result), self.result[1])
        for name, token in (("index.html", b'data-measure="time">'), ("index.html", b'data-study'),
                            ("index.html", b"measurements.html#prompt"),
                            ("measurements.html", b'data-prompt="pss95">'),
                            ("measurements.html", b"evidence/alpha10/cli"),
                            ("measurements.html", b"evidence/alpha10/files"),
                            ("measurements.html", b"evidence/alpha10/interactive/welcome.jsonl"),
                            ("measurements.html", b"cli-preview.js"),
                            (site.TARGET.name, b'"parallel"')):
            with self.subTest(name=name, field=token), self.assertRaises(ValueError):
                mutated = self.web[name].replace(token, token+b"3" if token.endswith(b">") else b"stale")
                site.verify({**self.web, name: mutated}, self.result)
        for suffix in (b"", b'<script src="cli-preview.js" defer></script>'):
            tag = b'<script src="cli-preview.js" defer></script>'
            page = self.web["measurements.html"].replace(tag, b"") + tag + suffix
            with self.assertRaises(ValueError):
                site.verify({**self.web, "measurements.html": page}, self.result)

    def test_earlier_command_series_cannot_stand_in_for_preview(self):
        with self.assertRaises(ValueError):
            site.verify({**self.web, site.TARGET.name: site.TARGET.with_name("cli-release.js").read_bytes()},
                        self.result)
        with patch.object(site.revision3_cli, "audit", side_effect=ValueError("incomplete trial")):
            with self.assertRaisesRegex(ValueError, "incomplete trial"):
                site.inputs()


if __name__ == "__main__":
    unittest.main()
