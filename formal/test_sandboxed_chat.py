"""Offline evidence, boundary coverage and single-case replay checks."""
from contextlib import redirect_stderr
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_sandboxed_chat as model


def report():
    return model.read(model.REPORT)


class SandboxedChat(unittest.TestCase):
    def test_paired_evidence(self):
        data = report()
        self.assertEqual(model.audit(data), {
            "generated": 2634, "states": 1376, "depth": 13, "mutations": 119,
            "witnesses": 39, "engines": ["tla-ts", "tlc"],
        })
        for row in data["engines"].values():
            self.assertEqual(row["witnesses"]["StaleExport"]["steps"], row["depth"])
            self.assertEqual(row["mutations"]["accept_exit"]["violated"], "Unverified")
            self.assertEqual(row["mutations"]["allow_model"]["violated"], "Deliberate")
            self.assertEqual(row["mutations"]["install_grant"]["violated"], "Private")
            self.assertEqual(row["mutations"]["partial_batch"]["violated"], "Atomic")
            self.assertEqual(row["mutations"]["adopt_private"]["violated"], "Archived")
            self.assertEqual(row["witnesses"]["TwoEditsToTrusted"]["steps"], row["depth"])

    def test_rule_coverage_and_documentation(self):
        _, config, cases = model.inputs()
        spec, properties = config.split("PROPERTY")
        rules = spec.split("INVARIANTS")[1].split()
        self.assertEqual(properties.split(), ["Terminates"])
        self.assertEqual(len(set(rules)), 28)
        self.assertEqual(len(set(rules)), len(rules))
        self.assertEqual(set(rules), {r for group, _, r, _ in cases.values() if group == "mutations"})
        self.assertTrue(all(1 < d <= model.GRAPH[2] for _, _, _, d in cases.values()))
        text = (model.HERE / "SandboxedChat.md").read_text(encoding="utf-8")
        table = text.split("## Boundary map", 1)[1].split("## Bounds", 1)[0]
        for rule in rules:
            self.assertEqual(table.count(f"`{rule}`"), 1, rule)

    def test_each_gate_has_a_stale_attempt_and_a_refusal(self):
        gates = {"readA", "readB", "project", "edit", "stage", "launch",
                 "collect", "followup", "finish", "export"}
        self.assertEqual(set(model.GATES), gates)
        for row in report()["engines"].values():
            for gate in gates:
                mutation = row["mutations"]["skip_" + gate]
                witness = row["witnesses"]["RenewAt_" + gate]
                self.assertEqual(mutation["violated"], "Recheck", gate)
                self.assertEqual(mutation["steps"], witness["steps"], gate)
                self.assertEqual(witness["steps"], model.GATES[gate], gate)

    def test_agreement_cannot_hide_drift(self):
        for damage in (
            lambda row: row.update(generated=2634.0),
            lambda row: row.update(depth=12),
            lambda row: row["mutations"].pop("skip_collect"),
            lambda row: row["mutations"]["ignore_restart"].update(steps=True),
            lambda row: row["mutations"]["allow_mount"].update(violated="Private"),
            lambda row: row["witnesses"].pop("SwitchFS"),
            lambda row: row["witnesses"]["ClaimAndSuccess"].update(steps=9),
        ):
            data = report()
            for row in data["engines"].values():
                damage(row)
            with self.assertRaises(ValueError):
                model.audit(data)

    def test_both_checkers_and_current_sources_required(self):
        for damage in (
            lambda data: data["engines"].pop("tlc"),
            lambda data: data["engines"]["tla-ts"].update(version="unexpected"),
            lambda data: data["files"].update({"SandboxedChat.tla": "0" * 64}),
            lambda data: data["files"].pop("check_sandboxed_chat.py"),
            lambda data: data["files"].pop("audit.py"),
            lambda data: data["files"].pop("package-lock.json"),
        ):
            data = report()
            damage(data)
            with self.assertRaises(ValueError):
                model.audit(data)

    def test_replay_cannot_create_full_evidence(self):
        # Check selection without launching an engine or creating a report.
        engines = [(key, [key], version) for key, version in model.VERSIONS.items()]
        with patch.object(model, "engines", return_value=engines):
            data = dict(engines={})
            jobs = list(model.checks(None, data, "skip_launch"))
            self.assertEqual(len(jobs), 2)
            for job, validate in jobs:
                self.assertEqual(job.args[1], "skip_launch")
                with self.assertRaises(ValueError):
                    validate(dict(violated="Recheck", steps=8))
                validate(dict(violated="Recheck", steps=9))
            with self.assertRaises(ValueError):
                model.audit(data)
        args = ["check", "--replay", "skip_launch", "--tlc-jar", "jar", "--out", "evidence"]
        with patch.object(sys, "argv", args), redirect_stderr(StringIO()), self.assertRaises(SystemExit) as stop:
            model.main()
        self.assertEqual(stop.exception.code, 2)

    def test_bad_file(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "evidence"
            path.write_bytes(b" " * 262143 + b"{}")
            with self.assertRaisesRegex(ValueError, "Oversized"):
                model.read(path)
            path.write_bytes(b'{"engines":{"tlc":{},"tlc":{}}}')
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                model.read(path)
            path.write_bytes(b'{"engines":')
            with self.assertRaises(json.JSONDecodeError):
                model.read(path)


if __name__ == "__main__":
    unittest.main()
