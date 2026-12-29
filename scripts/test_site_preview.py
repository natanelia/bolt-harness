"""Read the recorded Linux trial independently from the chart builder."""
import json
import unittest
from unittest.mock import Mock, patch

import check_website as browser

import site_preview as site
import check_release12
import check_release13


class WebsitePreview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch("subprocess.Popen", side_effect=AssertionError("Web audit executed a process")):
            cls.studies = site.observations()
            cls.result = cls.studies[12]
        cls.web = site.assets()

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
            self.assertEqual(tools["bolt"]["version"], "5.0.0-alpha.12")
            self.assertEqual(view["rounds"], 100)
            if view["id"] in ("read-task", "edit-task"):
                self.assertIsNone(tools["agy"]["series"])

    def test_both_pages_match_identical_launch_records(self):
        data, _ = self.result
        prompt = data["bh"]
        self.assertEqual((prompt["revision"], prompt["earlier"]), ("b0ab6b8", "364f5ec"))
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
        self.assertEqual(site.verify(self.web, self.studies),
                         sum((s[1] for s in self.studies.values()), []) + site.charts.checkout_story.current_inputs()
                         + site.screens(self.web))
        for name, token in (("index.html", b'data-measure="time">'), ("index.html", b'data-study'),
                            ("index.html", b"measurements.html#prompt"),
                            ("index.html", b'24.06s'), ("index.html", b'413 B patch'),
                            ("index.html", b'value="elapsed"'),
                            ("measurements.html", b'data-prompt="pss95">'),
                            ("measurements.html", b"evidence/alpha12/cli"),
                            ("measurements.html", b"evidence/alpha12/files"),
                            ("measurements.html", b"evidence/alpha12/interactive/welcome.jsonl"),
                            ("measurements.html", b"CPUs 2"),
                            ("measurements.html", b"cli-alpha11.js"),
                            ("measurements.html", b"evidence/alpha11/cli"),
                            ("measurements.html", b"evidence/alpha11/files"),
                            ("measurements.html", b"evidence/alpha11/interactive/welcome.jsonl"),
                            ("measurements.html", b'data-previous10="time">'),
                            ("measurements.html", b"cli-alpha10.js"),
                            ("assets/access/narrow-picker.svg", b"fees.py"),
                            ("assets/terminal/desktop/draft.svg", b"Sandboxed"),
                            ("assets/terminal/phone/capture.json", check_release13.EXECUTABLE.encode()),
                            (site.PREVIOUS.name, b'"parallel"'),
                            ("measurements.html", b"evidence/alpha10/cli"),
                            ("measurements.html", b"evidence/alpha10/files"),
                            ("measurements.html", b"evidence/alpha10/interactive/welcome.jsonl"),
                            ("measurements.html", b"cli-preview.js"),
                            (site.TARGET.name, b'"parallel"')):
            with self.subTest(name=name, field=token), self.assertRaises(ValueError):
                mutated = self.web[name].replace(token, token+b"3" if token.endswith(b">") else b"stale")
                site.verify({**self.web, name: mutated}, self.studies)
        for suffix in (b"", b'<script src="cli-preview.js" defer></script>'):
            tag = b'<script src="cli-preview.js" defer></script>'
            page = self.web["measurements.html"].replace(tag, b"") + tag + suffix
            with self.assertRaises(ValueError):
                site.verify({**self.web, "measurements.html": page}, self.studies)

    def test_ordered_pairs_ignore_the_warmup_and_reject_missing_or_duplicate_trials(self):
        file = Mock()

        def counter(rows):
            file.read_bytes.return_value = b"{}\n" + b"".join(
                json.dumps(dict(arm=name, trial=trial, ns=ns)).encode() + b"\n" for name, trial, ns in rows) + b"{}\n"
            return browser.paired_wins(file, "bolt", "other")

        # Swapping trial order for exactly one arm must not change the 50 wins or count ties.
        pairs = [("bolt", i, i+1) for i in range(101)]
        pairs.extend(("other", i, i+1+int(i % 2 == 0)) for i in reversed(range(101)))
        self.assertEqual(counter(pairs), 50)
        for changed in (pairs[2:], pairs + [pairs[10]], pairs + [("bolt", 101, 1)],
                        pairs[:1] + [("bolt", True, 2)] + pairs[2:]):
            with self.assertRaises(SystemExit):
                counter(changed)
        for version, wins in ((10, [1, 56]), (11, [8, 60]), (12, [3, 50])):
            source = site.ROOT.parent / f"alpha{version}" / "files/find-4096-8192.jsonl"
            self.assertEqual([browser.paired_wins(source, arm, "codex4") for arm in ("group", "parallel")], wins)

    def test_pairing_must_use_two_distinct_trials(self):
        for number, pair in ((10, ("d893691", "f0a380a")), (11, ("364f5ec", "d893691")),
                             (12, ("b0ab6b8", "364f5ec"))):
            current = self.studies[number][0]["bh"]
            self.assertEqual((current["revision"], current["earlier"]), pair)
            if number > 10:
                previous = self.studies[number-1]
                self.assertNotEqual(current["control"], previous[0]["bh"]["trial"])
                with self.subTest(number=number), self.assertRaises(ValueError):
                    site.verify(self.web, {**self.studies, number: previous})
        with self.assertRaisesRegex(ValueError, "Missing a preview study"):
            site.verify(self.web, {10: self.studies[10], 12: self.studies[12]})

    def test_earlier_command_series_cannot_stand_in_for_preview(self):
        with self.assertRaises(ValueError):
            site.verify({**self.web, site.TARGET.name: site.TARGET.with_name("cli-release.js").read_bytes()},
                        self.studies)
        with patch.object(site.revision3_cli, "audit", side_effect=ValueError("incomplete trial")):
            with self.assertRaisesRegex(ValueError, "incomplete trial"):
                site.inputs()


if __name__ == "__main__":
    unittest.main()
