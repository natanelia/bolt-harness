"""Decoder choices, capability narrowing and prefix retention with a fake CPU backend."""
from contextlib import redirect_stderr
import io
import json
import os
from pathlib import Path
import secrets
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_peer_prefix import fake_cpu, load_backend, peer


def schema():
    def choice(op, **fields):
        props = dict(fields, op={"type": "string", "enum": [op]})
        return {"type": "object", "required": list(props), "additionalProperties": False, "properties": props}

    text, number = {"type": "string"}, {"type": "integer"}
    edit = {"type": "object", "properties": {"old": text, "span": text, "new": text}}
    actions = [
        choice("inspect", end=number, path=text, query=text, start=number),
        choice("inspect", ranges={}), choice("inspect", handle=text),
        choice("inspect", path_contains=text, offset=number),
        choice("discover", name=text),
        choice("finish", answer=text, refs={"type": "array", "items": text}),
        choice("change", base=text, edits={"type": "array", "items": {"anyOf": [edit]}}),
        choice("run", name={"type": "string", "enum": ["host"]}, cwd=text, argv={}),
        choice("run", name={"type": "string", "enum": ["required"]}),
    ]
    return {"properties": {"action": {"anyOf": actions}}}


def context(write=False, **kwargs):
    state = dict(base="r0", mode="chat" if write else "ask", checks={"required": None},
                 permissions=dict(live=False, host_commands=False, project_edits=write),
                 files=[dict(path="ship.py", editable=write)], recent=[], continued=False)
    return "Keep the project intact.\n" + json.dumps({**state, **kwargs}) + "\n"


def view(num=1, *, editable=True, base="r0"):
    return dict(path="ship.py", base=base, span=f"s{num}", editable=editable, text="fee = 123")


def record(**result):
    return [dict(op="inspect", base="r0", result=result)]


def shapes(grammar, name):
    return [item["properties"] for item in grammar["properties"]["action"]["anyOf"]
            if item["properties"]["op"]["enum"] == [name]]


