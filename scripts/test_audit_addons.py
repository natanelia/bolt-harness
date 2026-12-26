"""Mutate copies of the published reports. No installed CLI or live profile needed."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

import audit_addons as addons

HOST = "offline/host.json"
STOP = "offline/stop.json"
MCP = "cli/mcp.jsonl"


class AddonAudit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="bolt-addons-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in (HOST, STOP, MCP):
            path = self.root / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes((addons.LAB / name).read_bytes())
        self.binary = addons.load(self.root / HOST)["binary_sha256"]

    def reject(self, name, *changes):
        path = self.root / name
        original = path.read_bytes()
        report = addons.load(path, lines=name == MCP)
        for *keys, wrong in changes:
            with self.subTest(report=name, fields=keys):
                copy = deepcopy(report)
                obj = copy
                for key in keys[:-1]:
                    obj = obj[key]
                obj[keys[-1]] = wrong
                rows = copy if name == MCP else [copy]
                path.write_bytes(b"".join(json.dumps(row).encode() + b"\n" for row in rows))
                with self.assertRaises(ValueError):
                    addons.audit(self.root, self.binary)
        path.write_bytes(original)

    def test_coverage(self):
        self.assertEqual(addons.audit(self.root, self.binary),
                         dict(binary=self.binary, host_checklist=18, stops=8, restarts=24,
                              answered=["bolt", "codex", "claude", "pi"], registration_only=["agy"]))

    def test_build_and_driver_identity(self):
        wrong = "0" * 64
        with self.assertRaises(ValueError):
            addons.audit(self.root, wrong)
        self.reject(HOST, ("binary_sha256", wrong), ("bh_target", "macos-arm64"))
        self.reject(STOP, ("binary", wrong), ("fixture", wrong), ("driver", wrong))
        self.reject(MCP, (0, "sha256", wrong), (1, "server_sha256", wrong), (1, "version", "latest"),
                    (2, "sha256", wrong), (2, "demo_sha256", wrong), (3, "pricing_sha256", wrong),
                    (3, "peer_sha256", wrong), (4, "node_sha256", wrong), (4, "tree_sha256", wrong))

    def test_host_scope(self):
        self.reject(HOST, ("passed", 7, "addon_session"), ("guest", True), ("inference", 0),
                    ("prompt", "unreported data"))

    def test_settlement_and_restart(self):
        self.reject(STOP, ("cases", "interrupt-before-call", "tool_calls", 1),
                    ("cases", "interrupt-after-call", "pending", False),
                    ("cases", "code-interrupt-after-call", "exit", 130),
                    ("cases", "kill-before-call", "status", "verified"),
                    ("cases", "kill-after-call", "restart_messages", 1),
                    ("cases", "revoke-before-call", "settlement", "observed"),
                    ("cases", "revoke-after-call", "restart_exits", "review", 0),
                    ("cases", "revoke-lost-after-call", "restart_exits", "recover", 6))

    def test_discovery_and_use(self):
        calls = addons.load(self.root / MCP, lines=True)[1]["checks"]
        self.reject(MCP, (0, "checks", 0, "citation", "shop/pricing.py:6"),
                    (1, "checks", 2, "receipt_match", 1), (1, "checks", calls[:-1]),
                    (2, "checks", calls), (3, "checks", 2, "requests", 3),
                    (4, "checks", 2, "tools", 1, "mcp__bolt_demo__bolt_finish"))

    def test_missing_duplicate_and_oversized(self):
        path = self.root / MCP
        raw = path.read_bytes()
        first, *rest = raw.splitlines(keepends=True)
        for data in (first, raw + first, b"".join(rest), raw[:-2], b'{"arm":"unknown",' + raw[1:],
                     raw + b" " * 65536):
            path.write_bytes(data)
            with self.assertRaises(ValueError):
                addons.audit(self.root, self.binary)


if __name__ == "__main__":
    unittest.main()
