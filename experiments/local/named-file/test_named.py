"""The experimental decoder may only narrow known forms. No controller, credentials or model needed."""
from copy import deepcopy
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import unittest
from unittest.mock import Mock


HERE = Path(__file__).resolve().parent


def module(name, path):
    spec = spec_from_file_location(name, path)
    obj = module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


peer = module("reference_peer", HERE.parents[2] / "integrations/local/peer.py")
decoder = module("named_tools", HERE / "adapter.py")
frames = json.loads((HERE.parent / "sandbox-actions/frames.json").read_bytes())
schema = peer.operation_first(frames["schema"])
views = frames["states"]
for states in views.values():
    for later in states[1:]:
        later["recent"][0]["result"].update(end=2, more=False, text="RATE = 40\nFLOOR = 40\n")


def prompt(state):
    return frames["prefix"] + "\n" + json.dumps(state, separators=(",", ":")) + "\n"


def offered(state):
    result = decoder.narrow(peer, prompt(state), schema)
    if result is schema:
        raise AssertionError("Expected a focused decision")
    choices = result["properties"]["action"]["anyOf"]
    return {branch["properties"]["op"]["enum"][0]: branch["properties"] for branch in choices}


class NamedPath(unittest.TestCase):
    def test_explicit_name(self):
        for name in ("../some-dir/order.ts", "../../a/b.cjs", "/Users/A/feature_12.py", "./lib/foo.jsx"):
            for left, right in (("", "."), ("(", ")."), ("'", "'"), ("`", "`")):
                phrase = "Please check " + left + name + right
                self.assertEqual(decoder.target(phrase), name)
        for phrase in ("a.py", "../.env", "a/../b.py", "../a.py:2", "../a.py~", "../a.py/path",
                       "../a.py and ../other.txt", "../a.py and ../b.py", "a../b.py", "http://host/a.py",
                       "请查../test.ts", "Ask ../a.ts or '/a.ts'", "/tmp/.cache/a.py"):
            with self.subTest(phrase=phrase), self.assertRaises(ValueError):
                decoder.target(phrase)

    def test_initial_offer_preserves_the_decision(self):
        for states in views.values():
            choices = offered(states[0])
            self.assertEqual(set(choices), {"inspect", "discover", "finish"})
            for field, val in dict(start=1, end=0, query="", path="../other/rate.py").items():
                self.assertEqual(choices["inspect"][field]["enum"], [val])
            self.assertEqual(choices["finish"]["refs"]["maxItems"], 0)

    def test_citations(self):
        choices = offered(views["ask"][1])
        self.assertEqual(set(choices), {"discover", "finish"})
        refs = choices["finish"]["refs"]
        self.assertEqual((refs["minItems"], refs["maxItems"], refs["items"]["enum"]), (1, 1, ["s1"]))

    def test_current_lines_not_new_text(self):
        choices = offered(views["edit"][1])
        self.assertEqual(set(choices), {"discover", "finish", "change"})
        edit = choices["change"]
        self.assertEqual(edit["base"]["enum"], ["r0"])
        item = edit["edits"]
        self.assertEqual((item["minItems"], item["maxItems"]), (1, 1))
        props = item["items"]["properties"]
        self.assertEqual(list(props), ["span", "old", "new"])
        self.assertEqual(props["old"]["enum"], ["RATE = 40", "FLOOR = 40"])
        self.assertEqual(props["span"]["enum"], ["s1"])
        self.assertEqual(props["new"], {"type": "string"})

    def test_only_unique_complete_lines(self):
        self.assertEqual(decoder.changes("repeat\r\n  choose this\r\nrepeat\r\n"), ["  choose this"])
        self.assertEqual(decoder.changes("a\nab"), ["ab"])
        for text in ("", " ", "a\na", "a\x00", "<|data", "x"*300, "y\n"*36):
            with self.subTest(text=text), self.assertRaises(ValueError):
                decoder.changes(text)

    def test_after_edit_and_zero_budget(self):
        actions = offered(views["edit"][2])
        self.assertEqual(set(actions), {"discover", "finish"})
        self.assertEqual(actions["finish"]["refs"]["maxItems"], 0)
        self.assertNotIn("change", offered(dict(views["edit"][1], remaining_edits=0)))

    def test_incomplete_or_changed_observations_keep_the_original_grammar(self):
        for path, replacement in (
            (["recent", 0, "base"], "r2"),
            (["recent", 0, "result", "more"], True),
            (["recent", 0, "result", "copy"], "folder2/rate.py"),
            (["recent", 0, "result", "editable"], False),
            (["recent", 0, "result", "path"], "/different/rate.py"),
            (["recent", 0, "result", "span"], "s0"),
            (["files", 0, "opened"], False),
            (["files", 0, "private"], True),
            (["files", 0, "editable"], False),
            (["permissions", "host_commands"], True),
            (["permissions", "private_edits"], False),
            (["instructions"], "changed"),
            (["mode"], "ask"),
            (["omissions"], 1),
            (["continued"], True),
            (["remaining_decisions"], 0),
            (["goal"], "Don't use ../other/rate.py or ../other/total.py"),
            (["checks", "required"], "x"),
        ):
            case = deepcopy(views["edit"][1])
            field = case
            for component in path[:-1]:
                field = field[component]
            field[path[-1]] = replacement
            with self.subTest(path=path):
                self.assertIs(decoder.narrow(peer, prompt(case), schema), schema)

    def test_cache_input_and_usage_are_untouched(self):
        source = deepcopy(schema)
        sample = Mock(return_value={"usage": {"prompt_tokens": 7}})
        current = module("original_binding", HERE.parents[2] / "integrations/local/peer.py")
        decoder.install(current)

        class Base:
            def create_chat_completion(self, **kwargs):
                return sample(**kwargs)

        engine = current.checked_runtime(Base)()
        state = views["ask"][0]
        messages = [dict(role="user", content=prompt(state))]
        args = dict(messages=messages, response_format=dict(type="json_object", schema=schema))
        self.assertIs(engine.create_chat_completion(**args), sample.return_value)
        sent = sample.call_args.kwargs
        self.assertIs(sent["messages"], messages)
        self.assertIsNot(sent["response_format"]["schema"], schema)
        self.assertEqual(source, schema)
        self.assertEqual(messages[0]["content"], prompt(state))

    def test_malformed_or_future_input(self):
        for value in ("", "<code>", "new\n" + prompt(views["ask"][0]), "bad\n{}\n", 12, None):
            self.assertIs(decoder.narrow(peer, value, schema), schema)
        other = dict(schema, new_schema=True)
        self.assertIs(decoder.narrow(peer, prompt(views["ask"][0]), other), other)


if __name__ == "__main__":
    unittest.main()
