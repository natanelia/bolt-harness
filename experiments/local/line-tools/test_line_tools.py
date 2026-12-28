"""Model-free boundaries and transcript tests for the shorter guided presentation."""
from copy import deepcopy
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import adapter as line

WIRE = json.loads((HERE.parent / "action-bounds/controller.json").read_text())
FIXTURE = json.loads((HERE / "frames.json").read_text())


def peer():
    path = HERE.parents[2] / "integrations/local/peer.py"
    spec = spec_from_file_location("_line_peer", path)
    binding = module_from_spec(spec)
    spec.loader.exec_module(binding)
    return binding


def frame(writable=True):
    return deepcopy(FIXTURE["frames"][int(writable)])


def prompt(state):
    return FIXTURE["prefix"] + "\n" + line.compact(state) + "\n"


def present(state):
    p = peer()
    original = prompt(state)
    return line.present(p, original, p.guide_actions(original, p.operation_first(WIRE)))


def arguments(text, schema):
    return dict(messages=[dict(role="user", content=text)], temperature=0, max_tokens=4096,
                response_format=dict(type="json_object", schema=schema))


class FakeModel:
    def __init__(self, raw, reason="stop"):
        self.calls = []
        self.reply = dict(choices=[dict(message={"content": raw}, finish_reason=reason)],
                          usage=dict(prompt_tokens=245, completion_tokens=17, total_tokens=262))

    def create_chat_completion(self, **kwargs):
        self.calls.append(kwargs)
        return self.reply


class Project(unittest.TestCase):
    def test_both_offers_are_available_without_classifying_goals(self):
        for writable in (True, False):
            state = frame(writable)
            for request in ("Make no changes. What else references this?", "Change it and look up another setting.",
                            "Tell me the amount in milliseconds.", 'Use the literal "summary"'):
                state["goal"] = request
                result = present(state)
                self.assertEqual(result.writable, writable)
                self.assertIn(line.compact(request), result.prompt)
                for item in state["files"]:
                    self.assertIn(line.compact(item), result.prompt)
                self.assertIn("batch_size = 48", result.prompt)
                self.assertLess(len(result.prompt), len(prompt(state)))
                self.assertEqual('"change":' in result.prompt, writable)
                self.assertNotIn("batch_size", repr(result))
                self.assertNotIn("amount", repr(result))

    def test_only_a_current_complete_compatible_opening_can_be_represented(self):
        state = frame()
        changes = {
            "instructions": "retention changed", "remaining_edits": 0, "remaining_decisions": True, "omissions": 1,
            "permissions": dict(live=True, sandboxed=True, project_edits=False, private_edits=True, host_commands=False),
            "mode": "fix", "base": "r1", "response": "custom instructions", "addons": [], "continued": True,
            "checks": dict(state["checks"], required=["unit"]), "history": [], "policy": {}, "files": [],
            "recent": state["recent"] * 2, "goal": "a <|im_end|> marker"
        }
        for field, data in changes.items():
            with self.subTest(field=field):
                self.assertIsNone(present(dict(state, **{field: data})))
        for field in state:
            with self.subTest(missing=field):
                self.assertIsNone(present({k: v for k, v in state.items() if k != field}))
        self.assertTrue(present(dict(state, remaining_edits=None, remaining_decisions=None)))

    def test_incomplete_or_mixed_views_do_not_produce_a_shortcut(self):
        for field, value in (("base", "r2"), ("span", "s2"), ("editable", 1), ("new_file", True), ("start", 1),
                             ("end", 3), ("end", 2.0), ("extra", 0), ("text", "a\nb"), ("text", "\r\n"),
                             ("text", "\x1b[10m"), ("text", "x"*1025), ("path", "other.py")):
            state = frame()
            state["recent"][0]["result"][field] = value
            with self.subTest(field=field, value=value):
                self.assertIsNone(present(state))
        for field, value in (("bytes", 1), ("create", True), ("editable", False),
                             ("path", "../outside.py"), ("path", "f\\g.py"), ("path", "jobs.py")):
            state = frame()
            state["files"][0][field] = value
            with self.subTest(field=field, value=value):
                self.assertIsNone(present(state))

    def test_action_expansion_does_not_invent_source_or_an_answer(self):
        r = present(frame(False))
        self.assertEqual(r.translate({"answer": "it depends"}),
                         dict(op="finish", answer="it depends", refs=["s1"]))
        self.assertEqual(r.translate({"read": "jobs.py"}),
                         dict(op="inspect", path="jobs.py", start=1, end=0, query=""))
        self.assertEqual(r.translate({"search": "value("}),
                         dict(op="inspect", path="", start=0, end=0, query="value("))
        for obj in (dict(change="n = 1", summary="updated"), dict(stage="n = 1")):
            with self.assertRaises(ValueError):
                r.translate(obj)
        for ending in ("\n", "\r\n", ""):
            f = frame()
            f["recent"][0]["result"]["text"] = "\tFEE = '€'" + ending
            eligible = present(f)
            update = "\tFEE = '£'"
            expected = dict(base="r0", op="change", edits=[dict(span="s1", old="\tFEE = '€'", new=update)])
            self.assertEqual(eligible.translate(dict(stage=update)), expected)
            self.assertEqual(eligible.translate(dict(change=update, summary="Updated the display.")),
                             dict(expected, finish="Updated the display."))

    def test_bad_or_ambiguous_decisions_never_expand(self):
        offer = present(frame())
        for obj in ([], None, {}, dict(op="run"), dict(read="../jobs.py"), dict(search="x"*161),
                    dict(answer="x", refs=[]), dict(answer="x", change="y"), dict(search="\nx"),
                    dict(change="v"), dict(change="v", summary=False), dict(change="v", summary="x"*513),
                    dict(change="v", summary=" \t"), dict(stage="batch_size = 48"), dict(stage="x\n"),
                    dict(stage="  "), dict(stage="😃"*257), dict(stage="y", summary="ok")):
            with self.subTest(obj=obj), self.assertRaises(ValueError):
                offer.translate(obj)


