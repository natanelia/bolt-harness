"""Check strict eligibility, denial paths and response binding on the public example."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fixture
import chat
import choice
import materialize
import peer


def public():
    request = json.loads((HERE/"example.json").read_bytes())
    request.update(model=choice.LOOKUP_MODEL, cache_scope="test")
    return request


def state(**changes):
    request = public()
    prefix, tail = request["prompt"][:-1].rsplit("\n", 1)
    current = json.loads(tail)
    current.update(changes)
    request["prompt"] = prefix + "\n" + json.dumps(current, separators=(",", ":")) + "\n"
    return request


def offer(r):
    return choice.choice_offer(peer, r, chat.permitted(peer, r))


class Contract(unittest.TestCase):
    def test_explicit_selection_and_only_public_labels(self):
        request = public()
        pinned = deepcopy(request)
        (projected, labels) = offer(request)
        self.assertEqual(labels, {"A": "17", "B": "Thursday", "C": "last weekday"})
        self.assertIn(fixture.BODY, projected["prompt"])
        self.assertIn(fixture.MESSAGE, projected["prompt"])
        self.assertNotIn("Sunday", projected["prompt"])
        self.assertEqual(projected["cache_scope"], request["cache_scope"])
        self.assertEqual(request, pinned)
        grammar = projected["response_schema"]["properties"]["action"]
        self.assertEqual(grammar["properties"]["pick"]["enum"], ["A", "B", "C", "X"])
        for data in ("Thursday", "options.py", "weekly"):
            self.assertNotIn(data, json.dumps(grammar))

    def test_identity_and_grammar_change(self):
        for mutation in [dict(model="0"*64), dict(max_tokens=17), dict(response_schema={"test": True})]:
            self.assertIsNone(offer(dict(public(), **mutation)))
        self.assertIsNone(offer(dict(public(), prompt="new\n" + public()["prompt"])))
        incoming = public()
        reduced = chat.permitted(peer, incoming)
        branches = reduced["response_schema"]["properties"]["action"]["anyOf"]
        finish, = [b for b in branches if b["properties"]["op"]["enum"] == ["finish"]]
        finish["properties"]["refs"]["items"]["enum"] = ["s2"]
        self.assertIsNone(choice.choice_offer(peer, incoming, reduced))
        self.assertIsNone(choice.choice_offer(peer, incoming, incoming))

    def test_extra_context_cannot_opt_in(self):
        for key, value in (("permissions", {}), ("addons", []), ("catalog", {}), ("goal", "options.py"),
                           ("mode", "chat"), ("base", "r1"), ("continued", True), ("omissions", 1),
                           ("remaining_edits", 0), ("remaining_decisions", 0), ("conversation", []),
                           ("checks", {"required": "custom"}), ("recent", []), ("files", []),
                           ("goal", "In @./options.py.bak answer"), ("goal", "@./options.py @./preview.py")):
            with self.subTest(field=key):
                self.assertIsNone(offer(state(**{key: value})))
        for key in ("host_commands", "project_edits", "live", "sandboxed"):
            rights = dict(live=False, project_edits=False, host_commands=False)
            rights[key] = True
            self.assertIsNone(offer(state(permissions=rights)))

    def test_partial_or_stale_view_falls_back(self):
        for key, value in (("base","r1"), ("span","s2"), ("more",True), ("text",fixture.BODY[:-1]),
                           ("editable",True), ("new_file",True), ("path","preview.py"),
                           ("start",True), ("start",2), ("end",1)):
            view = json.loads(public()["prompt"].splitlines()[-1])["recent"]
            view[0]["result"][key] = value
            self.assertIsNone(offer(state(recent=view)), key)

    def test_meter_and_checkpoint_forward_exactly_once(self):
        original = public()
        narrowed = chat.permitted(peer, original)
        for key, value in (("A","17"), ("B","Thursday"), ("X",choice.NO_VALUE)):
            called = []
            marker = object()

            def call(request, checkpoint):
                self.assertIs(checkpoint, marker)
                called.append(request)
                return dict(action={"pick": key}, input_tokens=170, output_tokens=4)

            reply = choice.select_answer(peer, call, original, narrowed, marker)
            self.assertEqual(len(called), 1)
            self.assertEqual(reply, dict(action=dict(op="finish", answer=value, refs=["s1"]),
                                         input_tokens=170, output_tokens=4))

    def test_unknown_selection_cannot_answer_or_execute(self):
        request = public()
        for bad in ({"pick": False}, {"pick": ["A"]}, {"pick": "Z"}, {"pick": "B", "op": "run"},
                    {"op": "change"}, {}):
            with self.assertRaises(ValueError):
                choice.select_answer(peer, lambda *_: dict(action=bad), request, chat.permitted(peer,request), None)

    def test_unavailable_conditions_use_original_flow_once(self):
        original = state(goal="Where is my file?")
        reduced = chat.permitted(peer, original)
        marker = object()
        reply = choice.select_answer(peer, lambda data,c: (data is reduced, c is marker),
                                     original, reduced, marker)
        self.assertEqual(reply, (True,True))

    def test_bounded_selection_is_deterministic(self):
        self.assertEqual(choice.values("# 21\nconst a=-3.5; b='Ⅳ'; let c=731;\nvar item2 = 731;"),
                         ["-3.5","Ⅳ","731"])
        for body in ("plain_identifier_3", "a"*513, "# 'irrelevant'\n", " ".join(map(str, range(21)))):
            with self.assertRaises(ValueError):
                choice.values(body)

    def test_patched_script_uses_existing_permission_boundary(self):
        content = materialize.create(materialize.load("chat.py"))
        self.assertIn(b"reduced = permitted(peer, request, guided)", content)
        self.assertIn(b"if guided:\n            return call(reduced, checkpoint)", content)
        self.assertEqual(content.count(b"def select_answer("), 1)


if __name__ == "__main__":
    unittest.main()
