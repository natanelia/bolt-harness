"""Verify the CLI report join separately from each benchmark's raw-record audit."""
from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

import compare_recorded as recorded


class Comparison(unittest.TestCase):
    def setUp(self):
        artifact = dict(sha256="0" * 64, bytes=123)
        tools = {arm: dict(artifact, version="1.0.0") for arm in recorded.NAMES}
        tools["pi"].update(node=dict(artifact, version="v20.0.0"), modules=dict(artifact, entries=1))
        self.commands = dict(cycles=100, binaries=deepcopy(tools))
        tools["codex"]["package"] = {"rg": artifact}
        versions = {arm: data.pop("version") for arm, data in tools.items()}
        versions["node"] = tools["pi"]["node"].pop("version")
        self.screen = dict(cycles=100, binaries=deepcopy(tools), versions=versions.copy())
        del self.screen["versions"]["node"]
        del tools["agy"], versions["agy"]
        self.read = dict(cycles=100, binaries=tools, versions=versions)
        self.edit = deepcopy(self.read)

        def mock(module, result, function="audit"):
            p = patch.object(module, function, return_value=result)
            self.addCleanup(p.stop)
            return p.start()

        timing = dict(p50=1_000_000, p95=2_000_000)
        flags = {a: dict(wall_ns=timing, maxrss_kib=dict(p50=2560)) for a in recorded.NAMES}
        screen = {a: dict(screen_ns=None if a == "claude" else timing) for a in recorded.NAMES}
        mock(recorded.audit_offline, artifact["sha256"], "binary_id")
        mock(recorded.bench_cli, (self.commands, {"--help": flags}))
        mock(recorded.bench_first_screen, (self.screen, screen))
        self.usage = {arm: dict(complete=True, sampled=100, pss_kib=dict(p50=1024, p95=2048))
                      for arm in recorded.NAMES}
        self.memory = deepcopy(self.screen)
        mock(recorded.bench_first_screen, (self.memory, self.usage), "audit_pss")
        mock(recorded.bench_read_task, (self.read, {a: dict(evidence_ns=timing) for a in tools}))
        self.last = mock(recorded.bench_edit_task, (self.edit, {a: dict(result_ns=timing, artifact_ns=timing) for a in tools}))

    def test_tabulate_only_measured_conditions(self):
        lines = recorded.report(Path("reports")).splitlines()
        self.assertIn("1.00/2.00", lines[2])
        self.assertIn("Antigravity", lines[4])
        self.assertEqual(lines[4].count("—"), 2)
        self.assertIn("Claude Code", lines[5])
        self.assertEqual(lines[5].count("—"), 1)
        self.assertIn("Bolt 2.50", "\n".join(lines))
        self.last.assert_called_once_with(Path("reports/edit-task.jsonl"))

    def test_missing_memory_stays_unavailable(self):
        self.usage["pi"].update(complete=False, sampled=98)
        rows = recorded.report(Path("reports")).splitlines()
        self.assertTrue(any("Pi" in row and "98/100" in row and "—" in row for row in rows))
        self.assertTrue(any("Bolt" in row and "1.00/2.00" in row and "100/100" in row for row in rows))

    def test_mixed_identities_are_rejected(self):
        for row, key in ((self.commands["binaries"]["bolt"], "sha256"),
                         (self.screen["binaries"]["pi"]["node"], "bytes"),
                         (self.edit["binaries"]["pi"]["modules"], "entries"),
                         (self.read["versions"], "node"),
                         (self.read["binaries"]["codex"]["package"], "rg"),
                         (self.read["binaries"]["claude"], "sha256"),
                         (self.memory["binaries"]["bolt"], "sha256"), (self.edit, "cycles")):
            with self.subTest(key=key), patch.dict(row, {key: 7}), self.assertRaises(ValueError):
                recorded.report(Path("reports"))

    def test_missing_last_file_cannot_give_a_partial_table(self):
        self.last.side_effect = FileNotFoundError
        with self.assertRaises(FileNotFoundError):
            recorded.report(Path("reports"))


if __name__ == "__main__":
    unittest.main()
