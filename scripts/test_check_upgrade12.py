"""Prove offline replay rejects changes even after the outer digest is regenerated."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import check_upgrade12 as upgrade
from check_upgrade10 import canonical, digest


class Upgrade12(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved = json.loads(upgrade.REPORT.read_bytes())

    def setUp(self):
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("replayed an effect")))
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "changed.json"

    def test_replay_and_release_boundary(self):
        result = upgrade.audit()
        self.assertEqual((len(result["outcomes"]), len(result["exports"])), (78, 4))
        self.assertEqual(len(result["named_session"]["turns"]), 4)
        self.assertEqual(result["named_session"]["local_requests"], 14)
        self.assertFalse(result["production_ready"])
        with self.assertRaises(ValueError):
            upgrade.audit(builds=upgrade.old.LAB / "platforms/builds.jsonl")

    def test_resealed_drift(self):
        for path, value in [
            (("alpha12_revision",), "f" * 40),
            (("alpha12_sha256",), upgrade.old.EXECUTABLE),
            (("named_session", "crossings", 0, "export_blocked"), False),
            (("named_session", "crossings", 1, "view_blocked"), False),
            (("named_session", "crossings", 1, "requests"), 1),
            (("named_session", "turns", 1, "status"), "verified"),
            (("named_session", "turns", 2, "operations"), ["finish"]),
            (("named_session", "snapshots", 1, "checkpoint"), "00"),
            (("named_session", "snapshots", 2, "audit", "context_restored"), True),
            (("named_session", "snapshots", 0, "journals"), []),
            (("sandboxed", "rollback", "checker"), "0" * 64),
            (("outcomes", "forward.missing_grant"), "verified"),
            (("grants_restored",), 1),
            (("effects_replayed",), 1),
            (("guest_runs",), 1),
            (("checkout_unchanged",), False),
        ]:
            r = copy.deepcopy(self.saved)
            dest = r
            for k in path[:-1]:
                dest = dest[k]
            dest[path[-1]] = value
            r.pop("capture_sha256")
            r["capture_sha256"] = digest(canonical(r))
            self.path.write_bytes(canonical(r))
            with self.subTest(path=path), self.assertRaises(ValueError):
                upgrade.audit(self.path)
