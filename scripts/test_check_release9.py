"""Exercise the alpha.9 replay boundary without launching any CLI, guest, or model."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, mock, skipUnless

import check_release9 as report


class Sessions(TestCase):
    def setUp(self):
        temp = self.enterContext(TemporaryDirectory())
        self.folder = Path(temp) / "offline"
        self.folder.mkdir()
        self.enterContext(mock.patch.object(report, "LAB", Path(temp)))
        self.old = dict(sha256="8" * 64, checker="a" * 64)
        self.binary = "9" * 64
        host = dict(bh_version=report.release.VERSION, bh_target=report.release.NATIVE,
                    host="Linux", machine="x86_64", os_release="fixture")
        self.current = dict(host=host, checker="b" * 64)
        outcomes = dict(create="answered", reject="failed", repair="verified", old_export="answered",
                        old_audit="answered", new_audit="answered", old_recover="answered",
                        new_recover="answered", old_claims="verified", new_review="stale",
                        new_claims="stale", deny_export="stale", deny_regrade="stale",
                        deny_from="blocked", deny_no_grant="blocked", new_turn="answered",
                        fresh_validation="verified", mixed_audit="answered", copy_audit="answered",
                        deny_torn_earlier="unresolved")
        self.rows = {
            "upgrade": dict(schema="bolt.cross-journal/1", alpha8_sha256=self.old["sha256"],
                            alpha8_checker=self.old["checker"], alpha9_sha256=self.binary,
                            alpha9_checker=self.current["checker"], verified_claims_made_stale=6,
                            original_journals_unchanged=True, checkout_unchanged=True,
                            original_grants_restored=0, effects_replayed=0,
                            patch_sha256="532fc45c3294c4cf986a95ebc0094aeed481082f55ff20d30892c552d60cbd70",
                            outcomes=outcomes),
            "cancel": dict(schema="bolt.host-cancel/1", binary_sha256=self.binary, **host,
                           driver_sha256=report.sha(report.ROOT / "scripts/check_host_cancel.py"),
                           manifest_checked=False, signal="SIGINT", status="cancelled",
                           recorded="cancelled", exit=130, effects_replayed=0, grants_restored=0,
                           completed_decisions=1, grouped_queries=3, calls=4,
                           scope="offline session, responsive output"),
            "vouchers": dict(schema="bolt.voucher-review/1", binary=self.binary, provider="session",
                             driver=report.sha(report.ROOT / "scripts/check_vouchers.py"),
                             extension=report.sha(report.ROOT / "examples/addons/vouchers.json"),
                             skill=report.sha(report.ROOT / "integrations/addons/review-pricing/SKILL.md"),
                             direct_cases=6, calls=8, counts=[1, 1, 1, 2], citations=3, checks=0,
                             host_changes=False),
        }
        for name in self.rows:
            self.write(name)
        self.assertEqual(self.replay()["upgrade"]["outcomes"], outcomes)

    def write(self, name, **change):
        data = dict(self.rows[name], **change)
        (self.folder / (name + ".json")).write_bytes(json.dumps(data).encode())

    def replay(self):
        return report.user_session(self.current, self.binary, self.old)

    def test_every_upgrade_outcome_is_required(self):
        expected = self.rows["upgrade"]["outcomes"]
        for case in expected:
            altered = expected.copy()
            del altered[case]
            self.write("upgrade", outcomes=altered)
            with self.subTest(case=case), self.assertRaisesRegex(ValueError, "upgrade"):
                self.replay()

    def test_replay_cannot_revive_history_or_swap_checker(self):
        for change in (dict(alpha9_checker=self.old["checker"]), dict(alpha8_sha256=self.binary),
                       dict(original_grants_restored=1), dict(effects_replayed=1), dict(patch_sha256="f" * 64), dict(patch_sha256=""),
                       dict(outcomes=dict(self.rows["upgrade"]["outcomes"], new_claims="verified"))):
            self.write("upgrade", **change)
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "upgrade"):
                self.replay()

    def test_interruption_and_voucher_are_bound_to_their_inputs(self):
        for name, changes in (
            ("cancel", dict(exit=5, recorded="answered", driver_sha256="0" * 64, grants_restored=False,
                            grouped_queries=2, os_release="other")),
            ("vouchers", dict(driver="0" * 64, skill="1" * 64, extension="2" * 64, host_changes=0,
                              calls=7, counts=[1, 1, 1, 1], citations=2)),
        ):
            for key, value in changes.items():
                self.write(name, **{key: value})
                with self.subTest(name=name, key=key), self.assertRaises(ValueError):
                    self.replay()
            self.write(name)


@skipUnless(sys.platform == "linux", "Linux release replay")
class Binding(TestCase):
    """Keep real corpus and executable validation. Stub the separately tested report readers."""
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.lab = root / "observations"
        self.soak = self.lab / "terminal/soak.jsonl"
        self.soak.parent.mkdir(parents=True)
        self.observation = self.lab / "data.json"
        self.observation.write_bytes(b'{"passed":true}')
        self.binary = root / "bh"
        self.binary.write_bytes(b"controller")
        self.digest = report.sha(self.binary)
        target = dict(bytes=self.binary.stat().st_size, sha256=self.digest)
        self.pins = dict(trial=target.copy(), control={"sha256": "8" * 64})
        self.enterContext(mock.patch("subprocess.Popen", side_effect=AssertionError))
        self.enterContext(mock.patch.dict(sys.modules, compare_release9=mock.Mock()))
        self.enterContext(mock.patch.object(Path, "cwd", return_value=report.ROOT))
        self.enterContext(mock.patch.object(report, "LAB", self.lab))
        self.enterContext(mock.patch.object(report, "PIN", report.check_alpha8.binding(self.lab)))
        self.maintenance = self.enterContext(mock.patch.object(
            report.release, "audit", return_value=dict(targets={report.release.NATIVE: target})))
        self.enterContext(mock.patch.object(report.report_prompt9, "releases", return_value=self.pins))
        self.enterContext(mock.patch.object(report.audit_formal9, "audit", return_value={}))
        self.enterContext(mock.patch.object(report.compare_recorded, "report", return_value="fixture"))
        for name in ("user_session", "functional", "instrumented", "runtime"):
            self.enterContext(mock.patch.object(report, name, return_value={}))

    def test_changed_corpus_before_and_during_replay(self):
        def change(*args):
            self.observation.write_bytes(b'{"passed":false}')
        report.instrumented.side_effect = change
        with self.assertRaisesRegex(ValueError, "during replay"):
            report.audit()
        self.maintenance.reset_mock()
        with self.assertRaisesRegex(ValueError, "incomplete"):
            report.audit()
        self.maintenance.assert_not_called()

    def test_executable_identity(self):
        self.assertTrue(report.audit(self.binary)["supplied_binary_checked"])
        self.binary.write_bytes(b"CONTROLLER")
        with self.assertRaisesRegex(ValueError, "executable"):
            report.audit(self.binary)
        self.binary.write_bytes(b"x")
        with mock.patch.object(report, "sha", side_effect=AssertionError("unexpected file read")):
            for path in (self.lab, self.binary):
                with self.subTest(path=path), self.assertRaisesRegex(ValueError, "executable"):
                    report.audit(path)

    def test_matching_symlink_is_not_an_executable(self):
        link = self.binary.with_suffix(".link")
        link.symlink_to(self.binary)
        with self.assertRaisesRegex(ValueError, "executable"):
            report.audit(link)

    def test_prompt_trial_must_match_current_controller(self):
        self.pins["trial"]["sha256"] = self.pins["control"]["sha256"]
        with self.assertRaisesRegex(ValueError, "different release"):
            report.audit()
        report.instrumented.assert_not_called()

    def test_paced_run_can_be_absent_but_never_incomplete(self):
        self.assertIsNone(report.audit()["paced"])
        with self.assertRaisesRegex(ValueError, "Missing paced"):
            report.audit(require_soak=True)
        self.soak.write_bytes(b"{}\n")
        with mock.patch.object(report.report_retention, "audit", side_effect=ValueError("truncated")) as audit:
            with self.assertRaisesRegex(ValueError, "truncated"):
                report.audit()
            audit.assert_called_once_with(self.soak, report.report_retention.ALPHA9)
        record = dict(binary=self.digest, final_guard=True, capture_sha256=report.sha(self.soak))
        with mock.patch.object(report.report_retention, "audit", return_value=record) as audit:
            self.assertEqual(report.audit(require_soak=True)["paced"], record)
            for k, v in (("final_guard", False), ("binary", "8" * 64), ("capture_sha256", "7" * 64)):
                audit.return_value = dict(record, **{k: v})
                with self.subTest(field=k), self.assertRaisesRegex(ValueError, "incomplete"):
                    report.audit()


class CheckpointOutput(TestCase):
    def test_exact_test_and_complete_inventory(self):
        raw = ("\nrunning 1 test\ntest sample ... ok\n\ntest result: ok. 1 passed; 0 failed; "
               "0 ignored; 0 measured; 175 filtered out; finished in 0.40s\n")
        path = Path(self.enterContext(TemporaryDirectory())) / "offline.txt"
        path.write_text(raw)
        self.assertEqual(report.unit_result(path, ["sample"]), ["sample"])
        for old, replacement in (("sample", "other"), ("175", "174"), ("1 passed", "0 passed"),
                                 ("0 ignored", "1 ignored"), ("... ok", "... ignored"), (raw, "\n")):
            path.write_text(raw.replace(old, replacement))
            with self.subTest(field=old), self.assertRaises(ValueError):
                report.unit_result(path, ["sample"])


class GuestAccounting(TestCase):
    def test_time_and_memory_follow_each_isolated_run(self):
        meter = report.analyze_carrier
        folder = report.LAB / "lanes"
        read = meter.lanes.stream
        # Run the real audit before changing only the meter's second read.
        recorded = report.carrier(meter.RELEASES["alpha.9"])
        self.assertEqual(recorded["scripted"]["launches"], 3)
        self.assertEqual(recorded["correct"]["launches"], 2)
        with self.assertRaisesRegex(ValueError, "Wrong Linux controller"):
            report.carrier(meter.RELEASES["alpha.8"])
        for field in ("create_us", "cleanup_us", "attach_us", "qemu_us", "peak"):
            def changed(*args):
                events = read(*args)
                receipt = events[-1]["receipt"]
                path = receipt["critical_path"]
                if field == "peak":
                    receipt["memory"]["qemu_peak_rss_kib"] += 1
                elif field == "qemu_us":
                    path["included_in_guest"][field] += 1
                else:
                    path["guest_host_intervals"][field] += 1
                return events

            with self.subTest(field=field), mock.patch.object(meter.lanes, "audit"), \
                    mock.patch.object(meter.lanes, "stream", side_effect=changed), \
                    self.assertRaisesRegex(ValueError, "Changed guest|Changed QEMU"):
                meter.analyze(folder, None, None, None, release="alpha.9")

    def test_a_changed_summary_cannot_replace_the_raw_observations(self):
        meter = report.analyze_carrier
        raw = report.load(report.LAB / "lanes/carrier.json")
        raw["control"]["correct"]["launches"] = 1
        with mock.patch.object(report, "load", return_value=raw), self.assertRaisesRegex(ValueError, "timings"):
            report.carrier(meter.RELEASES["alpha.9"])


class Measurements(TestCase):
    def setUp(self):
        self.pins = dict(control=dict(bytes=8, sha256="8" * 64, checker="a" * 64),
                         trial=dict(bytes=9, sha256="9" * 64, checker="b" * 64))
        self.binary = self.pins["trial"]["sha256"]
        self.timing = dict(pairs=100, binaries={}, checkers={},
                           warmup={"candidate": {"wrong_exits": 0}},
                           measured={"candidate": {"wrong_exits": 0}})
        for arm, key in (("control", "control"), ("candidate", "trial")):
            pin = self.pins[key]
            self.timing["binaries"][arm] = dict(bytes=pin["bytes"], sha256=pin["sha256"])
            self.timing["checkers"][arm] = pin["checker"]
        self.groups = {key: dict(shape=key, pairs=100) for key in ("narrow", "wide")}

        def search(path, binary, *, historical):
            self.assertIs(historical, True)
            self.assertEqual(binary, self.binary)
            return self.groups[path.stem]

        def readers(path):
            return {"paired.py": dict(audit=lambda _: self.timing),
                    "bench_grouped.py": dict(report=search)}[Path(path).name]

        self.enterContext(mock.patch.object(report.runpy, "run_path", side_effect=readers))
        self.enterContext(mock.patch.object(report.report_prompt9, "replay", return_value={}))
        self.enterContext(mock.patch.object(report.report_files9, "replay", return_value={}))
        self.enterContext(mock.patch.object(report.audit_tty9, "replay", return_value={}))
        self.assertEqual(self.replay()["searches"], self.groups)

    def replay(self):
        return report.instrumented(self.binary, self.pins)

    def test_cancellation_needs_both_checkers_and_all_exits(self):
        for row, field, wrong in (
            (self.timing["binaries"]["control"], "sha256", self.binary),
            (self.timing["checkers"], "candidate", self.pins["control"]["checker"]),
            (self.timing["checkers"], "control", self.pins["trial"]["checker"]),
            (self.timing, "pairs", 99),
            (self.timing["warmup"]["candidate"], "wrong_exits", 1),
            (self.timing["measured"]["candidate"], "wrong_exits", 1),
        ):
            with self.subTest(field=field), mock.patch.dict(row, {field: wrong}), self.assertRaises(ValueError):
                self.replay()

    def test_search_cannot_substitute_or_shorten_a_workload(self):
        for change in (dict(shape="narrow"), dict(pairs=99)):
            with self.subTest(change=change), mock.patch.dict(self.groups["wide"], change):
                with self.assertRaisesRegex(ValueError, "workload"):
                    self.replay()
