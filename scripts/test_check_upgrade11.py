"""Test the saved alpha.11 upgrade without using controllers, sockets or Git."""
import argparse
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import check_upgrade11 as gate

REPORT, BUILDS = gate.REPORT, gate.BUILDS


class Inputs(unittest.TestCase):
    def test_previous_app_is_tied_to_measured_build(self):
        pins = gate.prior()
        self.assertEqual(pins["alpha10_revision"], "d893691cdd8aa414b46f7cd577969747e1479185")
        self.assertEqual(pins["alpha10_sha256"], "486de4243c45810ce29954e9798472a3587e0a36422ce394c6a37d27fae2ff10")
        self.assertEqual(pins["alpha10_bytes"], 8771808)
        self.assertEqual(pins["alpha10_checker"], "a1b52fa15dade44bd835ecf903f2982a092df13eb0e0f59ab2605baa1143821d")

    def test_wrong_archive_never_opened_or_executed(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        bad = root / "archive"
        bad.write_bytes(b"not the app")
        with mock.patch.object(gate.tarfile, "open") as unpack, mock.patch.object(gate.subprocess, "Popen") as launch:
            with self.assertRaisesRegex(ValueError, "app archive"):
                gate.unpack_prior(bad, root / "bh")
            unpack.assert_not_called()
            launch.assert_not_called()
        self.assertFalse((root / "bh").exists())

    def test_managed_environment_cannot_start_capture(self):
        with mock.patch.dict(gate.os.environ, BOLT_MANAGED_POLICY=""), mock.patch.object(gate, "Fixture") as start:
            with self.assertRaises(ValueError):
                gate.capture(None, None)
            start.assert_not_called()

    def test_independent_observation_digests_and_grades(self):
        checker = gate.prior()["alpha10_checker"]
        self.assertEqual(gate.grade(checker)["observed_digest"],
                         "b96978be5ab7d7befce84d6b922571f8e71cc115eb85b85f398b8d3f3b4645ca")
        self.assertEqual(gate.grade(checker, b"Gray")["observed_digest"],
                         "65d586a97fff076a0be28176b49cb98b9e1c5378cc7e912e5edc15b3e86db687")
        failed = gate.grade(checker, b"Silver")
        self.assertEqual(failed["observed_digest"], "216b05cae14de8c8497f5fdf21163492edb329461d35c5a02aef1058545aeb55")
        self.assertEqual((failed["passed"], failed["failures"]), (2, ["new spelling"]))


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if (REPORT, BUILDS) == (gate.REPORT, gate.BUILDS) and not BUILDS.exists() and not REPORT.exists():
            raise unittest.SkipTest("No alpha.11 platform or upgrade records in this checkout")
        cls.saved = gate.parse(gate.contents(REPORT))
        cls.pins = gate.inputs(BUILDS)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "report.json"
        self.enterContext(mock.patch.object(gate.subprocess, "Popen", side_effect=AssertionError("Offline replay ran a command")))

    def rejected(self, data):
        # Recompute the capture checksum so the actual record checks must reject it.
        data.pop("capture_sha256")
        data["capture_sha256"] = gate.digest(gate.canonical(data))
        self.path.write_bytes(gate.canonical(data))
        with mock.patch.object(gate, "inputs", return_value=self.pins), self.assertRaises(ValueError):
            gate.audit(self.path, BUILDS)

    def mutate(self, path, value):
        with self.subTest(field=path):
            data = deepcopy(self.saved)
            cursor = data
            for part in path[:-1]:
                cursor = cursor[part]
            cursor[path[-1]] = value
            self.rejected(data)

    def test_replay_checks_exact_release_and_driver_without_binaries(self):
        self.assertEqual(gate.audit(REPORT, BUILDS), self.saved)
        self.assertEqual(len(self.saved["outcomes"]), 78)
        self.assertEqual(len(self.saved["exports"]), 4)
        for key in ("alpha10_archive_sha256", "alpha10_sha256", "alpha11_revision", "alpha11_sha256",
                    "alpha11_checker", "alpha11_inputs_sha256", "alpha11_linux_build_sha256"):
            self.mutate([key], "a" * len(self.saved[key]))
        self.mutate(["drivers", "scripts/check_sandbox.py"], "0" * 64)
        self.mutate(["production_ready"], True)
        self.mutate(["effects_replayed"], False)
        self.mutate(["unexpected"], 1)

    def test_only_header_and_linux_row_needed_but_both_are_bound(self):
        header, *rows = [gate.parse(line) for line in gate.contents(BUILDS).splitlines()]
        linux, = [r for r in rows if r["label"] == gate.LINUX]
        fragment = self.root / "builds.jsonl"

        def write(*parts):
            fragment.write_bytes(b"".join(gate.canonical(r) + b"\n" for r in parts))

        write(header, linux)
        self.assertEqual(gate.audit(REPORT, fragment), self.saved)
        for bad in ([header], [header, linux, linux], [dict(header, revision="1" * 40), linux],
                    [header, dict(linux, exit=False)], [header, dict(linux, sha256="0" * 64)],
                    [header, dict(linux, elapsed_us=linux["elapsed_us"] + 1)]):
            with self.subTest(parts=bad), self.assertRaises(ValueError):
                write(*bad)
                gate.audit(REPORT, fragment)

    def test_duplicate_or_missing_evidence(self):
        self.path.write_bytes(b'{"schema":"unexpected",' + gate.canonical(self.saved)[1:])
        with self.assertRaisesRegex(ValueError, "Repeated JSON field"):
            gate.audit(self.path, BUILDS)
        for field in ("claims", "receipts", "checkpoints", "sandboxed", "rechecks", "exports", "outcomes"):
            with self.subTest(field=field):
                data = deepcopy(self.saved)
                del data[field]
                self.rejected(data)

    def test_history_and_authority_are_not_restored(self):
        self.mutate(["outcomes", "rollback.missing_grant"], "answered")
        self.mutate(["outcomes", "torn.new.audit"], "answered")
        self.mutate(["outcomes", "swapped.old.resume"], "answered")
        self.mutate(["checkpoints", 1, "audit", "grants_restored"], 1)
        self.mutate(["checkpoints", 2, "audit", "context_restored"], True)
        self.mutate(["checkpoints", 2, "journals", 0], "0" * 64)
        raw = self.saved["checkpoints"][1]["checkpoint"]
        self.mutate(["checkpoints", 1, "checkpoint"], raw[:-2])
        # A recomputed checksum on the rollback copy can't rebind an older turn.
        data = deepcopy(self.saved)
        item = data["checkpoints"][2]
        body = bytearray.fromhex(item["checkpoint"])
        body[88] ^= 1
        digest = gate.digest(b"bolt.session-list/1BHS1" + item["audit"]["session"].encode()
                             + body[8:40] + body[72:] + body[4:8])
        body[40:72] = bytes.fromhex(digest)
        item["checkpoint"] = body.hex()
        self.rejected(data)

    def test_exports_rechecks_and_claim_freshness(self):
        for side in ("forward", "rollback"):
            good, weak = side + ".verified", side + ".partial"
            self.mutate(["exports", good, "seal"], "a" * 64)
            self.mutate(["receipts", weak, "host_changes"], 0)
            self.mutate(["claims", good + ".explain", 0, "state"], "supported")
            self.mutate(["claims", good + ".claims", 5, "evidence_refs"], [])
            self.mutate(["rechecks", weak, "after", "passed"], 3)
            self.mutate(["rechecks", good, "checker"], self.saved["receipts"][good]["checker"])
            self.mutate(["rechecks", good, "task"], self.saved["receipts"][good]["task"])
        self.mutate(["receipts", "forward.verified", "parent", "status"], "verified")

    def test_private_review_cannot_become_a_verified_patch_or_restore_effects(self):
        for side in ("forward", "rollback"):
            path = ["sandboxed", side]
            self.mutate(path + ["reader_export"], "answered")
            self.mutate(path + ["downgrade_view_blocked"], False)
            self.mutate(path + ["downgrade_export_blocked"], 1)
            self.mutate(path + ["patch"], self.saved["sandboxed"][side]["patch"].replace("60", "80"))
            self.mutate(path + ["sandboxed", "verified"], True)
            self.mutate(path + ["review", "changes", 0, "after", "mode"], 0o644)
            self.mutate(path + ["recovery", "events", 2, "effect"], "0" * 32)
            self.mutate(path + ["recovery", "effects_replayed"], 1)
            self.mutate(path + ["reader_reasons"], ["partial"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, default=REPORT)
    parser.add_argument("--builds", type=Path, default=BUILDS)
    args, rest = parser.parse_known_args()
    REPORT, BUILDS = args.report, args.builds
    unittest.main(argv=[__file__, *rest])
