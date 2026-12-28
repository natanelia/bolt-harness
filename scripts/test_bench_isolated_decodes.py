"""Integrity of the paired single-use-peer trial. No model or Bolt executable needed."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bench_isolated_decodes as lab
from bench_release_decodes import driver as release


ROOT = Path(__file__).resolve().parents[1] / "evidence/development/opening"
SCRIPTED = ROOT / "isolated-scripted.jsonl"


class IsolatedDecodes(unittest.TestCase):
    def test_complete_control_has_twenty_four_fresh_tasks_and_total_cost(self):
        with patch("subprocess.Popen", side_effect=AssertionError):
            rows = lab.audit(SCRIPTED, True)
        self.assertEqual(len(rows), 24)
        self.assertEqual(sum(r["arm"] == "usual" for r in rows[::2]), 6)
        for task in ("ask", "fix"):
            self.assertEqual(sum(r["arm"] == "usual" and r["observation"]["task"] == task
                                 for r in rows[::2]), 3)
        for result in lab.summary(rows).values():
            self.assertEqual((result["exact_saves"], result["exact_answers"]), (6, 6))
            self.assertGreater(result["total_us"], result["wall_us"]+result["peer_launch_us"])
        with self.assertRaises(ValueError):
            lab.audit(SCRIPTED, False)

    def test_opening_repaired_bytes_are_not_confirmed_saves(self):
        with patch("subprocess.Popen", side_effect=AssertionError):
            rows = lab.audit(ROOT / "isolated-paired.jsonl", False)
            base, focus = (lab.summary(rows)[key] for key in ("usual", "inspect_again"))
        for arm, saves in ((base, 0), (focus, 3)):
            self.assertEqual((arm["exact_answers"], arm["exact_candidates"], arm["exact_saves"]), (2, 6, saves))
        self.assertTrue(base["complete"])
        self.assertFalse(focus["complete"])
        self.assertEqual((focus["reported"]["reported_turns"], focus["reported"]["local_requests"]), (23, 24))
        self.assertEqual(focus["status"]["provider"], 1)
        delivered = [r["observation"] for r in rows if r["observation"]["task"] == "fix"
                     and r["observation"]["grade"]["delivered"]]
        self.assertEqual({r["case"] for r in delivered}, {"python", "backoff", "locale"})
        self.assertTrue(all(r["status"] == "partial" for r in delivered))

    def test_different_binaries_are_distinct_experiments(self):
        path = ROOT/"preview-scripted.jsonl"
        with patch("subprocess.Popen", side_effect=AssertionError):
            rows = release.audit(path, True)
            for result in release.summary(rows).values():
                self.assertEqual((result["exact_saves"], result["exact_answers"]), (6, 6))
            with self.assertRaisesRegex(ValueError, "identity"):
                release.audit(SCRIPTED)
            with self.assertRaisesRegex(ValueError, "identity"):
                lab.audit(path)
            with self.assertRaisesRegex(ValueError, "presentation mismatch"):
                lab.trial.compare([r["observation"] for r in lab.audit(SCRIPTED)[::2]],
                                  [r["observation"] for r in rows[::2]])

    def test_after_edit_filter_never_activated_on_the_release_model_run(self):
        with patch("subprocess.Popen", side_effect=AssertionError):
            rows = release.audit(ROOT / "preview-paired.jsonl", False)
            controls = release.audit(ROOT / "preview-scripted.jsonl", True)
        self.assertEqual(len(rows), 24)
        for group in (rows, controls):
            for a, b in zip(group[::2], group[1::2], strict=True):
                x, y = a["observation"], b["observation"]
                self.assertEqual(x["actions"], y["actions"])
                self.assertEqual(x["grade"], y["grade"])
        for report in release.summary(rows).values():
            self.assertEqual((report["exact_answers"], report["exact_saves"], report["exact_candidates"]),
                             (1, 0, 0))
            self.assertEqual(report["reported"], dict(reported_turns=15, local_requests=15,
                                                      input_tokens=14856, output_tokens=458))
            self.assertEqual(report["status"], {"answered": 4, "partial": 3, "blocked": 5})
        self.assertFalse(any(e["op"] in ("change", "finish-change") for r in rows
                             for e in r["observation"]["actions"]))

    def test_invalid_evidence_cannot_be_joined_or_summarized(self):
        original = list(map(json.loads, SCRIPTED.read_bytes().splitlines()))
        with tempfile.TemporaryDirectory() as home:
            path = Path(home)/"invalid"
            for edit in (
                lambda records: records.pop(7),
                lambda records: records[1].update(total_us=1),
                lambda records: records[3].update(peer_launch_us=-1),
                lambda records: records[1].update(arm=records[2]["arm"]),
                lambda records: records[2]["observation"].update(id=records[1]["observation"]["id"]),
                lambda records: records[2]["observation"]["actions"][0].update(initial="0"*64),
                lambda records: records[0]["config"].update(fresh_peer=False),
                lambda records: records[-1]["summary"]["usual"].update(exact_saves=20),
            ):
                records = deepcopy(original)
                edit(records)
                data = b"".join(map(lab.wire, records[:-1]))
                records[-1]["digest"] = lab.hashlib.sha256(data).hexdigest()
                path.write_bytes(data + lab.wire(records[-1]))
                with self.subTest(line=edit.__code__.co_firstlineno), self.assertRaises(ValueError):
                    lab.audit(path)
            path.write_bytes(b"".join(map(lab.wire, original[:-1])))
            with self.assertRaises(ValueError):
                lab.audit(path)


if __name__ == "__main__":
    unittest.main()
