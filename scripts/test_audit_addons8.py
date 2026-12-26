"""Offline profile, pair and agent report controls. No program or service is started."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import audit_addons8 as a


class AddonReports(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.binary = self.root / "fixture"
        self.binary.write_bytes(b"release")
        self.identity = a.offline.sha(self.binary)
        rows = {"linux-x86_64": dict(sha256=self.identity)}
        source = patch.object(a.platforms, "audit", return_value=({}, rows))
        source.start()
        self.addCleanup(source.stop)
        self.reports = a.expected(self.identity)
        for name, data in self.reports.items():
            (self.root / name).write_bytes(a.compact(data))

    def reject(self, name, *changes):
        file = self.root / name
        for *keys, value in changes:
            with self.subTest(name=name, keys=keys):
                obj = deepcopy(self.reports[name])
                row = obj
                for key in keys[:-1]:
                    row = row[key]
                row[keys[-1]] = value
                file.write_bytes(a.compact(obj))
                with self.assertRaises(ValueError):
                    a.audit(self.root)
        file.write_bytes(a.compact(self.reports[name]))

    def test_observed_cases(self):
        # Independent fingerprints of fixture outcomes, excluding executable identities.
        cases = {"profile.json": "ceb970395817b620ddef9e50dbc7f2ca148182d8d3c0149a59a27f660ee12864",
                 "pair.json": "a0847004f0c7b305575fa833cacc84db6107bf084276c54bada4c6ee2caa3042",
                 "agent-addons.json": "8194ba7b7e19fa44507bdb32e73b49877ea41515b4b55997ef589d7379ac1433"}
        for name, content in self.reports.items():
            self.assertEqual(hashlib.sha256(a.compact(content["cases"])).hexdigest(), cases[name])
        self.assertEqual(a.audit(self.root, self.binary), dict(binary=self.identity, cases={
            "profile.json": 14, "pair.json": 2, "agent-addons.json": 2}))

    def test_release_specific_pair_never_changes_the_archived_default(self):
        pin = "0" + a.INVENTORY[1:]
        data = a.expected(self.identity, inventory=pin, version="5.0.0-alpha.9")
        pair = data["pair.json"]
        self.assertEqual((pair["inventory"], pair["version"]), (pin, "5.0.0-alpha.9"))
        self.assertNotEqual(pair["cases"]["mismatch"]["selection"], pair["cases"]["selected"]["selection"])
        self.assertEqual(a.expected(self.identity), self.reports)
        self.assertEqual(self.reports["pair.json"]["inventory"], a.INVENTORY)
        self.assertEqual(self.reports["pair.json"]["version"], a.platforms.VERSION)

    def test_fixture_and_release_identity(self):
        self.binary.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            a.audit(self.root, self.binary)
        for name in self.reports:
            self.reject(name, ("binary", "0" * 64))
        with patch.object(a, "FIXTURES", "0" * 64), self.assertRaises(ValueError):
            a.audit(self.root)
        with patch.object(a.platforms, "audit", side_effect=ValueError("capture")), \
                self.assertRaisesRegex(ValueError, "capture"):
            a.audit(self.root)

    def test_profile_and_calls(self):
        methods = self.reports["profile.json"]["cases"]["task-direct"]["methods"]
        self.reject("profile.json", ("inputs", "handbook.py", "0" * 64),
                    ("handbook", "arguments_id", "a" * 64), ("handbook", "principal", "other"),
                    ("cases", "matched", "methods", methods), ("cases", "revoked", "methods", methods[:3]),
                    ("cases", "mismatch", "status", "answered"), ("cases", "task-mismatch", "methods", methods),
                    ("cases", "task-direct", "exit", False), ("cases", "task-direct", "methods", methods[1:]))

    def test_separate_service_and_local_citation(self):
        self.reject("pair.json", ("driver", "0" * 64), ("inventory", "0" * 64), ("tools", ["bolt_start"]),
                    ("cases", "mismatch", "service", {}), ("cases", "mismatch", "preview_calls", 1),
                    ("cases", "selected", "client", "citations", [a.digest("bolt.span/1", b"delivery_cents = 550\n")]),
                    ("cases", "selected", "selection", "0" * 64), ("cases", "selected", "client", "unresolved", 1),
                    ("cases", "selected", "service", "status", "answered"),
                    ("cases", "selected", "service", "mcp_requests", 1), ("projects_unchanged", 1))

    def test_agent_grants_and_effects(self):
        self.reject("agent-addons.json", ("cases", "selected", "effects", ["local", "local", "mcp"]),
                    ("cases", "no_grants", "mcp_requests", 1), ("cases", "selected", "references", 1, "from", 0),
                    ("cases", "selected", "code_calls_including_nested", 4), ("cases", "selected", "reviewed", False))

    def test_malformed_or_extra_data(self):
        path = self.root / "profile.json"
        missing = json.loads(path.read_bytes())
        del missing["cases"]["denied"]
        for raw in (a.compact(missing), b'{"binary":"wrong",' + path.read_bytes()[1:],
                    b'{"private":"data",' + path.read_bytes()[1:], b" " * 65537):
            path.write_bytes(raw)
            with self.assertRaises(ValueError):
                a.audit(self.root)


if __name__ == "__main__":
    unittest.main()
