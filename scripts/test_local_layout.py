"""Experimental local rendering only. The model still chooses the complete action."""
import json
from pathlib import Path
import re
import sys
import unittest

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1]/"integrations/local"))
import peer


def ordered(value):
    """Retain every branch, field and constraint. Only property emission order changes."""
    if isinstance(value, list):
        return [ordered(item) for item in value]
    if not isinstance(value, dict):
        return value
    out = {k: ordered(v) for k, v in value.items()}
    props = out.get("properties")
    if isinstance(props, dict):
        first = ("op", "base", "path", "start", "end", "query", "span", "old", "new", "replace", "answer", "refs")
        out["properties"] = {**{k: props[k] for k in first if k in props}, **props}
    return out


def layout(prompt, schema):
    def example(**action):
        variants = schema["properties"]["action"]["anyOf"]
        if not any(set(branch["required"]) == set(action) and
                   branch["properties"]["op"]["enum"] == [action["op"]] for branch in variants):
            raise ValueError("No matching operation")
        return json.dumps(dict(action=action), separators=(",", ":"))

    # Never invent a file, select a winner among several handles, override
    # the controller's guidance or suggest edits during recovery.
    try:
        state = peer.strict_object(prompt.removesuffix("\n").rsplit("\n", 1)[-1])
        if (not isinstance(state.get("recent"), list) or not isinstance(state.get("files"), list)
                or not isinstance(state.get("goal"), str)
                or set(state) != {"base", "checks", "continued", "files", "goal", "mode", "omissions",
                           "recent", "remaining_decisions", "remaining_edits"}
                or state["mode"] not in ("ask", "fix") or state["continued"] is not False
                or state["omissions"] != 0 or not re.fullmatch("r[0-9]+", state["base"])):
            return prompt, schema
        file, = state["files"]
        path = file["path"]
        if file["create"] is not False or not isinstance(path, str) or not path:
            return prompt, schema
        if not state["recent"]:
            form = example(op="inspect", path=path, start=1, end=0, query="")
            tail = "\nTo read file contents leave query empty, like this: " + form
        else:
            observation, = state["recent"]
            view = observation["result"]
            span = view["span"]
            if (observation["op"] != "inspect" or view["path"] != path or view["more"] is not False
                    or observation["base"] != state["base"] or view["base"] != state["base"]
                    or not re.fullmatch("s[1-9][0-9]*", span)):
                return prompt, schema
            if state["mode"] == "ask":
                form = example(op="finish", answer="<answer>", refs=[span])
                tail = "\nUse "+form+" if sufficient. No extra quote characters around a value.\n"+state["goal"]
            elif (file["editable"] is True and view["editable"] is True and state["remaining_edits"] != 0):
                form = example(op="change", base=state["base"],
                               edits=[dict(span=span, old="<exact text>", new="<replacement>")])
                tail = "\nTask: "+state["goal"]+"\nIf ready, edit the inspected source using "+form
            else:
                return prompt, schema
        size = len(tail.encode())
        if size <= 1024 and len(prompt.encode()) + size <= 65536:
            return prompt + tail, ordered(schema)
    except (KeyError, TypeError, ValueError, RecursionError, AttributeError):
        pass
    return prompt, schema


class PresentationTests(unittest.TestCase):
    def setUp(self):
        def branch(op, *args):
            props = {name: {} for name in args}
            props["op"] = {"enum": [op]}
            return dict(properties=props, required=list(props))
        actions = [branch("inspect", "end", "path", "query", "start"),
                   branch("finish", "answer", "refs"), branch("change", "base", "edits")]
        self.schema = dict(properties=dict(action=dict(anyOf=actions)))
        self.file = dict(path="src/animal.ts", editable=True, create=False)
        self.state = dict(base="r2", checks={}, continued=False, files=[self.file], mode="ask",
                          goal="Which animal?\nCite the source.", omissions=0, remaining_decisions=3,
                          remaining_edits=2, recent=[])
        self.seen = dict(op="inspect", base="r2", result=dict(path=self.file["path"], base="r2",
                         editable=True, more=False, span="s9", text="const animal = 'cat';\n"))

    def check(self, changed, **kw):
        prompt = "instructions\n"+json.dumps(dict(self.state, **kw))+"\n"
        previous = json.dumps(self.schema)
        text, schema = layout(prompt, self.schema)
        self.assertTrue(text.startswith(prompt))
        self.assertEqual(schema, self.schema)
        self.assertEqual(previous, json.dumps(self.schema))
        self.assertEqual(changed, text != prompt)
        if not changed:
            self.assertEqual(previous, json.dumps(schema))
        return text[len(prompt):]

    def test_exact_forms_leave_request_and_schema_intact(self):
        self.assertIn('{"op":"inspect","path":"src/animal.ts","start":1,"end":0,"query":""}', self.check(True))
        cite = self.check(True, recent=[self.seen])
        self.assertIn('"refs":["s9"]', cite)
        self.assertNotIn("cat", cite)
        self.assertIn(self.state["goal"], cite)
        edit = self.check(True, recent=[self.seen], mode="fix")
        self.assertIn('"base":"r2"', edit)
        self.assertIn('"span":"s9"', edit)

    def test_ineligible_states_get_no_hint(self):
        for extra in (dict(recent=[self.seen]*2), dict(recent=[self.seen], base="r3"), dict(response="advice"),
                      dict(files=[self.file]*2), dict(omissions=1), dict(continued=True), dict(mode="chat"),
                      dict(permissions={"live": True}), dict(recent=[self.seen], mode="fix", remaining_edits=0),
                      dict(recent=[self.seen], goal="x"*1025), dict(files=[dict(self.file, create=True)])):
            with self.subTest(extra=extra):
                self.check(False, **extra)

    def test_malformed_and_unsupported(self):
        for raw in ("", '{"mode":"ask","mode":"fix"}', '["not a request"]', 'text with no footer'):
            self.assertEqual(layout(raw, self.schema), (raw, self.schema))
        self.schema["properties"]["action"]["anyOf"].pop(0)
        self.check(False)


if __name__ == "__main__":
    unittest.main()
