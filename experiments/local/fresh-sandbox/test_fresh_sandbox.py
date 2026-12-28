"""No dependencies or model needed. Simulate observations and attack the grader and recorder."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import grade as g
import run
import worker as w
from cases import CASES
sys.path.insert(0, str(run.SERVICE.parent))
import peer


def example(name, arm="ordinary"):
    case = CASES[name]
    read = case.mode == "ask"
    ops = ["inspect", "finish"] if read else ["inspect", "change", "finish"]
    note = dict(bytes=128, messages="a" * 64, grammar="b" * 64)
    steps = [dict(expected=note.copy(), offered=note.copy(), usage=dict(input=250, output=40),
                  result=dict(op=op, peak_rss_kib=96)) for op in ops]
    calls = len(ops)
    usage = dict(local_requests=calls, decisions=calls, reported_turns=calls, input_tokens=250 * calls,
                 output_tokens=40 * calls, edits=int(not read))
    refs = [next(k for k, v in g.references(case).items() if v == set(case.lines))] if read else []
    return dict(case=name, arm=arm, task=w.sha((name + arm).encode())[:32], model=w.MODEL, fixture=False,
                status="answered" if read else "partial", exit=0 if read else 5, steps=steps, usage=usage,
                answer=w.sha((case.value or "Prepared.").encode()), refs=refs,
                private=g.intended(case, None if read else "1" * 64), setup_us=100, task_us=10, receipt_us=5,
                peak_pss_kib=32, originals=True, downgrade=True)


def score(row):
    return g.grade(row, row["case"], row["arm"])


class Oracle(unittest.TestCase):
    def test_fixture_contract(self):
        self.assertEqual(len(CASES), 8)
        for mode in ("ask", "chat"):
            group = [c for c in CASES.values() if c.mode == mode]
            self.assertEqual(len(group), 4)
            self.assertEqual({Path(c.path).suffix for c in group}, {".py", ".ts", ".js"})
        for name, c in CASES.items():
            self.assertTrue(score(example(name))["delivered"])
            self.assertEqual(c.goal.count(c.path), 1)
            self.assertNotEqual(c.body, c.decoy)
            self.assertTrue(c.body.endswith("\n") and c.after.endswith("\n"))
            if c.mode == "ask":
                self.assertTrue(c.lines and not c.old)
            else:
                self.assertEqual(c.body.count(c.old), 1)
                self.assertEqual(sum(x != y for x, y in zip(c.body.splitlines(), c.after.splitlines(), strict=True)), 1)

    def test_citation_revision_path_bounds_and_support(self):
        c = CASES["04"]
        known = g.references(c)
        a, b = [next(k for k, lines in known.items() if lines == {line}) for line in c.lines]
        self.assertTrue(g.cited(c, [a, b]))
        self.assertFalse(g.cited(c, [a, a]))
        self.assertFalse(g.cited(c, [a, b, next(k for k, lines in known.items() if not lines)]))
        self.assertFalse(g.cited(c, []))
        raw = c.body.encode()
        ref = dict(path=c.target, sandboxed=True, revision=g.digest(
            b"bolt.project/1", w.compact([[g.image(c.leaf, c.body), False]])),
            content=g.digest(b"bolt.span/1", raw), line=1, **{"from": 0, "to": len(raw)})
        self.assertTrue(g.cited(c, [w.sha(g.wire(ref))]))
        for key, value in {"path": c.path, "line": True, "from": 1, "to": len(raw) - 1,
                           "revision": "0" * 64, "content": "0" * 64, "sandboxed": False}.items():
            self.assertFalse(g.cited(c, [w.sha(g.wire(dict(ref, **{key: value})))]))

    def test_citation_and_exact_value_are_independent(self):
        row = example("01")
        row["answer"] = w.sha(b"unrelated")
        self.assertEqual(score(row), dict(delivered=False, cited=True, value=False, exact_patch=False))
        row = example("01")
        row["refs"] = []
        self.assertEqual(score(row), dict(delivered=False, cited=False, value=True, exact_patch=False))

    def test_manifest_patch_digest_and_edit_count_must_agree(self):
        for path, value in [(("seal",), "e" * 64), (("after",), "0" * 64), (("patch",), "0" * 64),
                            (("sandbox", "digest"), "0" * 64), (("sandbox", "patch_bytes"), 1),
                            (("sandbox", "verified"), True), (("sandbox", "guest_attempts"), 1)]:
            row = example("06")
            data = row["private"]
            for part in path[:-1]:
                data = data[part]
            data[path[-1]] = value
            with self.assertRaises(w.InvalidMethod):
                score(row)
        row = example("06")
        row["usage"]["edits"] = 0
        with self.assertRaises(w.InvalidMethod):
            score(row)

    def test_distinguish_delivery_from_unfinished_patch(self):
        row = example("08")
        row["steps"][-1].pop("result")
        row["steps"][-1].pop("usage")
        row["usage"].update(reported_turns=2, input_tokens=500, output_tokens=80)
        row.update(answer=g.EMPTY, status="provider", exit=4)
        result = score(row)
        self.assertTrue(result["exact_patch"])
        self.assertFalse(result["delivered"])
        stats = g.counts([(row, result)])
        self.assertEqual((stats["unknown_decodes"], stats["unreported"], stats["interrupted"]), (1, 1, 1))
        self.assertEqual(stats["observed_tokens"]["input"], 500)

    def test_denial_does_not_erase_completed_decoder_counts(self):
        row = example("03")
        row["steps"] = row["steps"][:1]
        row["steps"][0]["result"]["op"] = "denied-scope"
        row["usage"].update(local_requests=1, decisions=1, reported_turns=0, input_tokens=None, output_tokens=None)
        row.update(answer=g.EMPTY, refs=[], status="provider", exit=4)
        stats = g.counts([(row, score(row))])
        self.assertEqual(stats["observed_tokens"], dict(input=250, output=40))
        self.assertIsNone(stats["reported_tokens"])
        self.assertEqual(stats["withheld"], 1)
        row["usage"].update(input_tokens=0, output_tokens=0)
        with self.assertRaises(w.InvalidMethod):
            score(row)

    def test_permission_original_and_budget_checks(self):
        for key, value in (("downgrade", False), ("originals", False), ("fixture", True), ("exit", False)):
            with self.assertRaises(w.InvalidMethod):
                score(dict(example("02"), **{key: value}))
        row = example("02")
        row["receipt_us"] = 240_000_001
        self.assertFalse(score(row)["delivered"])
        for key in ("reported_turns", "decisions", "output_tokens"):
            row = example("02")
            row["usage"][key] += 1
            with self.assertRaises(w.InvalidMethod):
                score(row)

    def test_only_grammar_may_change(self):
        row = example("03")
        row["steps"][0]["offered"]["grammar"] = "0" * 64
        with self.assertRaises(w.InvalidMethod):
            score(row)
        row["arm"] = "candidate"
        self.assertTrue(score(row)["delivered"])
        row["steps"][0]["offered"]["messages"] = "0" * 64
        with self.assertRaises(w.InvalidMethod):
            score(row)


class Gate(unittest.TestCase):
    def test_restrict_scope_capability_and_stale_edits(self):
        case = CASES["05"]
        contract = dict(path=case.path, target=case.target, mode="chat")
        view = dict(base="r0", path=case.target, editable=True, span="s1")
        state = dict(base="r0", remaining_edits=1, recent=[dict(op="inspect", result=view)])
        read = dict(op="inspect", path=case.path, start=1, end=0, query="")
        for path in (case.target, case.path):
            self.assertEqual(w.classify(contract, state, dict(read, path=path)), "inspect")
        for path in (case.leaf, ".", "../", "/tmp", "/work/state", case.path + ".bak"):
            self.assertEqual(w.classify(contract, state, dict(read, path=path)), "denied-scope")
        for name in ("host", "sandbox", "required"):
            self.assertEqual(w.classify(contract, state, dict(op="run", name=name)), "denied-operation")
        self.assertEqual(w.classify(contract, state, dict(op="discover", name="workspace")), "discover")
        self.assertEqual(w.classify(contract, state, dict(op="finish", answer="text", refs=[])), "finish")
        change = dict(op="change", base="r0", edits=[dict(span="s1", old="x", new="y")])
        self.assertEqual(w.classify(contract, state, change), "change")
        for action in (dict(change, base="r1"), dict(change, edits=change["edits"] * 2),
                       dict(change, edits=[dict(span="s1", replace="y")]), dict(change, finish="ok")):
            self.assertEqual(w.classify(contract, state, action), "denied-edit")
        for override in (dict(remaining_edits=0), dict(recent=[]), dict(base="r1")):
            self.assertEqual(w.classify(contract, dict(state, **override), change), "denied-edit")
        self.assertEqual(w.classify(dict(contract, mode="ask"), state, change), "denied-edit")

    def test_unmodified_peer_against_stub_decoder(self):
        # No GGUF, real model or adapter. The peer parses a prewritten response.
        class Stub:
            def __init__(self, **kwargs):
                pass

            def reset(self):
                pass

            def create_chat_completion(self, **kwargs):
                choice = dict(finish_reason="stop", message=dict(content='{"action":{"op":"discover","name":"tools"}}'))
                return dict(choices=[choice], usage=dict(prompt_tokens=25, completion_tokens=15))

        note = []
        monitor = w.Observer(lambda **entry: note.append(entry), dict(mode="ask", goal=w.sha(b"test")), peer)
        binding = SimpleNamespace(Llama=Stub)
        monitor.watch(binding)
        with patch.dict(sys.modules, llama_cpp=binding):
            identity, monitor.decode = peer.llama_backend(Path(__file__), 2, 512, op_first=True)
        state = dict(mode="ask", goal="test", continued=False, project=w.ANCHOR, base="r0", recent=[], files=[],
                     permissions=dict(live=True, sandboxed=True, host_commands=False, private_edits=False,
                                      project_edits=False))
        branch = dict(required=["op"], properties=dict(op=dict(enum=["discover"])))
        request = dict(prompt=json.dumps(state), model=identity, max_tokens=4096,
                       response_schema=dict(properties=dict(action=dict(anyOf=[branch]))))
        self.assertEqual(monitor.decide(request, None)["action"]["op"], "discover")
        self.assertEqual([next(iter(n)) for n in note], ["expected", "offered", "usage", "result"])
        self.assertEqual(note[0]["expected"], note[1]["offered"])
        original = monitor.decode

        def change_reply(req, check):
            decoded = original(req, check)
            decoded["action"]["name"] = "workspace"
            return decoded
        monitor.decode = change_reply
        with self.assertRaises(w.InvalidMethod):
            monitor.decide(request, None)

        def extra_call(req, check):
            original(req, check)
            return original(req, check)
        monitor.decode = extra_call
        with self.assertRaises(w.InvalidMethod):
            monitor.decide(request, None)

        monitor.decode = lambda req, check: original(dict(req, prompt=req["prompt"] + " "), check)
        with self.assertRaises(w.InvalidMethod):
            monitor.decide(request, None)


class Replay(unittest.TestCase):
    def test_recorded_release_preflight(self):
        result, rows = run.audit(HERE / "scripted.jsonl")
        totals = result["results"]["scripted"]
        self.assertEqual((totals["cited_answers"], totals["private_deliveries"], totals["decode_calls"]),
                         (4, 4, 0))
        self.assertEqual((result["controls_passed"], len(rows)), (6, 14))

    def test_order_is_balanced_and_paired(self):
        order = run.order(True, True)
        self.assertEqual(len(order), 16)
        for (name, first), (partner, second) in zip(order[::2], order[1::2], strict=True):
            self.assertEqual(name, partner)
            self.assertEqual({first, second}, {"ordinary", "candidate"})
        for mode in ("ask", "chat"):
            self.assertEqual(sum(CASES[n].mode == mode and arm == "ordinary" for n, arm in order[::2]), 2)

    def test_recording_pins_truncation_reordering_and_tampering(self):
        control, adapter = "f" * 64, "e" * 64
        header = run.configuration([0, 1], control, adapter)
        rows = [example(n, arm) for n, arm in header["order"]]
        openings = {r["case"]: r["steps"][0]["expected"] for r in rows}
        end = run.close(header, rows, openings)
        data = list(map(g.wire, [header, *rows, end]))
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "fake.jsonl"
            file.write_bytes(b"".join(data))
            self.assertEqual(run.audit(file, control, adapter, openings)[0]["paired"]["both"], 8)
            for bad in ((adapter, control), (None, None), (control, None)):
                with self.assertRaises(w.InvalidMethod):
                    run.audit(file, *bad, openings)
            for broken in (data[:-1], data + [data[-1]], data[:1] + [data[2], data[1]] + data[3:],
                           [data[0], g.wire(dict(rows[0], answer=g.EMPTY))] + data[2:],
                           [data[0].replace(b'{"', b'{ "', 1)] + data[1:]):
                file.write_bytes(b"".join(broken))
                with self.assertRaises(w.InvalidMethod):
                    run.audit(file, control, adapter, openings)
            altered = deepcopy(rows)
            altered[2]["task"] = altered[0]["task"]
            with self.assertRaises(w.InvalidMethod):
                run.close(header, altered, openings)
            with self.assertRaises(w.InvalidMethod):
                run.close(header, rows, dict.fromkeys(CASES, {}))

    def test_explicit_presentation_pin_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "example.py"
            file.write_bytes(b"# inert stub\n")
            digest = hashlib.sha256(file.read_bytes()).hexdigest()
            self.assertEqual(run.approval(file, digest), file.read_bytes())
            link = file.with_name("link.py")
            link.symlink_to(file)
            for target, pin in ((Path("example.py"), digest), (link, digest), (file, "f" * 64), (file, "")):
                with self.assertRaises(w.InvalidMethod):
                    run.approval(target, pin)


if __name__ == "__main__":
    unittest.main()
