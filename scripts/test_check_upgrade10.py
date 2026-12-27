"""Unit checks for the upgrade gate. These use no package, executable or network."""
from copy import deepcopy
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

import check_upgrade10 as gate


def fixture_build(checksum, size):
    return [dict(schema="bolt.build/1", revision="a" * 40, checkpoint=True),
            dict(target="x86_64-unknown-linux-musl", label=gate.LINUX, bytes=size, sha256=checksum,
                 elf_interpreter=None, image_override=None, exit=0)]


def jsonl(rows):
    return b"".join(gate.canonical(row) + b"\n" for row in rows)


class Temp(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))


class Inputs(Temp):
    def test_published_executable_and_fixture_match_committed_history(self):
        revision, receipt = gate.historical()
        self.assertEqual(revision, "0fe0e4bb0a255ea404045e65f1c5cfbbcdad477c")
        self.assertEqual(receipt["alpha8_sha256"], gate.OLD)
        self.assertEqual(gate.digest(gate.diff(b"Gray")), receipt["patch_sha256"])
        self.assertEqual(gate.contract_id(receipt["alpha8_checker"]),
                         "6fd5eada8c97299e501048ca20d5d0145c22e3a921ef22c35c61192b4dde0cde")
        self.assertEqual(gate.expect_patch(b"Silver")["candidate"],
                         "dd27d330ab7846f90c621cc5da80a704e13846b396d0101ef697085fea7c946a")

    def test_wrong_archive_rejected_before_parsing_or_execution(self):
        archive = self.root / "untrusted.tar.gz"
        archive.write_bytes(b"untrusted")
        with mock.patch.object(gate.tarfile, "open") as unpack, self.assertRaisesRegex(ValueError, "archive"):
            gate.unpack_prior(archive, self.root / "bh")
        unpack.assert_not_called()
        self.assertFalse((self.root / "bh").exists())

    def test_release_manifest_requires_one_exact_record(self):
        header, row = fixture_build("b" * 64, 10)
        self.assertEqual(gate.build(jsonl([header, row]), 10, row["sha256"]), header["revision"])
        for records in ([header], [header, row, row], [dict(header, checkpoint=1), row],
                        [header, dict(row, exit=False)], [header, dict(row, bytes=11)],
                        [header, dict(row, sha256="e" * 64)], [header, dict(row, image_override="unknown")],
                        [header, dict(row, target="x86_64-unknown-linux-gnu")]):
            with self.subTest(records=records), self.assertRaises(ValueError):
                gate.build(jsonl(records), 10, row["sha256"])

    def test_changed_executable_is_never_made_runnable(self):
        binary, copied, builds = (self.root / n for n in ("in", "copy", "builds"))
        binary.write_bytes(b"binary")
        builds.write_bytes(jsonl(fixture_build(gate.digest(b"edited"), len(b"binary"))))
        with self.assertRaisesRegex(ValueError, "build receipt"):
            gate.candidate(binary, copied, builds)
        self.assertFalse(copied.stat().st_mode & 0o111)

    def test_new_turn_cannot_rewrite_even_an_identical_prior_journal(self):
        journal = self.root / "original.bolt"
        journal.write_bytes(b"fixed")
        before = gate.tree(self.root)
        (self.root / "new.bolt").write_bytes(b"next")
        allowed = {".", "new.bolt"}
        gate.unchanged(before, gate.tree(self.root), allowed)
        replacement = self.root / "swap"
        replacement.write_bytes(journal.read_bytes())
        replacement.replace(journal)
        with self.assertRaises(ValueError):
            gate.unchanged(before, gate.tree(self.root), allowed)
        (self.root / "fake").symlink_to(journal)
        with self.assertRaises(ValueError):
            gate.tree(self.root)


