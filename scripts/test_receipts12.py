"""Replay the public observations with no terminal, guest, provider or command."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import audit_sandbox12 as sandbox
import check_duplex11 as previous_duplex
import check_duplex12 as duplex
import check_pricing11 as previous_pricing
import check_pricing12 as pricing
import check_release11 as previous
import check_release12 as gate
import preview_study


class Receipts(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("unexpected dispatch")))
        self.build = gate.records()
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.report = gate.core.parse(gate.read(gate.LAB / "interactive/duplex.json"))

    def test_readers_do_not_rebind_each_other(self):
        self.assertIs(previous_pricing.release, previous)
        self.assertEqual(previous_duplex.EXECUTABLE, previous.EXECUTABLE)
        self.assertEqual(duplex.EXECUTABLE, self.build.linux["sha256"])
        with self.assertRaises(ValueError):
            preview_study.isolated(previous_duplex, "0" * 64)
        with self.assertRaises(ValueError):
            previous_duplex.audit(self.report)
        with self.assertRaises(ValueError):
            pricing.replay(gate.LAB, previous.records())
        with self.assertRaises(ValueError):
            pricing.replay(previous.LAB)

    def test_pipe_loss_cannot_be_promoted_or_relabelled(self):
        result = duplex.audit(self.report)
        self.assertEqual(result["interactive"]["status"], "answered")
        self.assertEqual(result["duplex"]["status"], "unresolved")
        for key in ("binary", "drivers", "duplex", "interactive"):
            altered = deepcopy(self.report)
            if key == "binary":
                altered[key] = previous.EXECUTABLE
            elif key == "drivers":
                del altered[key]["preview_study.py"]
            elif key == "duplex":
                altered[key]["status"] = "answered"
            else:
                altered[key]["echo"].pop()
            with self.subTest(field=key), self.assertRaises(ValueError):
                duplex.audit(altered)

    def test_same_patch_must_pass_the_expanded_suite(self):
        result = pricing.audit_report(gate.LAB, self.build)
        self.assertEqual(result["original_alternate"], ("verified", 4, 4))
        self.assertEqual(result["expanded_alternate"], ("failed", 16, 18))
        self.assertEqual(result["expanded_repair"], ("verified", 18, 18))
        for name in pricing.FILES:
            copy = self.folder / name
            copy.parent.mkdir(exist_ok=True)
            shutil.copyfile(gate.LAB / name, copy)
        report = self.folder / "pricing/report.json"
        original = report.read_bytes()
        for key in ("binary", "recorder", "loader", "delivery"):
            data = json.loads(original)
            data[key] = "0" * 64
            report.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n")
            with self.subTest(field=key), self.assertRaises(ValueError):
                pricing.audit_report(self.folder, self.build)
        report.write_bytes(original)
        patch_file = self.folder / "pricing/checkout.patch"
        patch_file.write_bytes(patch_file.read_bytes().replace(b"+    return max", b"+    return min"))
        with self.assertRaises(ValueError):
            pricing.audit_report(self.folder, self.build)

    def test_reject_changed_permission_observations(self):
        root = self.folder / "runtime"
        shutil.copytree(gate.LAB / "runtime", root)
        self.assertEqual(sandbox.audit(self.build, root)["nested_refusals"], 5)
        for name, key, value in (("tab", "suggestion_source_opens", 1),
                                 ("tab", "after_revocation", 1),
                                 ("session_switch", "export_without_grant", True),
                                 ("nested", "checker", previous.records().checker)):
            path = root / (name + ".json")
            raw = path.read_bytes()
            data = json.loads(raw)
            self.assertNotEqual(data[key], value)
            data[key] = value
            path.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n")
            with self.subTest(field=key), self.assertRaises(ValueError):
                sandbox.audit(self.build, root)
            path.write_bytes(raw)


if __name__ == "__main__":
    unittest.main()
