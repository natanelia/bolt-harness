"""The offline build report is rendered only from complete, comparable trials."""
from html.parser import HTMLParser
import json
from pathlib import Path
import tempfile
import unittest

import report_build as report


class BuildPage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.labels = []
        self.controls = []
        self.metrics = []
        self.external = []
        self.default = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "iframe", "form") or "href" in a or "src" in a:
            self.external.append(tag)
        if tag == "label":
            self.labels.append(a["for"])
        if tag == "input":
            self.controls.append(a["id"])
            if "checked" in a:
                self.default.append(a["id"])
        if a.get("class", "").startswith("metric "):
            self.metrics.append(a["class"].split()[1])


class BuildReport(unittest.TestCase):
    def test_page_is_current_and_self_contained(self):
        html = report.render()
        self.assertEqual((report.AREA/"report.html").read_bytes(), html.encode())
        page = BuildPage()
        page.feed(html)
        self.assertEqual(page.external, [])
        self.assertEqual(page.default, ["edit"])
        self.assertEqual(page.controls, [key for key, label in report.VIEWS])
        self.assertEqual(page.controls, page.labels)
        for key in page.controls:
            self.assertEqual(page.metrics.count(key), 6)
            self.assertIn(f"#{key}:checked", html)
        groups, _, _, _ = report.load(report.AREA)
        for _, _, rows in groups:
            for _, data in rows:
                self.assertEqual(len(data["raw"]), 5)
                for seconds in data["raw"]:
                    self.assertIn(f"<td>{seconds:.3f}</td>", html)

    def test_different_work_is_not_paired(self):
        lines = (report.AREA/"controller-after.jsonl").read_text().splitlines()
        h = json.loads(lines[0])
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for key, wrong in (("jobs", 3), ("host", "Darwin"), ("arch", "aarch64"),
                               ("revision", report.BEFORE), ("leaf", report.builds.LEAF)):
                changed = dict(h, **{key: wrong})
                (folder/"trial.jsonl").write_text("\n".join([json.dumps(changed), *lines[1:]])+"\n")
                with self.subTest(field=key), self.assertRaises(ValueError):
                    report.read(folder, "trial", "build", ["quick"], report.builds.CONTROLLER)


if __name__ == "__main__":
    unittest.main()