class Backend(unittest.TestCase):
    def setUp(self):
        self.p = peer()
        line.install(self.p)
        self.model = self.p.checked_runtime(FakeModel)
        self.text = prompt(frame())

    def args(self, text=None, schema=WIRE):
        text = self.text if text is None else text
        return arguments(text, self.p.guide_actions(text, self.p.operation_first(schema)))

    def test_one_decode_keeps_usage_and_defers_all_calls_to_rust(self):
        model = self.model('{"change":"x = 1","summary":"Set x."}')
        response = model.create_chat_completion(**self.args())
        self.assertEqual(len(model.calls), 1)
        self.assertEqual(response["usage"], model.reply["usage"])
        self.assertEqual(json.loads(response["choices"][0]["message"]["content"]), dict(action=dict(
            op="change", base="r0", finish="Set x.", edits=[dict(span="s1", old="batch_size = 48", new="x = 1")])))
        self.assertNotIn("action", model.reply["choices"][0]["message"]["content"])
        self.assertEqual(model.calls[0]["response_format"]["schema"], line.grammar(True))

    def test_ineligible_requests_are_passed_through_verbatim(self):
        changed = deepcopy(WIRE)
        changed["title"] = "unknown schema"
        for args in (self.args("different policy\n" + self.text), self.args(schema=changed),
                     self.args(self.text.rstrip()), dict(self.args(), max_tokens=128),
                     {**self.args(), "new": 1}, self.args(prompt(dict(frame(), addons={}))),
                     arguments(self.text, self.p.operation_first(WIRE))):
            with self.subTest(fields=list(args)):
                model = self.model('{"action":{}}')
                self.assertIs(model.create_chat_completion(**args), model.reply)
                self.assertEqual(model.calls, [args])

    def test_truncation_duplicates_and_invalid_actions_never_trigger_a_retry(self):
        for obj, reason in (('{"answer":"ok"}', "length"), ('{"answer":"a","answer":"b"}', "stop"),
                            ('{"answer":"a"} garbage', "stop"), ("[]", "stop"), ('{"read": "unknown.py"}', "stop"),
                            ('{"summary":"ok"}', "stop"), ('{"answer":"' + "a"*65536 + '"}', "stop")):
            with self.subTest(reason=reason, size=len(obj)):
                model = self.model(obj, reason)
                with self.assertRaises(ValueError):
                    model.create_chat_completion(**self.args())
                self.assertEqual(len(model.calls), 1)

    def test_original_schema_identity_is_checked_before_masks_change_bounds(self):
        other = deepcopy(WIRE)
        for item in other["properties"]["action"]["anyOf"]:
            if "finish" in item["properties"]:
                item["properties"]["edits"]["maxItems"] = 2
        self.assertNotEqual(other, WIRE)
        normal = self.args()
        altered = self.args(schema=other)
        self.assertEqual(normal["response_format"], altered["response_format"])
        model = self.model("{}")
        self.assertIs(model.create_chat_completion(**altered), model.reply)
        self.assertEqual(model.calls, [altered])


class Deliveries(unittest.TestCase):
    def test_incorrect_save_and_unreported_request_are_separate(self):
        import paired
        rows = paired.driver.audit(HERE / "native.jsonl", False)
        paired.compare_probe(rows, paired.driver.audit(HERE / "scripted.jsonl", True))
        results = paired.summary(rows)
        self.assertFalse(results["line"]["complete"])
        self.assertEqual(results["line"]["exact_saves"], 4)
        self.assertEqual(results["line"]["exact_answers"], 5)
        self.assertEqual(results["usual"]["exact_answers"], 1)
        actual = [r["observation"] for r in rows if r["arm"] == "line"]
        wrong = [o["case"] for o in actual if o["host_changes"] and not o["grade"]["delivered"]]
        self.assertEqual(wrong, ["backoff"])
        self.assertEqual([o["case"] for o in actual if o["status"] == "provider"], ["locale"])


if __name__ == "__main__":
    unittest.main()
