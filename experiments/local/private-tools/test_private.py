"""Independent negative controls. No model, filesystem changes or account."""
from copy import deepcopy
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent


def load(name, path):
    spec = spec_from_file_location(name, path)
    mod = module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


m = load("_named_projection", HERE / "adapter.py")
validator = load("_named_constraints", HERE.parent / "named-file/adapter.py")
peer = load("_unmodified_peer", HERE.parents[2] / "integrations/local/peer.py")
reference = json.loads((HERE.parent / "sandbox-actions/frames.json").read_bytes())
ordinary = json.loads((HERE.parent / "line-tools/frames.json").read_bytes())
for flow in reference["states"].values():
    for state in flow[1:]:
        state["recent"][0]["result"].update(end=2, more=False, text="RATE = 40\nFLOOR = 40\n")


def frame(step=1, name="edit"):
    return deepcopy(reference["states"][name][step])


def arguments(state, prefix=None):
    body = (prefix or reference["prefix"]) + "\n" + m.compact(state) + "\n"
    return dict(messages=[dict(role="user", content=body)], temperature=0, max_tokens=4096,
                response_format=dict(type="json_object", schema=peer.operation_first(reference["schema"])))


def present(state):
    return m.project(peer, validator, arguments(state))


def answer(text, reason="stop"):
    return dict(choices=[dict(finish_reason=reason, message=dict(content=text))],
                usage=dict(prompt_tokens=234, completion_tokens=12))


class Projection(unittest.TestCase):
    def test_only_authorized_stage_specific_choices(self):
        for task in ("ask", "edit"):
            start = present(frame(0, task))
            self.assertEqual(start.translate({"read": "../other/rate.py"}),
                             dict(op="inspect", path="../other/rate.py", start=1, end=0, query=""))
            current = present(frame(1, task))
            self.assertEqual(current.translate({"answer": "40"}), dict(op="finish", refs=["s1"], answer="40"))
            self.assertEqual(current.translate({"more": "tools"}), dict(op="discover", name="tools"))
            self.assertEqual(bool(current.lines), task == "edit")
            self.assertNotIn("RATE = 40", start.prompt)
            self.assertIn("FLOOR = 40", current.prompt)
            for selector in (start, current):
                for choice in ({"run": "host"}, {"op": "change"}, {"read": "rate.py"},
                               {"answer": "yes", "refs": ["s2"]}, {"answer": ""}, {"more": "host"}):
                    with self.assertRaises(ValueError):
                        selector.translate(choice)
        short = {"replace": "RATE = 40", "with": "RATE = 60"}
        private = present(frame(1))
        self.assertEqual(private.translate(short),
                         dict(op="change", base="r0", edits=[dict(span="s1", old="RATE = 40", new="RATE = 60")]))
        expired = present(frame(2))
        self.assertNotIn("RATE = 40", expired.prompt)
        self.assertEqual(expired.translate({"answer": "Draft ready."})["refs"], [])
        for guard in (start, present(frame(1, "ask")), expired):
            with self.assertRaises(ValueError):
                guard.translate(short)
        for bad in ("RATE = 40", "", 1, "RATE = 60\n", "\tRATE = 60", "A\rB", "a" * 513, "\x1b[H"):
            with self.assertRaises(ValueError):
                private.translate(dict(short, **{"with": bad}))
        for old in ("40", "RATE", "rate = 40", "RATE = 50", False):
            with self.assertRaises(ValueError):
                private.translate(dict(short, replace=old))

    def test_no_transition_to_host_or_project(self):
        clean = frame()
        for live in (True, False):
            for project in (True, False):
                for host in (True, False):
                    for sandbox in (True, False):
                        data = deepcopy(clean)
                        data["permissions"].update(live=live, project_edits=project, host_commands=host,
                                                   sandboxed=sandbox)
                        self.assertEqual(present(data) is not None, live and sandbox and not host and not project)
        for current in ordinary["frames"]:
            args = arguments(current, prefix=ordinary["prefix"])
            self.assertIsNone(m.project(peer, validator, args))
        for branch in ("project_edits", "sandboxed", "host_commands", "private_edits", "live"):
            for altered in (None, 0, 1, "true", {}, []):
                state = frame()
                state["permissions"][branch] = altered
                self.assertIsNone(present(state))

    def test_open_scope_uncertainty_and_changed_schema_keep_original(self):
        for changed in (dict(goal="Inspect both ../x.py and ../other/rate.py"), dict(base="r2"),
                        dict(remaining_decisions=0), dict(addons=[]), dict(omissions=1), dict(continued=True),
                        dict(instructions="Save locally"), dict(checks={}), dict(goal="No path")):
            self.assertIsNone(present(dict(frame(), **changed)))
        closed = present(dict(frame(), remaining_edits=0))
        self.assertFalse(closed.lines)
        for changed in (dict(span=""), dict(text="X\n"), dict(more=True), dict(text="<|stop|>\nx"),
                        dict(path="/work/project/rate.py"), dict(copy="other.py"), dict(base="r2")):
            state = frame()
            state["recent"][0]["result"].update(changed)
            self.assertIsNone(present(state))
        args = arguments(frame())
        args["response_format"]["schema"]["external"] = True
        self.assertIsNone(m.project(peer, validator, args))
        for arg in (args, dict(arguments(frame()), max_tokens=2), dict(arguments(frame()), tools=[])):
            self.assertEqual(m.sample(peer, validator, lambda **x: x, arg), arg)

    def test_no_side_parse_or_repair(self):
        args = arguments(frame())
        attempts = []

        def stub(**request):
            attempts.append(request)
            return answer('{"replace":"RATE = 40","with":"RATE = 60"}')

        reply = m.sample(peer, validator, stub, args)
        self.assertEqual(len(attempts), 1)
        self.assertLess(len(attempts[0]["messages"][0]["content"]), len(args["messages"][0]["content"]))
        self.assertEqual(reply["usage"], answer("")["usage"])
        self.assertEqual(json.loads(reply["choices"][0]["message"]["content"])["action"]["op"], "change")
        for text, reason in [('{"answer":"a","answer":"b"}', "stop"), ('{"answer":"x"}', "length"),
                             ('{"read":', "stop"), ('{"answer":"x"} unwanted', "stop"),
                             ('{"answer":"x","run":"host"}', "stop")]:
            with self.assertRaises(ValueError):
                m.sample(peer, validator, lambda **kwargs: answer(text, reason), args)


if __name__ == "__main__":
    unittest.main()
