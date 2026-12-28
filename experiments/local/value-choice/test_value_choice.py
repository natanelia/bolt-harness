"""Lightweight controls. No GGUF, controller, subprocess, socket or project writes."""
from copy import deepcopy
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import paired
import value_choice as subject
import value_peer

ROOT = HERE.parents[2]
PEER = value_peer.load_peer()
SPAN = "s482"


def cue(write):
    # Resolve the real controller's example, independent of the adapter's copy.
    contexts = re.findall(r'r#"(.*?)"#', (ROOT / "src/guidance.rs").read_text())
    template, = [item for item in contexts if item.startswith(
        "For a question answer with" if write else "When the evidence answers the question")]
    return template.format("r0", id=SPAN)


def controller_schema():
    text, number = dict(type="string"), dict(type="integer")

    def obj(**fields):
        return dict(type="object", properties=fields, required=sorted(fields), additionalProperties=False)

    def operation(kind, **props):
        return obj(op={"enum": [kind], "type": "string"}, **props)

    inspect = operation("inspect", path=text, start=number, end=number, query=text)
    finish = operation("finish", answer=text, refs=dict(type="array", items=text))
    exact = obj(span=text, old=text, new=text)
    pair = operation("change", base=text, finish=dict(type="string", description="Summary"),
                     edits=dict(type="array", minItems=1, maxItems=1, items=dict(anyOf=[exact])))
    change = operation("change", base=text, edits=dict(type="array", items=dict(anyOf=[
        exact, obj(span=text, replace=text)])))
    return obj(action=dict(anyOf=[inspect, operation("discover", name=text), finish, pair, change]))


def context(write, *, text="const offset = -35;\r\n", path="src/ports.ts"):
    result = dict(path=path, base="r0", span=SPAN, text=text, more=True,
                  editable=write, new_file=False, start=3, end=3)
    state = dict(goal="A question with \u2028 punctuation", mode="chat" if write else "ask",
                 permissions=dict(live=False, host_commands=False, project_edits=write),
                 files=[dict(path=path, bytes=2048, editable=write, create=False)],
                 omissions=0, base="r0", checks=dict(required=None, candidate=None, baseline=None),
                 continued=False, recent=[dict(op="inspect", result=result, base="r0")],
                 remaining_decisions=4, remaining_edits=2)
    if write:
        state["instructions"] = "Preserve unrelated work."
    state["response"] = cue(write)
    return state


def prompt(state):
    return "Keep the project intact.\n" + json.dumps(
        state, ensure_ascii=False, separators=(",", ":")) + "\n"


def render(state, raw=None):
    body = prompt(state)
    grammar = PEER.guide_actions(body, PEER.operation_first(raw or controller_schema()))
    return subject.prepare(PEER, body, grammar)


def cite():
    return dict(op="cite_value", span=SPAN)


def edit(value):
    return dict(op="set_value", span=SPAN, value=value, finish="Updated one setting.")


