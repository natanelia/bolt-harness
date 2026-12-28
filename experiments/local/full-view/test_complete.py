import argparse
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import test_local_chat as tests

BODY = 'export const sky = "bleu";\r\n'
P = "label.ts"


def view():
    first = dict(base="r0", editable=False, start=1, end=1, more=False, new_file=False,
                 path=P, span="s1", text=BODY)
    return dict(base="r0", continued=False, files=[dict(bytes=len(BODY.encode()), path=P, create=False,
                                                       editable=False)],
                mode="ask", omissions=0, remaining_edits=None, remaining_decisions=None,
                permissions=dict(live=False, project_edits=False, host_commands=False),
                goal="Where is the color defined?", recent=[dict(op="inspect", base="r0", result=first)],
                checks=dict(baseline=None, candidate=None, required=None))


class Options(unittest.TestCase):
    def project(self, state, guided=False):
        case = tests.DecoderPermissions()
        request = case.request(state, guided)
        original = deepcopy(request)
        result = app.permitted(case.peer, request, guided)
        self.assertEqual(request, original)
        self.assertEqual({**request, "response_schema": None}, {**result, "response_schema": None})
        return result

    def names(self, state, guided=False):
        return {op for op, name in tests.DecoderPermissions().operations(self.project(state, guided))}

    def test_both_decoders(self):
        for guided in (True, False):
            result = self.project(view(), guided)["response_schema"]["properties"]["action"]["anyOf"]
            branch, = result
            props = branch["properties"]
            self.assertEqual(props["op"]["enum"], ["finish"])
            self.assertEqual(props["refs"]["items"]["enum"], ["s1"])
            self.assertEqual(props["refs"]["minItems"], 1)
            self.assertNotIn("bleu", json.dumps(branch))
            self.assertNotIn(P, json.dumps(branch))
            self.assertNotIn("color", json.dumps(branch))

    def test_full_coverage_not_presence(self):
        both = view()
        both["files"].append(dict(both["files"][0], path="alt.js"))
        self.assertIn("inspect", self.names(both))
        both["recent"] *= 2
        self.assertIn("inspect", self.names(both))
        both["recent"][1] = dict(both["recent"][0], result=dict(both["recent"][0]["result"],
                                                               path="alt.js", span="s2"))
        self.assertEqual(self.names(both), {"finish"})
        both["files"].append(dict(both["files"][0], path="alt.js"))
        self.assertIn("inspect", self.names(both))

    def test_byte_and_line_guards(self):
        state = view()
        text = "é = 4\n"
        state["recent"][0]["result"]["text"] = text
        state["files"][0]["bytes"] = len(text)
        self.assertIn("inspect", self.names(state))
        state["files"][0]["bytes"] = len(text.encode())
        self.assertEqual(self.names(state), {"finish"})
        for change in (dict(start=2), dict(more=True), dict(end=0), dict(span="sX"), dict(base="r1"),
                       dict(editable=True), dict(new_file=True), dict(text="short"), dict(more=0),
                       dict(more=False, extra=1)):
            altered = deepcopy(state)
            altered["recent"][0]["result"].update(change)
            self.assertIn("inspect", self.names(altered))

    def test_partial_observations_never_widen_the_decoder(self):
        for result in ({"results": []}, None, {"ranges": [{"span": "s1"}]}, {"path": "x.ts"},
                       {"path": P, "citation": {"span": "s1", "path": P}}):
            state = view()
            state["recent"][0]["result"] = result
            for guided in (False, True):
                with self.subTest(data=result, guided=guided):
                    expected = tests.app.permitted(tests.DecoderPermissions.peer,
                                                   tests.DecoderPermissions().request(state, guided), guided)
                    current = self.project(state, guided)
                    self.assertEqual(current, expected)
                    self.assertTrue(self.names(state, guided) <= {"finish", "inspect", "discover"})

    def test_incomplete_or_other_scope(self):
        for change in (dict(omissions=1), dict(omissions=False), dict(continued=True), dict(base="r1"),
                       dict(checks={}), dict(recent=[]), dict(extra=1), dict(files=[]),
                       dict(permissions=dict(sandboxed=True, live=True, private_edits=False,
                                             project_edits=False, host_commands=False))):
            self.assertNotEqual(self.names(dict(view(), **change)), {"finish"})

    def test_budget(self):
        state = view()
        for n in (8192, 8193):
            state["files"][0]["bytes"] = n
            state["recent"][0]["result"]["text"] = "a" * n
            self.assertEqual(self.names(state) == {"finish"}, n == 8192)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("install", type=Path)
    opts = parser.parse_args()
    spec = importlib.util.spec_from_file_location("complete", opts.install / "integrations/local/chat.py")
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    tests.DecoderPermissions.setUpClass()
    unittest.main(argv=[sys.argv[0]])
