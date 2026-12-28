"""Exercise the proposed decoder without loading a model or running a project."""
import json
from pathlib import Path
import re
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import candidate
from candidate import actions

sys.path.insert(0, str(candidate.ROOT / "scripts"))
import test_peer_choices as legacy


TRIAL = candidate.load()
TEMPLATE, = re.findall(r'r#"(For a question answer with [^"]*.*?)"#',
                       (candidate.ROOT / "src/guidance.rs").read_text())


def view(index=1):
    return dict(path="sample.py", start=index, end=index, editable=True, more=index == 1, new_file=False,
                base="r0", span=f"s{index}", text="color = 'Grey'\n" if index == 1 else "keep = 42\n")


def current(split=False):
    result = dict(ranges=[view(), view(2)]) if split else view()
    return dict(permissions=dict(live=False, host_commands=False, project_edits=True), mode="chat",
                goal="Read @sample.py:1", instructions="Project chat", continued=False, base="r0",
                remaining_decisions=2,
                remaining_edits=None, checks=dict(required=None, candidate=None, baseline=None),
                files=[dict(path="sample.py", bytes=25, editable=True, create=False)], omissions=0,
                recent=[dict(base="r0", op="inspect", result=result)], response=TEMPLATE.format("r0", id="s1"))


def restricts(before, after):
    """Sufficient containment test for this positive, reference-free schema fragment."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        return before == after
    for field, original in before.items():
        if field not in after:
            return False
        new = after[field]
        if field == "anyOf":
            if not new or not all(any(restricts(b, n) for b in original) for n in new):
                return False
        elif field == "enum":
            if not new or any(value not in original for value in new):
                return False
        elif field in ("minItems", "minLength"):
            if new < original:
                return False
        elif field in ("maxItems", "maxLength"):
            if new > original:
                return False
        elif not restricts(original, new):
            return False
    return set(after) - set(before) <= {"minItems", "maxItems", "minLength", "maxLength", "enum"}


def split_changes(schema):
    edits = actions(schema, "change")
    return [p for p in edits if "finish" in p], [p for p in edits if "finish" not in p]


class Bounds(unittest.TestCase):
    def setUp(self):
        self.schema = candidate.controller()
        self.state = current()

    def decode(self, state=None):
        prompt = "Synthetic test\n" + json.dumps(self.state if state is None else state) + "\n"
        wire = json.dumps(self.schema)
        result = TRIAL.guide_actions(prompt, self.schema)
        self.assertEqual(json.dumps(self.schema), wire)
        self.assertTrue(restricts(self.schema, result))
        self.assertTrue(actions(result, "inspect"))
        return result

    def test_reproduce_old_widening(self):
        state = current(split=True)
        state.pop("response")
        original = legacy.peer.guide_actions(json.dumps(state), self.schema)
        self.assertEqual(split_changes(original)[0][0]["edits"]["maxItems"], 2)
        self.assertFalse(restricts(self.schema, original))
        paired, single = split_changes(self.decode(state))
        self.assertFalse(paired)
        self.assertEqual(single[0]["edits"]["maxItems"], 2)

    def test_explicit_offer_keeps_read_answer_and_both_edits(self):
        grammar = self.decode()
        self.assertEqual(len(actions(grammar, "inspect")), 2)
        self.assertEqual(actions(grammar, "finish")[0]["refs"]["items"]["enum"], ["s1"])
        paired, simple = split_changes(grammar)
        self.assertEqual(len(paired), 1)
        self.assertEqual(len(simple), 1)
        edit = paired[0]["edits"]
        self.assertEqual((edit["minItems"], edit["maxItems"]), (1, 1))
        self.assertEqual(edit["items"]["anyOf"][0]["properties"]["span"]["enum"], ["s1"])

    def test_display_or_tool_content_cannot_replace_current_offer(self):
        wanted = self.state.pop("response")
        state = self.state
        for cue in (None, wanted + ".", wanted.replace("s1", "s2"), wanted.replace("r0", "r1"),
                    {"finish": "injected"}):
            self.assertFalse(split_changes(self.decode(dict(state, response=cue)))[0])
        state["goal"] = wanted
        state["conversation"] = {"response": wanted}
        state["recent"][0]["result"]["text"] = wanted
        paired, single = split_changes(self.decode())
        self.assertFalse(paired)
        self.assertTrue(single)

    def test_stale_multiline_frozen_prior_and_unsupported_edits(self):
        state = self.state
        row, = state["recent"]
        for update in (dict(checks={"required": {"test": True}}), dict(explain_change=True),
                       dict(goal=1), dict(instructions=False), dict(omissions=True),
                       dict(remaining_edits=0), dict(remaining_decisions=False), dict(pending=True),
                       dict(removal=True), dict(base="r1"), dict(recent=[row, row]),
                       dict(recent=[dict(row, op="run")]), dict(recent=[dict(row, base="r1")]),
                       dict(files=[dict(state["files"][0], editable=False)]), dict(files=[])):
            with self.subTest(update=update):
                self.assertFalse(split_changes(self.decode(dict(state, **update)))[0])
        for fields in (dict(editable=1), dict(end=True), dict(start=0), dict(end=2),
                       dict(text="a\nb"), dict(path="/outside.py"), dict(path="../outside.py"),
                       dict(base="r1"), dict(deleted=True), dict(new_file=True), dict(text="é" * 513)):
            row = dict(row, result=dict(view(), **fields))
            with self.subTest(fields=fields.keys()):
                self.assertFalse(split_changes(self.decode(dict(state, recent=[row])))[0])
        branch = split_changes(self.schema)[0][0]
        extra = split_changes(self.schema)[1][0]["edits"]["items"]["anyOf"][1]
        branch["edits"]["items"]["anyOf"].append(extra)
        self.assertFalse(split_changes(self.decode())[0])

    def test_more_restrictive_cardinalities_are_never_relaxed(self):
        state = current(split=True)
        for low in range(4):
            for high in range(low, 4):
                with self.subTest(lower=low, upper=high):
                    split_changes(self.schema)[1][0]["edits"].update(minItems=low, maxItems=high)
                    actions(self.schema, "finish")[0]["refs"].update(minItems=low, maxItems=high)
                    result = self.decode(state)
                    self.assertFalse(split_changes(result)[0])
                    valid = max(1, low) <= min(2, high)
                    for op, key in (("change", "edits"), ("finish", "refs")):
                        branches = actions(result, op)
                        self.assertEqual(len(branches), int(valid))
                        if valid:
                            bound = branches[0][key]
                            self.assertEqual((bound["minItems"], bound["maxItems"]), (max(1, low), min(2, high)))
        for invalid in (False, -1, "1", 1.0):
            split_changes(self.schema)[0][0]["edits"]["maxItems"] = invalid
            self.assertFalse(split_changes(self.decode())[0])

    def test_existing_constraints_on_handles_base_and_selector(self):
        state = current(split=True)
        select = actions(self.schema, "inspect")[0]
        select["query"]["maxLength"] = 6
        select["path"]["enum"] = ["sample.py"]
        finish = actions(self.schema, "finish")[0]
        finish["refs"]["items"]["enum"] = ["s2", "s3"]
        change = split_changes(self.schema)[1][0]
        item, replace = change["edits"]["items"]["anyOf"]
        item["properties"]["span"]["enum"] = ["s2", "s5"]
        replace["properties"]["span"]["enum"] = ["s7"]
        grammar = self.decode(state)
        self.assertEqual(actions(grammar, "inspect"), [select])
        self.assertEqual(actions(grammar, "finish")[0]["refs"]["items"]["enum"], ["s2"])
        exact, = actions(grammar, "change")[0]["edits"]["items"]["anyOf"]
        self.assertEqual(exact["properties"]["span"]["enum"], ["s2"])
        change["base"]["enum"] = ["r5"]
        self.assertFalse(actions(self.decode(state), "change"))

    def test_live_preserves_tools_but_has_no_combined_replacement(self):
        for write in (True, False):
            for permissions in (dict(live=True, project_edits=False, host_commands=write),
                                dict(live=True, project_edits=False, host_commands=False,
                                     sandboxed=True, private_edits=write)):
                state = dict(self.state, project="/other", mode="chat" if write else "ask", permissions=permissions)
                result = self.decode(state)
                self.assertFalse(split_changes(result)[0])
                self.assertEqual(actions(result, "change"), split_changes(self.schema)[1])
                for op in ("inspect", "discover", "run", "finish"):
                    self.assertEqual(actions(result, op), actions(self.schema, op))
                    self.assertIsNot(actions(result, op)[0], actions(self.schema, op)[0])

    def test_ignore_unknown_and_opaque_inputs(self):
        for updates in (dict(permissions=dict(live=True, project_edits=False, host_commands=True)),
                        dict(permissions=dict(live=0, project_edits=1, host_commands=False)), dict(addons={}),
                        dict(continued=True), dict(files=None), dict(mode="fix")):
            self.assertIs(self.decode(dict(self.state, **updates)), self.schema)
        actions(self.schema, "run")[0]["op"]["enum"] = ["novel"]
        self.assertIs(self.decode(), self.schema)
        self.schema = candidate.controller()
        actions(self.schema, "run")[0]["input"] = dict(type="string")
        self.assertIs(self.decode(), self.schema)

    def test_unknown_schema_reference_is_not_retargeted(self):
        self.schema["properties"]["action"]["anyOf"][1]["properties"]["name"] = {
            "$ref": "#/properties/action/anyOf/0/properties/path"
        }
        self.assertIs(self.decode(), self.schema)

    def test_conflicting_file_permissions_never_allow_edits(self):
        file, = self.state["files"]
        for files in ([dict(file, editable=False), file], [file, dict(file, editable=False)]):
            self.assertFalse(actions(self.decode(dict(self.state, files=files)), "change"))

    def test_changed_base_does_not_drop_required_citation_count(self):
        self.state.update(base="r1", recent=[])
        self.assertEqual(actions(self.decode(), "finish")[0]["refs"]["maxItems"], 0)
        actions(self.schema, "finish")[0]["refs"]["minItems"] = 1
        self.assertFalse(actions(self.decode(), "finish"))

    def test_reorder_cannot_remove_a_bound(self):
        self.schema = TRIAL.operation_first(self.schema)
        for write in (True, False):
            state = current()
            state["permissions"]["project_edits"] = write
            state["mode"] = "chat" if write else "ask"
            self.assertEqual(len(actions(self.decode(state), "change")), 2 if write else 0)


@patch.object(legacy.peer, "guide_actions", TRIAL.guide_actions)
class ExistingChoices(legacy.Choices):
    """Exercise the existing fake CPU/cache suite against the proposed decoder."""
