"""Exercise the dual-study boundary using the real archived alpha.7 measurements."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import site_cli as web


class CliStudy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.archive = web.archive.study
        # The original archived comparison had a pre-layout alpha.7 control.
        # Use its exact build pair as a self-contained fixture, including both labels.
        saved = cls.archive.audit()
        release = SimpleNamespace(LAB=cls.archive.LAB, VERSION=cls.archive.VERSION, audit=lambda: saved)
        with (cls.archive.LAB / "terminal/start.jsonl").open("rb") as stream:
            control = json.loads(next(stream))["binaries"]["control"]
        with (patch.object(web, "current", release),
              patch.object(web.archive, "PROMPT_REVISION", cls.archive.CODE[:7]),
              patch.object(web.archive, "REVISION", web.archive.CONTROL),
              patch.object(web.archive.study, "LINUX_SHA", control)):
            cls.views, cls.files = web.inputs()
        cls.chart = web.chart_bytes(cls.views)

    def test_exact_archived_observations(self):
        archived = web.archive.TARGET.read_text().split("const timings = ", 1)[1]
        self.assertEqual(json.loads(archived.removesuffix(";\n")), self.views)
        self.assertEqual(self.chart.replace(b"const currentTimings = ", b"const timings = ").splitlines()[1],
                         web.archive.TARGET.read_bytes().splitlines()[1])
        expected = {"cli/" + x + ".jsonl" for x in ("commands", "pss", "terminal", "read-task", "edit-task")}
        expected.update(f"files/find-{kib}-{n}.jsonl" for kib, n in
                        ((128, 1), (8192, 1), (32768, 1), (4096, 1), (4096, 1024), (4096, 8192)))
        expected.update(("files/excerpts.jsonl", "terminal/start.jsonl"))
        self.assertEqual(self.files, sorted(self.archive.LAB / file for file in expected))
        self.assertTrue(all(view["revision"] == self.archive.CODE[:7] for view in self.views["commands"]))
        self.assertNotIn(web.current.VERSION.encode(), self.chart)
        for view in self.views["commands"]:
            tools = {tool["id"]: tool for tool in view["tools"]}
            self.assertEqual(tools.keys(), web.archive.NAMES.keys())
            if view["id"] in ("read-task", "edit-task"):
                self.assertIsNone(tools["agy"]["series"])
            elif view["id"] == "terminal":
                self.assertIsNone(tools["claude"]["series"]["screen_ns"])
                self.assertIn("Offline warning", tools["claude"]["reason"])

    def test_current_label_or_changed_binary_cannot_reuse_archive(self):
        header, builds = self.archive.audit()
        for version, field in ((web.current.VERSION, None), (self.archive.VERSION, "sha256"),
                               (self.archive.VERSION, "bytes")):
            row = builds["linux-x86_64"].copy()
            if field:
                row[field] = None
            release = SimpleNamespace(LAB=self.archive.LAB, VERSION=version,
                                      audit=lambda: (header, {"linux-x86_64": row}))
            with (self.subTest(field=field), patch.object(web, "current", release),
                  self.assertRaisesRegex(ValueError, "different Bolt")):
                web.inputs()

    def test_files_from_another_controller_or_cli_cannot_enter_the_series(self):
        folder = self.archive.LAB / "files"
        with (self.archive.LAB / "cli/commands.jsonl").open("rb") as stream:
            reference = json.loads(next(stream))

        def read(path):
            with path.open("rb") as stream:
                return list(map(json.loads, stream))

        for file in ("excerpts.jsonl", "find-4096-8192.jsonl"):
            for tool in ("bolt", "codex"):
                def substitute(path):
                    records = read(path)
                    if path.name == file:
                        records[0]["binaries"][tool]["sha256"] = "0" * 64
                    return records

                with self.subTest(file=file, tool=tool), self.assertRaisesRegex(ValueError, "changed"):
                    web.archive.file_views(folder, self.archive.LINUX_SHA, reference, substitute)

    def test_first_prompt_picks_only_bh_trial_and_matches_both_pages(self):
        # Exercise both renderers with the actual historical pair, labeled as historical.
        launch = self.archive.LAB / "terminal/start.jsonl"
        with launch.open("rb") as f:
            rows = [json.loads(line) for line in f]
        head = rows[0]
        release = SimpleNamespace(LAB=self.archive.LAB, VERSION=self.archive.VERSION,
                                  audit=lambda: saved)
        saved = self.archive.audit()
        self.enterContext(patch.object(web, "current", release))
        with self.assertRaisesRegex(ValueError, "revision"):
            web.prompt_inputs()
        self.enterContext(patch.object(web.archive, "PROMPT_REVISION", self.archive.CODE[:7]))
        with self.assertRaisesRegex(ValueError, "binaries"):
            web.prompt_inputs()
        self.enterContext(patch.object(web.archive.study, "LINUX_SHA", head["binaries"]["control"]))
        report, views = web.prompt_inputs()
        series = views["bh"]
        self.assertEqual(report, launch)
        trial = [r for r in rows[1:-1] if r["cycle"] and r["form"] == "bh" and r["arm"] == "trial"]
        self.assertEqual(series["trial"], [r["start_ns"] for r in trial])
        self.assertEqual(series["memory"], [r["prompt"]["Pss"] for r in trial])
        pages = {name: web.TARGET.with_name(name).read_bytes().replace(b"alpha.8", b"alpha.7")
                 .replace(b"0fe0e4b", self.archive.CODE[:7].encode()) for name in ("index.html", "measurements.html")}
        rendered = web.prompt_pages(pages, series)
        web.verify_prompt(rendered)
        for key, name, scale, unit in (("time", "trial", 1e6, "ms"), ("pss", "memory", 1024, "MiB")):
            ordered = sorted(series[name])
            for idx, suffix in ((49, ""), (94, "95")):
                number = f"{ordered[idx] / scale:.2f}"
                token = f'data-prompt="{key}{suffix}">{number} {unit}'.encode()
                self.assertIn(token, rendered["measurements.html"])
                if idx == 49:
                    self.assertIn(f'data-measure="{key}">{number}<span>{unit}'.encode(), rendered["index.html"])
        for name, tag in (("index.html", b"data-measure"), ("measurements.html", b"data-prompt")):
            changed = rendered[name].replace(tag + b'="time">', tag + b'="time">1', 1)
            with self.assertRaisesRegex(ValueError, "Stale first-prompt"):
                web.verify_prompt({**rendered, name: changed})
        with self.assertRaisesRegex(ValueError, "link"):
            web.verify_prompt({**rendered, "index.html": rendered["index.html"].replace(b"#prompt", b"#lab")})

    def test_require_current_chart_and_matching_download(self):
        script = b'<script src="cli-study.js" defer></script>'
        link = f'href="downloads/Bolt-{web.archive.DOWNLOAD_VERSION}-preview-source.zip" download'.encode()
        with (patch.object(web, "current", self.archive),
              patch.object(web, "inputs", return_value=(self.views, self.files)),
              patch.object(web, "verify_prompt") as prompt):
            def site(page, data=self.chart):
                return {web.TARGET.name: data, "measurements.html": page}

            self.assertEqual(web.verify(site(script + link)), self.files)
            prompt.assert_called_once_with(site(script + link), charts=self.views)
            stale = link.replace(web.archive.DOWNLOAD_VERSION.encode(), b"5.0.0-alpha.8")
            for wrong in (site(link), site(script), site(script + stale), site(script + link + script),
                          site(script + link, b"stale")):
                with self.assertRaises(ValueError):
                    web.verify(wrong)


if __name__ == "__main__":
    unittest.main()
