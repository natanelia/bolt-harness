#!/usr/bin/env python3
"""Reject incomplete state dumps and altered model-to-Rust comparisons."""
import copy
import json
import unittest
from unittest.mock import patch

import model_decisions as m

STATE = """State 1:
state = [pc |-> "done", route |-> "agent", stops |-> {"exhausted", "cancelled"}, stopMark |-> 0,
         base |-> "none", change |-> "none", observation |-> "none",
         guests |-> 0, calls |-> 0, pending |-> FALSE, durable |-> TRUE,
         verdict |-> "cancelled", freshAtDelivery |-> FALSE]
"""


class InputBoundary(unittest.TestCase):
    def test_state_dump_requires_all_fields_and_distinct_states(self):
        with patch.dict(m.models.COVERAGE, BoltRepair=(1, 1, 1)):
            data, = m.states(STATE)
            for raw in ("", STATE + STATE, STATE.replace("calls", "guests"),
                        STATE.replace("0, pending", "0, alien |-> TRUE, pending"),
                        STATE.replace("cancelled", "unrecognized"), STATE+"bad"):
                with self.assertRaises(ValueError):
                    m.states(raw)
        self.assertEqual(m.facts(data)["stops"], ["cancelled", "exhausted"])
        self.assertNotIn("verdict", m.facts(data))
        self.assertNotIn("freshAtDelivery", m.facts(data))
        self.assertEqual(m.facts({**data, "freshAtDelivery": True})["stops"], [])

    def test_delivery_splits_include_only_known_inputs(self):
        data = dict(base="reproduced", route="external", observation="complete", pending=False,
                    change="correct", stops=["cancelled", "exhausted", "revoked", "stale"])
        self.assertEqual(list(m.splits(data)), [0, 1, 2, 8, 9, 10])
        data.update(observation="none", stops=["stale"])
        self.assertEqual(list(m.splits(data)), [0])
        data.update(pending=True)
        self.assertEqual(list(m.splits(data)), [0, 1])


class Comparison(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = m.ROOT/"evidence/formal/decisions.jsonl"
        raw = cls.path.read_bytes().splitlines()
        cls.rows = [json.loads(line) for line in raw[1:-1]]

    def test_recording(self):
        summary = m.recording(self.path)
        self.assertEqual(summary["terminal_states"], len(self.rows))
        self.assertGreater(summary["comparisons"], len(self.rows))
        self.assertEqual(set(summary["outcomes"]),
                         {"verified", "partial", "cancelled", "failed", "blocked", "exhausted", "stale", "unresolved"})

    def test_pending_guest_cannot_be_downgraded_to_cancelled(self):
        group = copy.deepcopy(next(r for r in self.rows if r["state"]["pending"]
                                   and "cancelled" in r["state"]["stops"]))
        group["cases"][0]["outcome"].update(exit=130, status="cancelled")
        with self.assertRaisesRegex(ValueError, "Exit differs"):
            m.validate([group])

    def test_lower_priority_reasons_and_delivery_cases_required(self):
        group = copy.deepcopy(next(r for r in self.rows if r["state"]["verdict"] == "cancelled"
                                   and r["state"]["observation"] == "mutatedInput"))
        m.validate([group])
        late = group["cases"].pop()
        with self.assertRaisesRegex(ValueError, "Missing delivery split"):
            m.validate([group])
        group["cases"].append(late)
        late["outcome"]["reasons"].remove("failed")
        with self.assertRaisesRegex(ValueError, "Lost or unexpected reason"):
            m.validate([group])

    def test_missing_assertion_cannot_be_promoted(self):
        group = copy.deepcopy(next(r for r in self.rows if r["state"]["observation"] == "truncated"
                                   and r["state"]["verdict"] == "partial"))
        group["cases"][0]["outcome"].update(exit=0, status="verified")
        with self.assertRaisesRegex(ValueError, "Exit differs"):
            m.validate([group])


if __name__ == "__main__":
    unittest.main()
