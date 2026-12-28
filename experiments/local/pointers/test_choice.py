"""Check exact local expansion using only synthetic data and static grammar shapes."""
from pathlib import Path
import json
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent/"marked")]
import choice
import adapter
from test_adapter import context, ask
import lab


def query(goal, *, lines="COUNT = 21\nBILL = 11\n", write=True, changes=None):
    state = context(lines=lines, write=write)
    state["goal"] = goal+" @../peer/a.py:3-4"
    if changes:
        state.update(changes)
    with patch.multiple(adapter, PREFIX=adapter.fingerprint("Rules"), SCHEMA=adapter.fingerprint("{}"),
                        INSTRUCTION=[adapter.fingerprint(f"Fixture {k}") for k in [False, True]]):
        return choice.present(SimpleNamespace(strict_object=json.loads), ask(state))


class Pointers(unittest.TestCase):
    def test_question_disallows_private_change_even_under_chat(self):
        for question in ("What is the value?", "What would change", "Review the file", "Do not change anything",
                         "Should I replace 1 with 2?", "A label", "Settle the question"):
            with self.subTest(question=question):
                result = query(question)
                self.assertEqual(result.operation, "answer")
                self.assertEqual(result.translate(dict(line=3, value="21")),
                                 dict(op="finish", refs=["s1"], answer="21 ../peer/a.py:3"))
                with self.assertRaises(ValueError):
                    result.translate(dict(line=3,old="21",new="8"))

    def test_permission_and_budget_dominate_words(self):
        for read in (dict(write=False), dict(changes=dict(remaining_edits=0)),
                     dict(changes=dict(remaining_decisions=1))):
            self.assertEqual(query("Change COUNT", **read).operation,"answer")
        self.assertIsNone(query("Change COUNT",changes=dict(continued=True)))
        self.assertIsNone(query("Change COUNT",changes=dict(base="r2")))
        self.assertIsNone(query("Change COUNT",changes=dict(omissions=1)))
        self.assertIsNone(query("Change COUNT",changes=dict(permissions=dict(host_commands=True))))
        self.assertIsNone(query("Change COUNT <|control|>"))
        self.assertEqual(query("Please", lines="# change from 11 to 8\nCOUNT = 21\n").operation,"answer")

    def test_edit_preserves_indent_and_adjacent_value(self):
        offer = query("Set the fee to 9",lines=" fee = 7 # keep\n tax = 7\n")
        self.assertEqual(offer.operation, "replace")
        self.assertEqual(offer.translate(dict(line=3,old="7",new="9")),
                         dict(op="change",base="r0",edits=[dict(span="s1",old=" fee = 7 # keep",
                                                                  new=" fee = 9 # keep")]))

    def test_repeated_preimage_keeps_original_endings(self):
        for middle, end in (("\n","\n"),("\r\n",""),("\r\n","\r\n"),("\n","\r\n")):
            row = "  send(7)"
            body = row+middle+row+end
            offer = query("Change the second value",lines=body)
            edit, = offer.translate(dict(line=4,old="7",new="9"))["edits"]
            self.assertEqual(edit["old"],body)
            self.assertEqual(edit["new"],row+middle+"  send(9)"+end)

    def test_answer_requires_current_grounded_line(self):
        x = query("Which first?")
        for act in (dict(line=0,value="21"), dict(line=3,value=21), dict(line=3,value=""),
                    dict(line=3,value="22"),dict(line=4,value="21"),dict(line=3,value="21",path="xx"),
                    dict(line=3.0,value="21"), dict(line=True,value="21")):
            with self.subTest(act=act), self.assertRaises(ValueError):
                x.translate(act)

    def test_a_substring_of_an_identifier_is_not_a_second_word(self):
        self.assertEqual(choice.token_change("with open(p, 'w')", "w", "a"), "with open(p, 'a')")

    def test_token_classes(self):
        for body,old,new in (("time='09:30'", "09:30","10:00"),("f.call(item)","call","emit"),
                             ("item=99","99","12"), ("q=0.2","0.2","0.01")):
            self.assertEqual(choice.token_change(body,old,new),body.replace(old,new))
        for body, old, new in (("var=22","2","4"), ("v=100","10","20"), ("v_n","v","p"),
                               ("int","in","x"), ("1.75","75","43"), ("s=-5","5","8"),
                               ("λv","v","x"), ("old","old","new()"), ("x+x","x","z"), ("0","0","x"),
                               ("x","x","x"), ("x","x","\n"), ("x","x","a"*81), ("x","x",True)):
            with self.subTest(body=body), self.assertRaises(ValueError):
                choice.token_change(body,old,new)

    def test_schema_contains_no_input_bytes(self):
        for cmd in ("Adjust the value","Check the field"):
            a = query(cmd,lines="task = 7\nfield = 7\n")
            b = query(cmd,lines="unexpected = 'untrusted'\nfield = 1\n")
            self.assertEqual(a.render({})["response_schema"],b.render({})["response_schema"])
            self.assertNotIn("untrusted",json.dumps(b.render({})["response_schema"]))

    def test_driver_is_fixed(self):
        with lab.prepare(False) as entry:
            self.assertIn("bolt.pointer-study/1",entry.read_text())
            self.assertEqual((entry.parent/"choice.py").read_bytes(),(HERE/"choice.py").read_bytes())


if __name__ == "__main__":
    unittest.main()
