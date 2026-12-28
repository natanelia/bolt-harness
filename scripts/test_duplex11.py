"""Check complete pipe and echo records without running the client."""
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import check_duplex11 as lab
import check_release11 as gate


class Duplex(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("replay executed a command")))
        self.folder = gate.LAB / "interactive"
        self.raw = gate.read(self.folder / "duplex.json")
        self.report = gate.core.parse(self.raw)

    def test_diagnostic_loss_and_required_loss_are_different(self):
        result = lab.audit(self.report)
        self.assertEqual(result["interactive"]["status"], "answered")
        self.assertEqual(result["duplex"]["status"], "unresolved")
        self.assertEqual(result["echo_us"]["n"], 100)
        self.assertGreater(result["echo_us"]["p95"], 0)
        self.assertFalse(gate.duplex_check(self.folder, None)["bundled"])

    def test_wrong_metrics_and_claims_cannot_pass(self):
        for keys, replacement in (
            (("binary",), "different"), (("mib",), 499),
            (("drivers", "check_chat.py"), "other"), (("count",), 1),
            (("interactive", "echo", 0, "at_mib"), 0),
            (("interactive", "echo", 99, "at_mib"), 500),
            (("interactive", "echo", 9, "echo_us"), -1),
            (("interactive", "metrics", "bytes_err"), 1),
            (("interactive", "metrics", "diagnostics", "withheld"), 0),
            (("interactive", "metrics", "diagnostics", "lost", 0, 0), 0),
            (("duplex", "status"), "answered"),
            (("duplex", "metrics", "command_exit"), False),
            (("duplex", "metrics", "truncated"), False),
            (("duplex", "metrics", "stdout_lost", 0), 0),
            (("duplex", "metrics", "effect_id"), self.report["interactive"]["metrics"]["effect_id"]),
        ):
            data = target = deepcopy(self.report)
            for key in keys[:-1]:
                target = target[key]
            target[keys[-1]] = replacement
            with self.subTest(case=keys), self.assertRaises(ValueError):
                lab.audit(data)

    def test_report_and_recorders_must_match_archive(self):
        build = SimpleNamespace(series="evidence/alpha11/")
        sample = build.series + "interactive/duplex.json"
        paths = {sample: gate.sha(self.raw)}
        for name, stamp in lab.drivers().items():
            key = ("tests/fixtures/" if name == "codex_cli.py" else "scripts/") + name
            paths[key] = stamp
        bundle = SimpleNamespace(common=paths)
        self.assertTrue(gate.duplex_check(self.folder, build, bundle)["bundled"])
        for name in paths:
            altered = SimpleNamespace(common=dict(paths, **{name: "0"*64}))
            with self.subTest(file=name), self.assertRaises(ValueError):
                gate.duplex_check(self.folder, build, altered)


if __name__ == "__main__":
    unittest.main()