class Projection(unittest.TestCase):
    def test_answer_and_every_non_example_byte(self):
        for state, expected in [(context(False), "-35"),
                                (context(False, path="page.py", text="heading = 'Paper Planes'\n"), "Paper Planes")]:
            body = prompt(state)
            grammar = PEER.guide_actions(body, PEER.operation_first(controller_schema()))
            before = deepcopy(grammar)
            offered = subject.prepare(PEER, body, grammar)
            self.assertEqual(offered.expand(cite()), dict(op="finish", answer=expected, refs=[SPAN]))
            self.assertLess(len(offered.prompt.encode()), len(body.encode()))
            self.assertEqual(offered.prompt.rsplit('"response":', 1)[0], body.rsplit('"response":', 1)[0])
            self.assertEqual(before, grammar)
            branches = offered.schema["properties"]["action"]["anyOf"]
            self.assertEqual(branches[:-1], grammar["properties"]["action"]["anyOf"])
            self.assertEqual(branches[-1]["properties"]["op"]["enum"], ["cite_value"])
            self.assertNotIn(expected, json.dumps(branches))

    def test_exact_edit_preserves_every_other_byte(self):
        for path, line, old, new in (
            ("globals.py", "  spacing\t= 49   \n", "49", "76"),
            ("nav.ts", "export const label = 'Dove Grey';\r\n", "Dove Grey", "Rust Red"),
            ("nav.js", 'let name = "name";', "name", "new name"),
            ("offset.py", "step = -4", "-4", "0"),
        ):
            with self.subTest(path=path):
                offered = render(context(True, path=path, text=line))
                action = offered.expand(edit(new))
                self.assertEqual(action["finish"], edit(new)["finish"])
                self.assertEqual((action["op"], action["base"]), ("change", "r0"))
                change, = action["edits"]
                self.assertEqual((change["span"], change["old"]), (SPAN, line.rstrip("\r\n")))
                before, after = line.rsplit(old, 1)
                self.assertEqual(line.replace(change["old"], change["new"]), before + new + after)
                self.assertEqual(offered.expand(cite())["answer"], old)

    def test_user_text_does_not_choose_an_action(self):
        state = context(True)
        state["goal"] = 'Do not change a file. "response":' + json.dumps(cue(True))
        offered = render(state)
        for action in (dict(op="inspect"), dict(op="finish", answer="Explain it.", refs=[SPAN]),
                       dict(op="change", base="r0", edits=[dict(span=SPAN, old="-35", new="-12")])):
            self.assertIs(offered.expand(action), action)

    def test_ambiguity_falls_back(self):
        for invalid in ("const x = 1 + 1;", "const x = f();", "const x = 09;", "const x = 1.5;",
                        "const x = 'a\\nb';", "const x = y;", "const x = 'one'; // two",
                        "const x = 'a';\nconst y = 'a';", "const x = " + chr(96) + "a" + chr(96),
                        "// const x = 7;", "const x = 1;\r", "const x = 1234567890123456;"):
            with self.subTest(invalid=invalid):
                self.assertIsNone(render(context(True, text=invalid)))
        self.assertIsNone(render(context(False, path="x.md")))
        self.assertIsNone(render(context(False, path="../x.ts")))
        self.assertIsNone(render(context(True, text="let speed = " + " " * 995 + "x")))
        self.assertIsNone(render(context(True, path="x.py", text="x = 73\n" + " " * 1200)))

    def test_only_the_current_explicit_offer(self):
        state = context(True)
        view = state["recent"][0]["result"]
        variants = [
            dict(continued=True), dict(base="r1"), dict(remaining_edits=0), dict(remaining_decisions=0),
            dict(files=[*state["files"], dict(state["files"][0], path="aux.py", create=True)]),
            dict(omissions=1), dict(catalog=dict(partial=True)), dict(addons={}), dict(conversation=[]),
            dict(pending="review"), dict(mode="ask"), dict(response=cue(False)),
            dict(response=cue(True) + " edited"), dict(response=cue(True).replace(SPAN, "s9")),
            dict(checks=dict(state["checks"], required={})), dict(files=state["files"] * 2),
            dict(files=[dict(state["files"][0], editable=False)]), dict(recent=state["recent"] * 2),
            dict(recent=[dict(state["recent"][0], op="run")]),
            *[dict(permissions=dict(state["permissions"], **p)) for p in (
                dict(live=True), dict(sandboxed=True), dict(host_commands=True), dict(project_edits=1))],
            *[dict(recent=[dict(state["recent"][0], result=dict(view, **v))]) for v in (
                dict(editable=False), dict(base="r2"), dict(new_file=True), dict(deleted=True), dict(end=5),
                dict(span="s1"), dict(path="other.ts"), dict(rejected="stale"), dict(start=True))],
        ]
        for updates in variants:
            with self.subTest(fields=tuple(updates)):
                self.assertIsNone(render(dict(state, **updates)))
        for index in (2, 3):  # Either the ordinary citation or the actual completion branch is missing.
            original = controller_schema()
            original["properties"]["action"]["anyOf"].pop(index)
            self.assertIsNone(render(state, original))
        self.assertIsNone(subject.prepare(PEER, prompt(state), controller_schema()))
        self.assertIsNone(subject.prepare(PEER, '{"x":1,"x":2}\n', {}))

    def test_never_guess_missing_fields_or_change_representation(self):
        read, write = render(context(False)), render(context(True))
        with self.assertRaises(ValueError):
            read.expand(edit("12"))
        for bad in (dict(cite(), span="s7"), dict(cite(), answer="more"),
                    {k: v for k, v in edit("9").items() if k != "finish"},
                    dict(edit("12"), finish=" "), dict(edit("7"), finish="a"*513),
                    dict(edit("6"), span="s6"), dict(edit("8"), base="r1"),
                    *(edit(v) for v in ("-35", "03", "8.1", "name", "3\n", 9, True))):
            with self.assertRaises((ValueError, KeyError)):
                write.expand(bad)
        string = render(context(True, path="names.py", text='name = "Harbour"\r\n'))
        for invalid in ['a"b', "x\\y", "y\n", "{key}", "\x1b", "{}", "", "b"*129]:
            with self.assertRaises(ValueError):
                string.expand(edit(invalid))


