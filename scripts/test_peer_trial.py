"""Replay generated local trials. No installed model, socket or guest is needed."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

import bench_peer as lab
import check_local_stop as stop

ROOT = lab.ROOT / "evidence/development/local"


class TrialAudit(unittest.TestCase):
    def test_correctness_requires_the_answer_even_when_cited(self):
        _, rows = lab.audit(ROOT/"fixture.jsonl")
        self.assertEqual([lab.exact(r) for r in rows], [False, False, True, True])
        ask, _, fix, _ = rows
        self.assertTrue(ask["cited"])
        self.assertTrue(lab.exact(dict(ask, correct_answer=True)))
        for key in ("cited", "empty_patch"):
            self.assertFalse(lab.exact(dict(ask, correct_answer=True, **{key: False})))
        for key in ("exact_patch", "checks_passed", "checks_total"):
            self.assertFalse(lab.exact(dict(fix, **{key: False})))

    def test_incomplete_or_contaminated_trials_do_not_count(self):
        sample = list(map(json.loads, (ROOT/"fixture.jsonl").read_text().splitlines()))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"trial.jsonl"
            for case in ("omission", "order", "wrong_model", "checkout", "unresolved", "paid", "usage",
                         "calls", "receipt", "guest", "read_only", "green", "duplicate", "clock", "memory"):
                data = copy.deepcopy(sample)
                ask, fix = data[1], data[-2]
                if case == "omission":
                    data.pop(2)
                elif case == "order":
                    data[2], data[1] = data[1], data[2]
                elif case == "wrong_model":
                    ask["model"] = "1"*64
                elif case == "checkout":
                    ask["checkout_unchanged"] = False
                elif case == "unresolved":
                    fix["unresolved"] = 1
                elif case == "paid":
                    ask["usage"]["chatgpt_requests"] = 1
                elif case == "usage":
                    ask["usage"]["input_tokens"] = 4
                elif case == "calls":
                    ask["spans"].pop()
                elif case == "receipt":
                    fix["historical_match"] = False
                elif case == "guest":
                    ask["usage"]["guest_attempts"] = 1
                elif case == "read_only":
                    ask["usage"]["edits"] = 1
                elif case == "green":
                    fix["checks_passed"] = 2
                elif case == "duplicate":
                    fix["id"] = ask["id"]
                elif case == "clock":
                    fix["first_eligible_us"] = fix["elapsed_us"]+1
                elif case == "memory":
                    ask["peer_kib"]["VmHWM"] = 0
                with self.subTest(case=case), self.assertRaises(ValueError):
                    path.write_text("".join(json.dumps(d)+"\n" for d in data))
                    lab.audit(path)

    def test_stop_requires_both_sides_and_a_fresh_handshake(self):
        result = json.loads((ROOT/"fixture-stop.json").read_bytes())
        stop.audit(result)
        for key in ("controller_ns", "peer_ns", "signal_after_ns", "completed_checkpoints",
                    "reconnected", "exit", "edits"):
            trial = copy.deepcopy(result)
            trial["samples"][-1][key] = 1 if key == "edits" else 0
            with self.subTest(field=key), self.assertRaises(ValueError):
                stop.audit(trial)


if __name__ == "__main__":
    unittest.main()
