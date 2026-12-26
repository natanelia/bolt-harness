"""Offline mutation controls. No installed executables or captured build directories required."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import audit_offline as offline


class OfflineReports(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="bolt-offline-test-")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.directory = root / "offline"
        self.directory.mkdir()
        self.binary, self.unit = root / "release", root / "unit"
        self.binary.write_bytes(b"release fixture")
        self.unit.write_bytes(b"unit fixture")
        self.reports = offline.expected(offline.sha(self.binary), offline.sha(self.unit))
        for name, obj in self.reports.items():
            (self.directory / name).write_text(json.dumps(obj))
        self.build = root / "platforms/builds.jsonl"
        self.build.parent.mkdir()
        self.build.write_text(json.dumps(dict(schema="bolt.build/1", checkpoint=True)) + "\n" +
                              json.dumps(dict(label="linux-x86_64", target="x86_64-unknown-linux-musl",
                                              exit=0, sha256=offline.sha(self.binary))) + "\n")

    def reject(self, name, *changes):
        file = self.directory / name
        for *parts, value in changes:
            with self.subTest(name=name, fields=parts):
                obj = deepcopy(self.reports[name])
                target = obj
                for part in parts[:-1]:
                    target = target[part]
                target[parts[-1]] = value
                file.write_text(json.dumps(obj))
                with self.assertRaises(ValueError):
                    offline.audit(self.directory, self.binary, self.unit)
        file.write_text(json.dumps(self.reports[name]))

    def test_observed_inventories(self):
        # Independent snapshots of the reviewed case maps, excluding per-build identities.
        fingerprints = {
            "login.json": "1b0e9b8749ddce06b7df2db5d1ee67dd5ef34a81ec724c412a5ef6068c66a7ce",
            "local.json": "d94c12a9c83f08f81da751423a766812134fc901dde964b7dfe1bfa1d420e457",
            "mcp.json": "4c28a0def3c525c2b570801c7e49008095ce4cb0bdba4f210728cfee42f813b0",
            "agent-addons.json": "8194ba7b7e19fa44507bdb32e73b49877ea41515b4b55997ef589d7379ac1433",
        }
        for name, row in self.reports.items():
            data = json.dumps(row.get("cases", row.get("checks")), sort_keys=True, separators=(",", ":")).encode()
            self.assertEqual(hashlib.sha256(data).hexdigest(), fingerprints[name])
        counts = dict(login_release=14, login_test=66, local_checklist=16, mcp=15, agent_addons=2,
                      binary=offline.sha(self.binary))
        self.assertEqual(offline.audit(self.directory), dict(counts, unit_checked=False))
        self.assertEqual(offline.audit(self.directory, self.binary, self.unit), dict(counts, unit_checked=True))

    def test_build_and_origin(self):
        self.build.write_bytes(self.build.read_bytes().replace(b"true", b"false"))
        with self.assertRaises(ValueError):
            offline.audit(self.directory)
        for name in self.reports:
            self.reject(name, ("binary", "0"*64))
        self.reject("login.json", ("unit", "0"*64), ("peer", "0"*64), ("script", "0"*64))
        self.reject("mcp.json", ("driver", "0"*64), ("inventory", "0"*64))
        self.reject("agent-addons.json", ("provider", "chatgpt"), ("fixture", "0"*64),
                    ("inputs", "integrations/addons/handbook.py", "0"*64))

    def test_uncertain_test_identity(self):
        # Omitting --unit limits validation to a separate, well-formed identity.
        path = self.directory / "login.json"
        for unit in (None, "unknown", offline.sha(self.binary)):
            path.write_text(json.dumps(dict(self.reports["login.json"], unit=unit)))
            with self.assertRaises(ValueError):
                offline.audit(self.directory)

    def test_missing_or_duplicated_cases(self):
        for name, row in self.reports.items():
            if name != "local.json":
                cases = dict(row["cases"])
                cases.pop(next(iter(cases)))
                self.reject(name, ("cases", cases))
        self.reject("local.json", ("checks", 0, "cancel"), ("mode", "live"))

    def test_synthetic_login_only(self):
        self.reject("login.json", ("external_network", True), ("live_login", True), ("real_inference", True),
                    ("local_status", "plan_grant", True), ("local_status", "api_key_route", 0),
                    ("cases", "fix", "release", True), ("cases", "status", "calls", ["/v1/responses"]),
                    ("cases", "bad_reasoning", "exit", 0), ("cases", "stale", "status", "verified"),
                    ("cases", "no_refresh_retry", "calls", ["/api/accounts/oauth/token"]))

    def test_one_use_and_lost_acknowledgement(self):
        calls = self.reports["mcp.json"]["cases"]["direct"]["methods"]
        self.reject("mcp.json", ("cases", "revoked", "methods", calls), ("cases", "mismatch", "methods", calls),
                    ("cases", "twice", "methods", calls + ["tools/call"]), ("cases", "lost", "pending", 0),
                    ("cases", "review-lost", "exit", 0), ("cases", "review-direct", "methods", calls))

    def test_grants_and_evidence(self):
        self.reject("agent-addons.json", ("cases", "no_grants", "mcp_requests", 1),
                    ("cases", "no_grants", "cli_grant_denied_before_dispatch", False),
                    ("cases", "selected", "effects", ["local", "local", "mcp"]),
                    ("cases", "selected", "checkout_unchanged", 1), ("cases", "selected", "reviewed", False),
                    ("cases", "selected", "references", 0, "from", 42),
                    ("cases", "selected", "references", 1, "content", "f"*64),
                    ("cases", "selected", "references", 1, "revision", "f"*64))

    def test_unknown_fields_and_duplicate_keys(self):
        self.reject("local.json", ("other", "private"), ("checks", 1, "unknown"))
        path = self.directory / "local.json"
        path.write_bytes(b'{"mode":"live",' + path.read_bytes()[1:])
        with self.assertRaisesRegex(ValueError, "Duplicate field"):
            offline.audit(self.directory)


if __name__ == "__main__":
    unittest.main()
