"""No inference, model weights, subprocesses, credentials, networking or program execution needed."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import counterexamples
import run
import worker

ROOT = Path(__file__).resolve().parent
CONTROL = ROOT / "scripted.jsonl"


class Trials(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch("subprocess.Popen", side_effect=AssertionError("Replay launched a program")):
            cls.entries = run.replay(CONTROL)
            cls.openings, _ = run.load_controls(CONTROL)
        cls.rows = {r["observation"]["case"]: r["observation"] for r in cls.entries}

    def test_unique_projects_balanced_orders_and_work(self):
        self.assertEqual(len(self.rows), 12)
        self.assertEqual(len({c["path"] for c in run.CASES.values()}), 12)
        self.assertEqual(len(self.openings), len({r["initial"] for r in self.openings.values()}))
        for arm in run.ARMS:
            cases = [run.CASES[n] for n, _, first in run.PAIRS[::2] if first == arm]
            self.assertEqual(sum(c["kind"] == "question" for c in cases), 3)
            self.assertEqual(sum(bool(c.get("support")) for c in cases), 1)
            self.assertEqual(sorted(Path(c["path"]).suffix for c in cases), [".js", ".js", ".py", ".py", ".ts", ".ts"])
        self.assertEqual(sum(r["permission"] == "trusted" and r["task"] == "question"
                             for r in self.rows.values()), 3)
        self.assertTrue(all(r["grade"]["delivered"] for r in self.rows.values()))

    def test_real_wrong_answers_saves_and_withheld_action(self):
        counterexamples.audit(ROOT / "counterexamples.jsonl")

    def test_wrong_location_digest_revision_and_content_are_not_citations(self):
        for k, v in (("line", 99), ("revision", "0"*64), ("content", "0"*64), ("to", 7), ("path", "elsewhere.py")):
            row = deepcopy(self.rows["c01"])
            row["refs"][0][k] = v
            self.assertFalse(run.grade(row)["cited"])

    def test_two_definitions_require_both_lines(self):
        for row in self.rows.values():
            if len(row["refs"]) == 2:
                for ref in row["refs"]:
                    mutated = dict(row, refs=[ref, ref])
                    self.assertFalse(run.grade(mutated)["delivered"])

    def test_cannot_award_answer_for_attempted_edit_even_if_checkout_reverted(self):
        row = self.rows["c03"]
        for updates in (dict(actions=[dict(op="finish-change")]), dict(modified=["climate.js"]),
                        dict(host_changes=True), dict(unresolved=1), dict(patch="a"*64)):
            self.assertFalse(run.grade(dict(row, **updates))["delivered"])

    def test_exact_patch_needs_actual_correct_save_no_changed_neighbor(self):
        row = self.rows["c12"]
        for updates in (dict(saved=False), dict(backups=[]), dict(project=row["base"]), dict(status="verified"),
                        dict(patch="0"*64), dict(modified=["canvas.ts", "shape.ts"])):
            self.assertFalse(run.grade(dict(row, **updates))["delivered"])

    def test_substitute_or_truncate_scripted_preflight(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "part"
            path.write_bytes(CONTROL.read_bytes()[:-128])
            with self.assertRaises(ValueError):
                run.load_controls(path)
            with self.assertRaisesRegex(ValueError, "Different adapter"):
                run.replay(CONTROL, approved="1"*64)

    def fake(self):
        # In-memory only. Emulate a completed native call so the audit's
        # model-specific checks can be tested in a Python-only environment.
        record = deepcopy(self.entries[0])
        record["arm"] = "candidate"
        row = record["observation"]
        row["fixture"] = False
        row["model"] = run.p.MODEL
        row["usage"].update(input_tokens=11, output_tokens=3)
        row["local"][0]["tokens"].update(input=11, output=3)
        row["model_trace"] = [dict(offered=dict(row["actions"][0]["expected"], messages="0"*64),
                                   usage=dict(input=11, output=3))]
        return record

    def test_intervention_cost_outcome_and_coverage(self):
        record = self.fake()
        run.check(record, ("c01", "question", "candidate"), False, self.openings)
        totals = run.counts([record])
        self.assertEqual((totals["changed_tasks"], totals["delivered_after_change"]), (1, 1))
        self.assertEqual(totals["model_tokens"], {"input": 11, "output": 3})

    def test_reject_disagreement_between_raw_generation_and_controller(self):
        record = self.fake()
        record["observation"]["model_trace"][0]["usage"]["output"] += 1
        with self.assertRaisesRegex(ValueError, "usage differ"):
            run.check(record, ("c01", "question", "candidate"), False, self.openings)

    def test_baseline_forbids_changed_messages_or_missing_trace(self):
        record = self.fake()
        record["arm"] = "guided"
        with self.assertRaisesRegex(ValueError, "Control presentation"):
            run.check(record, ("c01", "question", "guided"), False, self.openings)
        record["observation"]["model_trace"] = [{}]
        with self.assertRaisesRegex(ValueError, "without a model request"):
            run.check(record, ("c01", "question", "guided"), False, self.openings)

    def test_changed_first_schema_is_not_a_pair(self):
        record = self.fake()
        record["observation"]["actions"][0]["schema"] = "5"*64
        with self.assertRaisesRegex(ValueError, "Opening"):
            run.check(record, ("c01", "question", "candidate"), False, self.openings)


class Worker(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.object(worker, "TRACE", self.root / run.TRACE))

    def test_observer_sees_final_model_presentation_and_usage_once(self):
        class Backend:
            def create_chat_completion(self, **kwargs):
                return {"usage": {"prompt_tokens": 10, "completion_tokens": 2}}

        peer = SimpleNamespace(guide_actions=None, operation_first=None, checked_runtime=lambda cls: cls)
        decisions = worker.Decisions(peer, self.root / "unused")
        decisions.instrument()
        fake = self.root / "adapter.py"
        fake.write_text(
            "def install(peer):\n"
            "    old = peer.checked_runtime\n"
            "    def altered(cls):\n"
            "        class Shorter(old(cls)):\n"
            "            def create_chat_completion(self, **opts):\n"
            "                opts['messages'] = [{'role':'user','content':'new'}]\n"
            "                return super().create_chat_completion(**opts)\n"
            "        return Shorter\n"
            "    peer.checked_runtime = altered\n")
        worker.plugin(peer, [(str(fake), sha256(fake.read_bytes()).hexdigest())])
        decisions.decoding, decisions.turn = True, 1
        model = peer.checked_runtime(Backend)()
        args = dict(messages=[dict(role="user", content="prior")],
                    response_format=dict(type="json_object", schema={"b": 1, "a": 2}), temperature=0, max_tokens=4096)
        model.create_chat_completion(**args)
        note, = run.observations(self.root, 1)
        self.assertEqual(note["offered"]["model_bytes"], 3)
        self.assertEqual(note["usage"], dict(input=10, output=2))
        self.assertEqual(note["offered"]["grammar"], sha256(b'{"b":1,"a":2}').hexdigest())
        with self.assertRaisesRegex(ValueError, "One decode"):
            model.create_chat_completion(**args)
        with self.assertRaisesRegex(ValueError, "source changed"):
            worker.plugin(peer, [(str(fake), "0"*64)])

    def test_incomplete_decode_reports_attempt_and_no_imputed_tokens(self):
        worker.record(worker.TRACE, turn=1, offered={"model_bytes": 20})
        self.assertNotIn("usage", run.observations(self.root, 1)[0])
        worker.record(worker.TRACE, turn=1, offered={"model_bytes": 20})
        with self.assertRaisesRegex(ValueError, "sequence"):
            run.observations(self.root, 1)

    def test_generation_bounds_fixed(self):
        args = dict(messages=[dict(role="user", content="prior")],
                    response_format=dict(type="json_object", schema={}), temperature=0, max_tokens=4096)
        for change in (dict(temperature=1), dict(max_tokens=9000), dict(tools=[]), dict(messages=[])):
            with self.assertRaises(ValueError):
                worker.model_note(dict(args, **change))


if __name__ == "__main__":
    unittest.main()