class Evidence(Temp):
    def test_strict_event_completion(self):
        first = dict(schema="bolt.event/1", seq=1, event="decision_required")
        last = dict(schema="bolt.event/1", seq=2, status="answered", exit=0, event="terminal")

        def parse(data):
            return gate.stream("sample", CompletedProcess([], 0, data, b""), "answered", 1)

        good = jsonl([first, last])
        self.assertEqual(parse(good)[-1], last)
        for body in (good[:-1], good + good, jsonl([last]), jsonl([first, dict(last, exit=False)]),
                     jsonl([first, dict(last, seq=1)]), jsonl([first, dict(last, status="verified")]),
                     good.replace(b'"seq":2', b'"seq":3,"seq":2')):
            with self.subTest(body=body), self.assertRaises(ValueError):
                parse(body)

    def test_historical_claims_must_be_present_and_stale(self):
        before = [dict(id="intent", origin="developer", state="open"),
                  dict(id="effects", origin="policy", state="supported")]
        before.extend(dict(id=f"{phase}.{n}", origin="operator contract", state="supported", evidence_refs=["e"])
                      for phase in ("baseline", "candidate") for n in range(1, 4))
        after = before[:2] + [dict(row, state="stale") for row in before[2:]]
        gate.historical_claims(before, after, True)
        for rows in (before, after[:-1], [*after[:-1], dict(after[-1], evidence_refs=[])]):
            with self.assertRaises(ValueError):
                gate.historical_claims(before, rows, True)
        with self.assertRaises(ValueError):
            gate.historical_claims(before[:-1], after[:-1], True)

    def test_resealed_substitution_is_not_an_export_match(self):
        receipt = dict(status="verified", task="example")
        base, proof = gate.pretty([gate.manifest(gate.ORIGINAL)]), gate.pretty(receipt)
        (self.root / "base.json").write_bytes(base)
        (self.root / "receipt.json").write_bytes(proof)

        def package(change):
            (self.root / "change.patch").write_bytes(change)
            (self.root / "COMPLETE").write_text(gate.framed("bolt.export/1", base, change, proof))
            return gate.exact_export(self.root, receipt, b"Gray")

        self.assertEqual(package(gate.diff(b"Gray"))["status"], "verified")
        for data in (gate.diff(b"Silver"), gate.diff(b"Gray").replace(b"\r\n", b"\n")):
            with self.assertRaises(ValueError):
                package(data)
        (self.root / "unexpected").write_text("extra")
        with self.assertRaises(ValueError):
            package(gate.diff(b"Gray"))


class Replay(Temp):
    def setUp(self):
        super().setUp()
        old = gate.historical()[1]["alpha8_checker"]
        checker, binary = "d" * 64, "a" * 64
        self.builds = self.root / "builds.jsonl"
        self.builds.write_bytes(jsonl(fixture_build(binary, 12345)))
        exports = {}
        for side in ("forward.", "rollback."):
            for grade, word in (("verified", b"Gray"), ("partial", b"Silver")):
                tag = side + grade
                exports[tag] = dict(status=grade, base_sha256=gate.digest(gate.pretty([gate.manifest(gate.ORIGINAL)])),
                                    patch_sha256=gate.digest(gate.diff(word)), receipt_sha256=gate.digest(tag.encode()),
                                    seal=gate.digest((tag + ".seal").encode()), **gate.expect_patch(word))
        self.path = self.root / "report.json"
        self.record = gate.report(binary, 12345, self.builds, dict(checker=old, contract=gate.contract_id(old)),
                                  dict(checker=checker, contract=gate.contract_id(checker)),
                                  exports, gate.expected_outcomes())
        self.path.write_bytes(gate.canonical(self.record))

    def wrong(self, **updates):
        # Even if someone updates the outer checksum the policy still applies.
        data = dict(self.record, **updates)
        del data["capture_sha256"]
        data["capture_sha256"] = gate.digest(gate.canonical(data))
        self.path.write_bytes(gate.canonical(data))
        with self.assertRaises(ValueError):
            gate.audit(self.path, self.builds)

    def test_replay_never_executes_a_binary_and_pins_the_build(self):
        with mock.patch.object(gate.subprocess, "run") as launch:
            self.assertEqual(gate.audit(self.path, self.builds), self.record)
            launch.assert_not_called()
        with self.assertRaises(ValueError):
            gate.audit(self.path, None)
        self.wrong(alpha10_sha256="b" * 64)
        self.wrong(alpha10_contract="c" * 64)
        self.wrong(original_journals_unchanged=1)
        self.wrong(extra="unexpected")
        self.wrong(grants_restored=1)
        self.wrong(release_manifest_checked=False)

    def test_every_control_is_required(self):
        self.assertEqual(len(self.record["outcomes"]), 78)
        for label in self.record["outcomes"]:
            with self.subTest(label=label):
                rows = self.record["outcomes"].copy()
                del rows[label]
                self.wrong(outcomes=rows)

    def test_every_export_is_tied_to_the_known_patch_and_independent_receipt(self):
        for key, value in (("candidate", "c" * 64), ("patch_bytes", 1), ("status", "verified"),
                           ("receipt_sha256", self.record["exports"]["forward.partial"]["receipt_sha256"])):
            with self.subTest(key=key):
                exports = deepcopy(self.record["exports"])
                exports["rollback.partial"][key] = value
                self.wrong(exports=exports)
