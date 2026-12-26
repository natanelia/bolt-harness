"""Exercise the binding between the alpha.8 evidence sets. No external process or service."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

import check_alpha8 as release


class Release(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.enterContext(mock.patch.object(release, "LAB", self.folder))
        self.terminal = self.folder / "terminal"
        self.terminal.mkdir()
        self.receipt = self.folder / "receipt.json"
        self.receipt.write_bytes(b'{"passed":4}\n')

    def test_relative_names_and_body_are_both_bound(self):
        stamp = release.binding(self.folder)
        self.receipt.write_bytes(b'{"passed":3}\n')
        self.assertNotEqual(stamp, release.binding(self.folder))
        self.receipt.write_bytes(b'{"passed":4}\n')
        self.assertEqual(stamp, release.binding(self.folder))
        self.receipt.rename(self.terminal / "receipt.json")
        self.assertNotEqual(stamp, release.binding(self.folder))

    def test_bad_exit_cannot_be_removed_from_capture(self):
        path = self.terminal / "client-output.jsonl"
        data = (release.platforms.LAB / "terminal/client-output.jsonl").read_bytes()
        path.write_bytes(data)
        binary = release.bench_direct_call.BINARY
        self.assertEqual(release.output_loss(binary)["exit_mismatches"], ["interrupt-pages"])
        rows = [json.loads(row) for row in data.splitlines()]
        rows[-1]["actual_exit"] = 130
        path.write_text("".join(json.dumps(row) + "\n" for row in rows))
        with self.assertRaisesRegex(ValueError, "Missing or different observed exit failure"):
            release.output_loss(binary)

    def test_empty_and_added_observations(self):
        stamp = release.binding(self.folder)
        (self.folder / "README.md").write_text("Local commentary")
        self.assertEqual(stamp, release.binding(self.folder))
        extra = self.folder / "unknown.json"
        extra.touch()
        with self.assertRaises(ValueError):
            release.binding(self.folder)
        extra.write_bytes(b"{}")
        self.assertNotEqual(stamp, release.binding(self.folder))

    def test_soak_is_independent_and_can_never_be_partial(self):
        stamp = release.binding(self.folder)
        self.assertIsNone(release.paced("digest", False))
        with self.assertRaises(OSError):
            release.paced("digest", True)
        path = self.terminal / "soak.jsonl"
        path.write_bytes(b"{}\n")
        self.assertEqual(stamp, release.binding(self.folder))
        with self.assertRaises((ValueError, KeyError)):
            release.paced("digest", False)
        with mock.patch.object(release.previous, "soak", side_effect=ValueError("incomplete")) as check:
            with self.assertRaisesRegex(ValueError, "incomplete"):
                release.paced("digest", False)
            check.assert_called_once_with(path, "digest", cycles=168)

    def test_retention_has_an_explicit_identity_and_host(self):
        line = b'{"cpu":"c","threads":4,"machine":"x","kernel":"k","initial":{"memory_limit":"16"}}\n'
        other = self.terminal / "churn.jsonl"
        path = self.terminal / "soak.jsonl"
        other.write_bytes(line)
        path.write_bytes(line)
        with mock.patch.object(release.previous, "soak", return_value={"sessions": 10}):
            self.assertEqual(release.paced("digest", True),
                             {"sessions": 10, "sha256": release.sha(path)})
            for before, after in ((b'"x"', b'"y"'), (b'"16"', b'"32"'), (b':4,', b':8,')):
                path.write_bytes(line.replace(before, after))
                with self.assertRaisesRegex(ValueError, "host profile"):
                    release.paced("digest", True)

    def test_shared_screen_samples_cannot_replace_the_separate_run(self):
        path = self.folder / "pss.jsonl"
        path.write_bytes(b"same")
        (self.folder / "pss-shared.jsonl").write_bytes(b"same")
        with mock.patch.object(release.compare_recorded.bench_first_screen, "audit_pss", return_value=({}, {})):
            with self.assertRaisesRegex(ValueError, "reused observations"):
                release.screen_memory(self.folder)

    def test_screen_file_snapshot_requires_two_distinct_files_and_matching_runs(self):
        binary = dict(sha256="digest", bytes=3)
        before = dict(start={"time_ns": 2}, binaries={"bolt": binary})
        after = dict(before, start={"time_ns": 3})
        first = dict(start_ns=2, file=dict(binary, mtime_ns=1))
        second = dict(start_ns=3, file=dict(binary, mtime_ns=1))
        data = dict(schema="bolt.screen-files/1", same_file=False, paced_start_ns=1, observed_ns=4,
                    shared=first, separate=second)
        release.check_launch_files(data, before, after, 5)
        for change in (dict(same_file=True), dict(observed_ns=5), dict(paced_start_ns=2),
                       dict(shared=second), dict(separate=dict(second, file=dict(second["file"], bytes=4)))):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "Incorrect"):
                release.check_launch_files(dict(data, **change), before, after, 5)

    def test_memory_counters_cannot_be_reused_for_different_excerpts(self):
        peaks = {"cycles": 100, "kib": 32768, "source": "other"}
        excerpts = dict(peaks, source="original")
        with mock.patch.object(release.bench_ranges, "audit", return_value={}), \
             mock.patch.object(release.previous, "header", side_effect=[excerpts, peaks]):
            with self.assertRaisesRegex(ValueError, "same approved workload"):
                release.read_peak("digest")

    def test_carrier_timings_recomputed_even_with_valid_artifact(self):
        data = dict(checkpoint_bytes={"state": 1}, control={"correct": {"create_us": 100}})
        with mock.patch.object(release.audit_offline, "load", return_value=data), \
             mock.patch.object(release.analyze_carrier, "analyze", return_value={"control": {}}):
            with self.assertRaisesRegex(ValueError, "Carrier"):
                release.carrier()

    def test_mismatched_controller_stops_before_any_measurement(self):
        linux = dict(bytes=self.receipt.stat().st_size, sha256="0" * 64)
        with mock.patch.object(release.platforms, "audit", return_value=({}, {"linux-x86_64": linux})), \
             mock.patch.object(release, "measurements") as read:
            with self.assertRaisesRegex(ValueError, "executable|release"):
                release.audit(self.receipt)
            read.assert_not_called()

    def test_links_are_never_evidence(self):
        path = self.terminal / "soak.jsonl"
        try:
            path.symlink_to(self.receipt)
        except OSError:
            self.skipTest("Requires local symlink support")
        with self.assertRaises(ValueError):
            release.binding(self.folder)
        with self.assertRaises(ValueError):
            release.paced("digest", False)