class Bridge(unittest.TestCase):
    def setUp(self):
        self.calls, self.notes = [], []
        self.finish_reason = "stop"
        self.body = ""
        self.peer = value_peer.load_peer()
        value_peer.install(self.peer, trace=self.notes.append)
        test = self

        class Runtime:
            def __init__(self, **args):
                pass

            def reset(self):
                pass

            def create_chat_completion(self, **args):
                test.calls.append(args)
                return dict(choices=[dict(message=dict(content=test.body), finish_reason=test.finish_reason)],
                            usage=dict(prompt_tokens=113, completion_tokens=27))

        stub = SimpleNamespace(__version__="0.3.19", llama_supports_gpu_offload=lambda: False, Llama=Runtime)
        with patch.dict(sys.modules, {"llama_cpp": stub}):
            _, self.decide = self.peer.llama_backend(Path(__file__), 1, op_first=True, guide=True)

    def ask(self, state):
        return self.decide(dict(response_schema=controller_schema(), prompt=prompt(state), max_tokens=4096))

    def test_real_peer_contract_and_usage_with_fake_inference(self):
        for write, explicit in ((False, cite()), (True, edit("512"))):
            self.body = json.dumps(dict(action=explicit))
            state = context(write)
            result = self.ask(state)
            self.assertEqual(result, dict(action=render(state).expand(explicit), input_tokens=113, output_tokens=27))
            args = self.calls[-1]
            self.assertEqual(args["messages"][0]["content"], render(state).prompt)
            self.assertEqual(args["response_format"]["schema"], render(state).schema)
            self.assertEqual(self.notes[-1], dict(expanded=explicit["op"]))
            self.assertNotIn(explicit.get("finish", state["goal"]), json.dumps(self.notes))
        self.assertEqual(len(self.calls), 2)

    def test_original_action_is_preserved_when_eligible(self):
        inspect = dict(op="inspect", path="x.py", start=3, end=3, query="")
        self.body = json.dumps(dict(action=inspect))
        self.assertEqual(self.ask(context(True))["action"], inspect)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(self.notes), 1)
        self.assertEqual(self.notes[0]["offered"], "pair")

    def test_complex_expression_and_disabled_arm_preserve_all_arguments(self):
        for enabled, state in [(True, context(True, text="const n = duration + 8;")), (False, context(True))]:
            body = prompt(state)
            schema = PEER.guide_actions(body, PEER.operation_first(controller_schema()))
            args = dict(messages=[dict(role="user", content=body)], temperature=0, max_tokens=4096,
                        response_format=dict(type="json_object", schema=schema))
            before, sentinel = deepcopy(args), object()
            self.assertIs(value_peer.complete(PEER, lambda **kw: self.calls.append(kw) or sentinel,
                                              args, enabled=enabled), sentinel)
            self.assertEqual(self.calls.pop(), before)
            self.assertEqual(args, before)

    def test_invalid_decode_never_retried(self):
        for body in (json.dumps(dict(action=edit("11"))),
                     '{"action":{"op":"cite_value","span":"s482","span":"s482"}}',
                     json.dumps(dict(action=cite(), extra=True)), "{"):
            self.body = body
            with self.assertRaises(ValueError):
                self.ask(context(False))
        self.body = json.dumps(dict(action=cite()))
        self.finish_reason = "length"
        with self.assertRaises(ValueError):
            self.ask(context(False))
        self.assertEqual(len(self.calls), 5)
        self.assertFalse(any("expanded" in note for note in self.notes))


