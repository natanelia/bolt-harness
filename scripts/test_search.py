#!/usr/bin/env python3
"""Negative controls for the local Codex comparison. Uses generated data, no external processes."""
import unittest
from copy import deepcopy
from pathlib import Path
import tempfile

import check_search as audit
from check_pages import combined_source
from compare_files import fingerprint


class FileComparisons(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.support=audit.audit_support()
        directory=tempfile.TemporaryDirectory(prefix="bolt-audit-")
        cls.addClassCleanup(directory.cleanup)
        root=Path(directory.name)
        cls.work={k:audit.inputs(root,k) for k in audit.NAMES}
        cls.rows=audit.read(audit.LAB/"files.jsonl")

    def reject(self,change):
        rows=deepcopy(self.rows)
        change(rows)
        with self.assertRaises(ValueError):
            audit.audit(rows,self.work,self.support)

    @staticmethod
    def row(rows,case,arm):
        return next(r for r in rows if r.get("name")==case and r["arm"]==arm and r["trial"]==1)

    def test_tables_match(self):
        self.assertEqual(audit.report(),(audit.DIR/"SEARCH.md").read_text(encoding="utf-8"))

    def test_both_proposals_reconstruct_controller_and_tests(self):
        sources=combined_source()
        self.assertIn(b"include_line",sources["src/provider.rs"])
        self.assertIn(b"attached_read",sources["src/edit.rs"])
        self.assertIn(b"literal_citations_are_scoped",sources["tests/agent_cli.rs"])

    def test_missing_trial_or_warmup(self):
        self.reject(lambda r:r.pop(1))
        self.reject(lambda r:r.pop(-2))

    def test_quick_records_never_qualify_as_the_long_series(self):
        self.reject(lambda r:r[0].update(identity="metadata-only"))
        self.reject(lambda r:r[0].update(trials=3))
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/"executable"
            f.write_bytes(b"synthetic")
            self.assertNotIn("sha256",fingerprint(f,False))
            self.assertEqual(fingerprint(f,True),{"sha256":audit.sha(f)})

    def test_changed_codex_or_checkout(self):
        self.reject(lambda r:r[0]["executables"]["codex"].update(sha256="9"*64))
        self.reject(lambda r:r[0]["inputs"]["large"].update(source_bytes=1))

    def test_incomplete_codex_response(self):
        self.reject(lambda r:self.row(r,"large","codex").update(bytes=128))
        self.reject(lambda r:self.row(r,"single","codex")["calls_ns"].pop())

    def test_unavailable_citation(self):
        self.reject(lambda r:self.row(r,"multiple","inline").update(inline=True))
        self.reject(lambda r:self.row(r,"single","inline")["ref"].update(to=1))
        self.reject(lambda r:self.row(r,"client","inline").update(decisions=1))

    def test_missing_range_or_reused_task(self):
        self.reject(lambda r:self.row(r,"large","inline").update(references=3))
        self.reject(lambda r:self.row(r,"reads","inline").update(task=self.row(r,"single","preview")["task"]))

    def test_time_and_memory(self):
        self.reject(lambda r:self.row(r,"single","preview").update(open_ns=0))
        self.reject(lambda r:self.row(r,"client","ordinary").update(initialize_ns=0))
        self.reject(lambda r:self.row(r,"large","ordinary").update(pss_kib=0))


if __name__=="__main__":
    unittest.main()
