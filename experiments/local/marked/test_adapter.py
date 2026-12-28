"""Only invented, public dummy cases. No inference or model library."""
from copy import deepcopy
from types import SimpleNamespace
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import adapter as a


def context(tag="@../peer/a.py:3-4", *, write=True, start=3, lines="VALUE = 8\nNAME = 'hi'\n"):
    path = "/work/peer/a.py"
    report = dict(base="r0", path=path, copy="folder1/a.py", editable=write,
                  span="s1", start=start, end=start+len(lines.splitlines())-1, text=lines, more=True, new_file=False)
    return dict(continued=False, base="r0", project="/work/project", goal="Please read " + tag,
                mode="chat" if write else "ask", instructions=f"Fixture {write}",
                recent=[dict(base="r0", op="inspect", result=report)],
                files=[dict(path=path, copy="folder1/a.py", private=False, opened=True, editable=write)],
                permissions=dict(live=True, sandboxed=True, private_edits=write,
                                 host_commands=False, project_edits=False),
                checks=dict(required=None, baseline=None, candidate=None),
                remaining_decisions=3, remaining_edits=1, omissions=0)


def ask(state, *, schema=None, prefix="Rules", **extra):
    return dict(prompt=prefix+"\n"+a.compact(state)+"\n", response_schema=schema or {},
                model=a.MODEL, max_tokens=4096, **extra)


def offer(state, **kw):
    peer = SimpleNamespace(strict_object=json.loads)
    with patch.multiple(a, PREFIX=a.fingerprint("Rules"), SCHEMA=a.fingerprint("{}"),
                        INSTRUCTION=[a.fingerprint(f"Fixture {k}") for k in [False, True]]):
        return a.present(peer, ask(state, **kw))


class TestEvidence(unittest.TestCase):
    def test_explicit_line_has_no_index_to_regenerate(self):
        x = offer(context("@../peer/a.py:3", write=False, lines="VALUE = 8\n"))
        self.assertFalse(x.writable or x.numbered)
        self.assertEqual(x.translate({"op":"answer", "text":"8"}),
                         dict(op="finish", answer="8 ../peer/a.py:3", refs=["s1"]))
        with self.assertRaises(ValueError):
            x.translate(dict(op="answer", text="8", line=3))

    def test_annotate_exact_answer_without_fixing_a_wrong_value(self):
        x = offer(context())
        self.assertEqual(x.translate(dict(op="answer", text="wrong", line=4))["answer"], "wrong ../peer/a.py:4")
        self.assertEqual(x.translate(dict(op="answer", text="8 ../peer/a.py:3", line=3))["answer"], "8 ../peer/a.py:3")
        for number in [2, 5, 0, True, "3", 3.0]:
            with self.assertRaises(ValueError):
                x.translate(dict(op="answer", text="8", line=number))

    def test_expansion_uses_only_a_current_exact_line(self):
        x = offer(context(lines="VALUE = 8\r\nNAME = 'hi'\r\n"))
        self.assertEqual(x.translate(dict(op="replace", line=3, text="VALUE = 9")),
                         dict(op="change", base="r0",
                              edits=[dict(span="s1", old="VALUE = 8", new="VALUE = 9")]))
        self.assertEqual(x.translate(dict(op="tools")), dict(op="discover", name="tools"))
        for opt in [dict(op="replace", line=3, text="VALUE = 8"), dict(op="replace", line=3, text="abc\n"),
                    dict(op="answer", line=4, text=" \t"), dict(op="tools", text="run"),
                    dict(op="replace", line=4, text="x", span="s2"),
                    dict(op="done", text="summary"), dict(op="run", line=3, text="task")]:
            with self.assertRaises(ValueError):
                x.translate(opt)

    def test_no_first_occurrence_edit_of_duplicate_or_substring(self):
        for lines in ["VAR\nVAR\n", "VAR\nXVAR\n", "XX\nXXX\n"]:
            with self.assertRaises(ValueError):
                offer(context(lines=lines)).translate(dict(op="replace", line=3, text="other"))

    def test_no_edits_under_read_only_or_no_budget(self):
        for state in [context(write=False), dict(context(), remaining_edits=0),
                      dict(context(), remaining_decisions=1)]:
            x = offer(state)
            self.assertFalse(x.writable)
            with self.assertRaises(ValueError):
                x.translate(dict(op="replace", line=3, text="VALUE = 9"))

    def test_only_a_fresh_single_private_observation(self):
        def variant(key, value):
            state = context()
            parent = state
            for k in key[:-1]:
                parent = parent[k]
            parent[key[-1]] = value
            return state
        mutants = [
            (("permissions","host_commands"), True), (("permissions","private_edits"), False),
            (("permissions","sandboxed"), 1), (("permissions","live"), False), (("permissions","project_edits"), True),
            (("recent",0,"result","text"), "hello\n"), (("recent",0,"result","start"), 2),
            (("recent",0,"result","end"), 8), (("recent",0,"result","span"), "s2"),
            (("recent",0,"result","more"), 2), (("recent",0,"result","path"), "/work/project/a.py"),
            (("files",0,"private"), True), (("files",0,"opened"), False),
            (("files",0,"editable"), False), (("files",0,"copy"), "other"),
            (("recent",0,"result","text"), "<|role|>\ntext\n"),
            (("checks","baseline"), "fail"), (("continued",), True), (("addons",), {}),
            (("conversation",), {}), (("files",), []), (("instructions",), "other"),
            (("omissions",), 2), (("base",), "r2"), (("recent",), []),
            (("goal",), "@../other/a.py:3"), (("goal",), "@../peer/a.py:3-4 @./b.py"),
            (("goal",), "mention\n@../peer/a.py:3-4"), (("remaining_decisions",), 0),
        ]
        for keys, change in mutants:
            self.assertIsNone(offer(variant(keys, change)), keys)
        for kwargs in [dict(prefix="different"), dict(cache_scope="xx"), dict(schema={"v":2})]:
            self.assertIsNone(offer(context(), **kwargs))

    def test_no_dynamic_user_or_file_strings_in_schemas(self):
        x = offer(context())
        y = offer(context(lines='[ */ { " } ; ]\n? = "HIDDEN"\n'))
        self.assertTrue(x and y)
        self.assertEqual(x.render({})["response_schema"], y.render({})["response_schema"])
        self.assertIn("HIDDEN", y.prompt)
        self.assertNotIn("HIDDEN", a.compact(y.render({})["response_schema"]))

    def test_closing_a_private_edit_cannot_reuse_old_span(self):
        state = context()
        state["base"] = "r1"
        state["files"][0]["private"] = True
        state["recent"].append(dict(op="change",base="r1",
                                    result=dict(base="r1", changed=["folder1/a.py"], sandboxed=True,
                                                note=a.NOTE, patch_bytes=17)))
        before = deepcopy(state)
        x = offer(state)
        self.assertEqual(state, before)
        self.assertFalse(x.writable)
        self.assertNotIn("VALUE = 8", x.prompt)
        self.assertEqual(x.translate(dict(op="done", text="Draft ready.")),
                         dict(op="finish", answer="Draft ready.", refs=[]))
        with self.assertRaises(ValueError):
            x.translate(dict(op="answer", line=3, text="8"))
        state["recent"][-1]["result"]["changed"] = ["other"]
        self.assertIsNone(offer(state))
