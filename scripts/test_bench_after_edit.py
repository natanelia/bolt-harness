"""Offline falsification checks for the extra local decoding constraint."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bench_after_edit as candidate


def example():
    # The fixtures here describe availability, never the desired action or answer.
    after = dict(base="r1", changed=["a.py"], fresh=[dict(span="s2")], patch_bytes=115)
    state = dict(mode="chat", continued=False, base="r1", checks=dict(required=None),
                 permissions=dict(live=False, host_commands=False, project_edits=True),
                 recent=[dict(op="change", base="r1", result=after)])
    branches = [dict(properties=dict(op=dict(enum=[name])), ordinal=i) for i, name in
                enumerate(("inspect", "change", "finish", "change", "inspect"))]
    schema = dict(properties=dict(action=dict(anyOf=branches), other={"type": "string"}))
    return state, schema


class AfterEdit(unittest.TestCase):
    def test_aborted_trace_is_incomplete_even_with_two_real_saves(self):
        lab = candidate.trial
        evidence = Path(__file__).resolve().parents[1]/"evidence/development/opening"
        path = evidence/"after-edit-incomplete.jsonl"
        self.assertEqual(lab.lab.sha(path), "8aeb0d29d0b4cd8c59e4b23f0142f3684f9c713a588646a8616df7f2de451107")
        with self.assertRaises(ValueError):
            lab.audit(path, "choices")
        header, *rows = map(json.loads, path.read_bytes().splitlines())
        self.assertEqual(lab.wire(header["config"]), lab.wire(candidate.config("choices")))
        for row in rows:
            lab.check(row, "choices")
        self.assertEqual([(r["case"], r["task"]) for r in rows], list(lab.TRIALS[::-1][:7]))
        self.assertEqual(lab.summary(rows)["exact_saves"], 2)
        self.assertEqual([r["status"] for r in rows[-2:]], ["exhausted", "exhausted"])
        scripted = lab.audit(evidence/"after-edit-scripted.jsonl", "scripted")
        self.assertEqual(lab.summary(scripted)["exact_saves"], 6)

    def test_only_change_removed_and_original_schema_survives(self):
        state, schema = example()
        original = deepcopy((state, schema))
        result = candidate.after_edit(state, schema)
        self.assertEqual((state, schema), original)
        expected = deepcopy(schema)
        variants = expected["properties"]["action"]["anyOf"]
        variants[:] = [variants[n] for n in (0, 2, 4)]
        self.assertEqual(result, expected)
        # Model can choose a new inspection, after which an edit is available again.
        state["recent"].append(dict(op="inspect", base="r1", result=dict(span="s3")))
        self.assertIs(candidate.after_edit(state, schema), schema)

    def test_unknown_scopes_and_ambiguous_transitions_are_unchanged(self):
        for change in (
            lambda s: s.update(continued=True),
            lambda s: s.update(mode="ask"),
            lambda s: s.update(addons={}),
            lambda s: s["permissions"].update(sandboxed=True),
            lambda s: s["permissions"].update(project_edits=False),
            lambda s: s["permissions"].update(host_commands=True, live=True),
            lambda s: s["checks"].update(required="unit"),
            lambda s: s.update(recent=[]),
            lambda s: s.update(base="r0"),
            lambda s: s.update(base="r2"),
            lambda s: s["recent"][0].update(op="inspect"),
            lambda s: s["recent"][0]["result"].update(base="r2"),
            lambda s: s["recent"][0]["result"].update(fresh=[]),
            lambda s: s["recent"][0]["result"].update(changed=[]),
            lambda s: s["recent"][0]["result"].update(patch_bytes=0),
            lambda s: s["recent"][0]["result"].update(rejected="stale"),
            lambda s: s.pop("permissions"),
            lambda s: s.pop("checks"),
        ):
            state, schema = example()
            change(state)
            with self.subTest(line=change.__code__.co_firstlineno):
                self.assertIs(candidate.after_edit(state, schema), schema)

    def test_no_new_branches_or_forced_finish(self):
        for missing in ("inspect", "finish", "change"):
            state, schema = example()
            branches = schema["properties"]["action"]["anyOf"]
            branches[:] = [b for b in branches if b["properties"]["op"]["enum"] != [missing]]
            self.assertIs(candidate.after_edit(state, schema), schema)
        state, _ = example()
        for bad in (None, {}, dict(properties=None), dict(properties=dict(action=[]))):
            self.assertIs(candidate.after_edit(state, bad), bad)


if __name__ == "__main__":
    unittest.main()