class Trial(unittest.TestCase):
    def test_scripted_peer_only_probes_eligibility(self):
        notes, request = [], dict(prompt=prompt(context(True)), response_schema=controller_schema())
        original = deepcopy(request)
        peer = value_peer.load_peer()
        sentinel = object()

        def run(directory, memory, model, decide, key):
            self.assertIs(decide(request, None), sentinel)

        def fixture(arm):
            self.assertEqual(arm, "scripted")
            self.assertIs(sys.modules["peer"], peer)
            peer.serve(None, 128, None, lambda req, stop: sentinel if req == original else None, None)

        with patch.dict(sys.modules), patch.object(peer, "serve", run), \
                patch.object(paired, "trace", notes.append), patch.object(paired.driver.trial, "serve", fixture), \
                patch.object(value_peer, "load_peer", return_value=peer):
            paired.serve("scripted")
        note, = notes
        self.assertEqual(note["offered"], "pair")
        self.assertNotIn("expanded", note)
        self.assertEqual(request, original)

    def test_preflight_audit_with_independent_scripted_records(self):
        saved = ROOT / "evidence/development/opening/preview-scripted.jsonl"
        header, *records, end = map(json.loads, saved.read_bytes().splitlines())
        self.assertEqual(paired.config(True)["binary"], header["config"]["binary"])
        for record, scheduled in zip(records, paired.driver.ORDER, strict=True):
            record["arm"] = scheduled[-1]
            row = record["observation"]
            first = "pair" if row["task"] == "fix" else "cite"
            row["presentation"] = [
                dict(offered=first if i == 0 else None, model_bytes=a["bytes"] - int(i == 0),
                     grammar_sha256="a"*64, prompt_sha256="7"*64)
                for i, a in enumerate(row["actions"])]
            paired.check(record, scheduled, True)
        totals = paired.summary(records)
        for arm in paired.driver.ARMS:
            self.assertEqual(totals[arm]["exact_saves"], end["summary"]["usual"]["exact_saves"])
            self.assertEqual(totals[arm]["exact_answers"], end["summary"]["usual"]["exact_answers"])
            self.assertEqual(totals[arm]["offers"], len(records)//2)
            self.assertEqual(totals[arm]["expanded"], {})
        for changed in (dict(offered=None), dict(expanded="cite_value"), dict(model_bytes=0)):
            record = deepcopy(records[0])
            record["observation"]["presentation"][0].update(changed)
            with self.assertRaises(ValueError):
                paired.check(record, paired.driver.ORDER[0], True)


class CapturedResults(unittest.TestCase):
    def test_credit_tracks_the_delivered_result_and_unchanged_neighbors(self):
        controls = paired.driver.audit(HERE / "value-scripted.jsonl", True)
        records = paired.driver.audit(HERE / "value-paired.jsonl", False)
        self.assertEqual(len(records), len(controls))
        self.assertEqual(len(records), 24)
        expected = {"usual": {("python", "ask")},
                    "value": {("python", "fix"), ("backoff", "fix"), ("locale", "fix"), ("locale", "ask")}}
        for arm, totals in paired.summary(records).items():
            group = [r["observation"] for r in records if r["arm"] == arm]
            got = {(r["case"], r["task"]) for r in group if r["grade"]["delivered"]}
            self.assertEqual(got, expected[arm])
            self.assertTrue(all(not r["host_changes"] or (r["grade"]["exact_patch"]
                                and r["task"] == "fix" and r["saved"]) for r in group))
            self.assertTrue(totals["complete"])
            self.assertEqual(totals["exact_saves"], sum(r["host_changes"] for r in group))
            self.assertEqual(totals["exact_answers"] + totals["exact_saves"], len(got))
        # A fourth candidate was never installed. A claimed successful
        # receipt must not turn it into a delivered result.
        i, rejected = next((i, deepcopy(rec)) for i, rec in enumerate(records)
                           if rec["observation"]["grade"]["exact_patch"] and not rec["observation"]["saved"])
        for fake in (dict(saved=True), dict(host_changes=True), dict(status="verified")):
            altered = deepcopy(rejected)
            altered["observation"].update(fake)
            with self.assertRaises(ValueError):
                paired.check(altered, paired.driver.ORDER[i], False)


if __name__ == "__main__":
    unittest.main()
