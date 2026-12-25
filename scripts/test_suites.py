"""Test identity and cache controls for changes to the CLI test layout."""
import contextlib
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest

import bench_suites as lab

AREA = Path(__file__).resolve().parents[1]/"evidence/development/build"


class IntegrationLayout(unittest.TestCase):
    def test_rebase_a_module_with_a_platform_guard_and_local_fixtures(self):
        original = (b'#![cfg(unix)]\nmod common;\nuse common::*;\n'
                    b'const TEXT: &str = include_str!("fixtures/codex_cli.py");\n'
                    b'const DATA: &[u8] = include_bytes!("fixtures/codex_cli.py");\n')
        self.assertEqual(lab.grouped(original),
                         b'#![cfg(unix)]\nuse crate::common::*;\n'
                         b'const TEXT: &str = include_str!("../fixtures/codex_cli.py");\n'
                         b'const DATA: &[u8] = include_bytes!("../fixtures/codex_cli.py");\n')
        for bad in (b"", original*2, original.replace(b"mod common;", b"")):
            with self.subTest(body=bad), self.assertRaises(ValueError):
                lab.grouped(bad)

    def test_every_original_module_is_built_once(self):
        header = json.loads((AREA/"layout.jsonl").read_text().splitlines()[0])
        modules = header["targets"]
        for candidate in ("group", "families"):
            compiled = [n for names in lab.grouping(modules, candidate).values() for n in names]
            self.assertEqual(sorted(compiled), modules)
        for invalid in (modules[1:], modules+modules[:1], modules+["new"]):
            with self.subTest(modules=invalid), self.assertRaises(ValueError):
                lab.grouping(invalid, "families")

    def test_new_suites_cover_every_module_and_preserve_the_baseline(self):
        with contextlib.redirect_stdout(io.StringIO()):
            original, prior = lab.audit(AREA/"layout.jsonl")
            measured, observations = lab.audit(AREA/"families.jsonl")
        self.assertEqual(measured["binary"], original["binary"])
        self.assertEqual(measured["targets"], original["targets"])
        self.assertEqual(observations[0]["passed"], prior[0]["passed"])
        self.assertEqual(measured["layout"], "families")
        self.assertEqual(len(observations), 16)
        root = Path(__file__).resolve().parents[1]/"tests"
        for name, modules in measured["modules"].items():
            folder = root/name
            current = sorted(p.stem for p in folder.glob("*.rs") if p.name != "main.rs")
            self.assertTrue(set(modules) <= set(current))
            self.assertEqual((folder/"main.rs").read_bytes(), lab.suite_root(current))

    def test_layouts_rebuild_the_expected_targets_and_run_each_case(self):
        with contextlib.redirect_stdout(io.StringIO()):
            h, rows = lab.audit(AREA/"layout.jsonl")
        self.assertEqual(len(h["targets"]), 31)
        self.assertEqual(len(rows), 16)
        self.assertEqual(len(rows[0]["passed"]), 245)
        self.assertEqual(sorted({t.split("::")[0] for t in rows[0]["passed"]}), h["targets"])

    def test_incomplete_series_or_different_work_is_not_comparable(self):
        series = list(map(json.loads, (AREA/"layout.jsonl").read_text().splitlines()))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"log"
            for corrupt in ("omission", "unexpected", "skip", "duplicate", "extra", "stale",
                            "binary", "unfinished", "order", "time"):
                rows = copy.deepcopy(series)
                if corrupt == "omission":
                    rows.pop(1)
                if corrupt == "unexpected":
                    rows[3]["compiled"] = [lab.ARBITER]
                if corrupt == "skip":
                    rows[-2]["passed"].pop()
                if corrupt == "duplicate":
                    rows[1]["passed"].append(rows[1]["passed"][-1])
                if corrupt == "extra":
                    rows[-2]["passed"].append("fake::new")
                if corrupt == "stale":
                    rows[-2]["compiled"] = []
                if corrupt == "binary":
                    rows[-1]["binary"] = "b"*64
                if corrupt == "unfinished":
                    rows[-1]["complete"] = False
                if corrupt == "order":
                    rows[5], rows[6] = rows[6], rows[5]
                if corrupt == "time":
                    rows[2]["wall_ns"] = 0
                path.write_text("".join(json.dumps(r)+"\n" for r in rows))
                with self.subTest(corrupt=corrupt), self.assertRaises(ValueError):
                    lab.audit(path)


if __name__ == "__main__":
    unittest.main()