class Choices(unittest.TestCase):
    def setUp(self):
        self.original = schema()
        self.wire = json.dumps(self.original)

    def choices(self, *args, **kwargs):
        result = peer.guide_actions(context(*args, **kwargs), self.original)
        self.assertEqual(json.dumps(self.original), self.wire)
        return result

    def test_only_current_evidence_can_cite_or_edit(self):
        for write in (True, False):
            initial = self.choices(write)
            query, read = shapes(initial, "inspect")
            self.assertEqual(query["path"]["enum"], [""])
            self.assertEqual(query["query"]["minLength"], 1)
            self.assertEqual(query["start"]["enum"], [0])
            self.assertEqual(query["end"]["enum"], [0])
            self.assertEqual(read["path"]["minLength"], 1)
            self.assertEqual(list(query)[:2], ["op", "path"])
            for op in ("run", "change", "finish"):
                self.assertFalse(shapes(initial, op))
            for result in (dict(citation=view()), view(), dict(ranges=[view()]),
                           dict(results=[dict(citation=view())])):
                current = self.choices(write, recent=record(**result))
                finish, = shapes(current, "finish")
                self.assertEqual(finish["refs"]["items"]["enum"], ["s1"])
                self.assertEqual(finish["refs"]["minItems"], 1)
                self.assertEqual(bool(shapes(current, "change")), write)
                self.assertFalse(shapes(current, "run"))

    def test_ignore_stale_unknown_and_noneditable_evidence(self):
        for wrong in [view(base="r1"), view("user text"), view(0), dict(note=view()),
                      dict(text=json.dumps(view())), {**view(), "text": 1}]:
            item = self.choices(True, recent=record(**wrong))
            self.assertFalse(shapes(item, "change") or shapes(item, "finish"))
        for recent in ([dict(op="run", base="r0", result=view())],
                       [dict(op="inspect", base="r1", result=view())]):
            self.assertFalse(shapes(self.choices(True, recent=recent), "change"))
        group = record(ranges=[view(1, editable=False), view(2), view(3, editable=False)])
        current = self.choices(True, recent=group)
        edit, = shapes(current, "change")
        self.assertEqual(edit["base"]["enum"], ["r0"])
        self.assertEqual(edit["edits"]["items"]["anyOf"][0]["properties"]["span"]["enum"], ["s2"])
        finish, = shapes(current, "finish")
        self.assertEqual(finish["refs"]["items"]["enum"], ["s1", "s2", "s3"])
        self.assertFalse(shapes(self.choices(True, recent=group, remaining_edits=0), "change"))
        self.assertFalse(shapes(self.choices(True, recent=record(**view(editable=False))), "change"))

    def test_partial_catalog_checks_and_changed_base(self):
        for w in (True, False):
            grammar = self.choices(w, checks={"required": {"name": "frozen"}}, catalog={"partial": True})
            self.assertEqual([p["name"]["enum"] for p in shapes(grammar, "run")],
                             [["required"]] if w else [])
            self.assertTrue(any("path_contains" in p for p in shapes(grammar, "inspect")))
        current = self.choices(True, base="r1",
                               recent=[dict(op="change", base="r1", result=dict(fresh=[view(4, base="r1")]))])
        edit, = shapes(current, "change")
        self.assertEqual(edit["base"]["enum"], ["r1"])
        finish, = shapes(current, "finish")
        self.assertEqual(finish["refs"]["minItems"], 0)

    def test_unrelated_grammars_and_permissions_remain_unchanged(self):
        for item in [dict(permissions=None), dict(continued=True), dict(mode="fix"),
                     dict(permissions=dict(live=True, host_commands=True, project_edits=False)),
                     dict(base="r-1"), dict(addons={}), dict(recent="bad")]:
            self.assertIs(self.choices(**item), self.original)
        for text in ("", "prefix", '{"base":"r0","base":"r0"}'):
            self.assertIs(peer.guide_actions(text, self.original), self.original)
        self.original["properties"]["action"]["anyOf"][-1]["properties"]["input"] = {}
        self.assertIs(peer.guide_actions(context(), self.original), self.original)

    def test_native_options(self):
        with patch.object(sys, "argv", ["peer.py", "unused", "--memory-mib", "128",
                                        "--fixture", "--guide-actions"]), redirect_stderr(io.StringIO()) as err:
            with self.assertRaises(SystemExit):
                peer.main()
        self.assertIn("--guide-actions requires --gguf", err.getvalue())
        with self.assertRaisesRegex(SystemExit, "Select one"):
            load_backend(fake_cpu(), action_layout=True, guide=True)
        binding = fake_cpu()
        binding.__version__ = "0.3.20"
        with self.assertRaisesRegex(SystemExit, "CPU"):
            load_backend(binding, guide=True)

    @unittest.skipUnless(sys.platform.startswith("linux"), "requires Linux peer identity")
    def test_switching_permissions_changes_choices_without_resetting_prompt_slots(self):
        identity, cache = load_backend(fake_cpu(), guide=True)
        key = secrets.token_bytes(32)
        scope = secrets.token_hex(16)
        counts = []
        for write in (False, True, False):
            prompt = context(write, recent=record(citation=view()))
            request = dict(model=identity, prompt=prompt, response_schema=self.original,
                           cache_scope=scope, max_tokens=128)
            profile = dict(socket="/synthetic/profile", memory_mib=1024)
            result = cache.infer(request, lambda: None, os.getpid(), profile, key)
            counts.append(result["cached_input_tokens"])
            call = cache.model.calls[-1]
            self.assertEqual(call["messages"], [dict(role="user", content=prompt)])
            self.assertEqual(bool(shapes(call["response_format"]["schema"], "change")), write)
        self.assertEqual(counts, [0, 4, 4])
        self.assertEqual(json.dumps(self.original), self.wire)


if __name__ == "__main__":
    unittest.main()
