"""Model-free tests for Sandboxed grammar selection. No project or executable required."""
from copy import deepcopy
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import sys
import unittest


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import mask

RAW = json.loads((HERE / "frames.json").read_bytes())
FRAMES = RAW["states"]


def load_peer():
    source = HERE.parents[2] / "integrations/local/peer.py"
    spec = spec_from_file_location("_live_peer", source)
    m = module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


PEER = load_peer()
SCHEMA = PEER.operation_first(RAW["schema"])


def prompt(frame):
    return RAW["prefix"] + "\n" + json.dumps(frame, separators=(",", ":")) + "\n"


def subset(before, after):
    """Positive fragment used by the controller schema."""
    if before == after:
        return True
    if type(before) is not dict or type(after) is not dict or not set(before) <= set(after):
        return False
    for k, value in after.items():
        if k == "anyOf":
            if not value or any(not any(subset(b, a) for b in before[k]) for a in value):
                return False
        elif k == "enum":
            if not value or (k in before and not set(value) <= set(before[k])):
                return False
        elif k in {"minItems", "minLength"}:
            if value < before.get(k, 0):
                return False
        elif k == "maxItems":
            if not 0 <= value <= before.get(k, value):
                return False
        elif k == "properties":
            if value.keys() != before[k].keys() or not all(subset(before[k][p], v) for p, v in value.items()):
                return False
        elif k not in before or not subset(before[k], value):
            return False
    return True


def choices(frame):
    narrowed = mask.narrow(PEER, prompt(frame), SCHEMA)
    assert narrowed is not SCHEMA and subset(SCHEMA, narrowed)
    groups = {}
    for action in narrowed["properties"]["action"]["anyOf"]:
        props = action["properties"]
        name, = props["op"]["enum"]
        if name in groups:
            raise AssertionError("Duplicate operation")
        groups[name] = props
    return groups


class Access(unittest.TestCase):
    def test_both_launches_allow_only_inspection_discovery_or_stopping(self):
        for key in ("edit", "ask"):
            c = choices(FRAMES[key][0])
            self.assertEqual(set(c), {"inspect", "finish", "discover"})
            self.assertEqual(c["inspect"]["path"]["minLength"], 1)
            self.assertEqual(c["discover"]["name"]["enum"], ["workspace", "tools"])
            self.assertEqual(c["finish"]["refs"]["maxItems"], 0)

    def test_former_spans_never_survive_edit(self):
        c = choices(FRAMES["edit"][2])
        self.assertNotIn("change", c)
        self.assertEqual(c["finish"]["refs"]["maxItems"], 0)
        self.assertEqual(c["run"]["name"]["enum"], ["sandbox"])
        f = deepcopy(FRAMES["edit"][2])
        f["remaining_edits"] = None
        self.assertNotIn("change", choices(f))

    def test_both_read_and_write_follow_the_real_observation(self):
        a, b = choices(FRAMES["ask"][1]), choices(FRAMES["edit"][1])
        self.assertTrue({"change", "run"}.isdisjoint(a))
        for c in (a, b):
            self.assertEqual(c["finish"]["refs"]["items"]["enum"], ["s1"])
            self.assertEqual(c["finish"]["refs"]["minItems"], 1)
        self.assertEqual(b["change"]["base"]["enum"], ["r0"])
        self.assertEqual(b["change"]["edits"]["maxItems"], 1)
        self.assertNotIn("finish", b["change"])
        for kind in b["change"]["edits"]["items"]["anyOf"]:
            self.assertEqual(kind["properties"]["span"]["enum"], ["s1"])
        self.assertEqual(b["run"]["name"]["enum"], ["sandbox"])
        self.assertNotIn("change", choices(dict(FRAMES["edit"][1], remaining_edits=0)))

    def test_no_nested_or_uncorroborated_edit(self):
        for change in ("tool", "old", "text", "copied", "private", "folder", "ambiguous"):
            f = deepcopy(FRAMES["edit"][1])
            event = f["recent"][0]
            v = event["result"]
            if change == "tool":
                event["op"] = "discover"
            if change == "old":
                v["base"] = "r1"
            if change == "text":
                v["span"] = "s1 | s2"
            if change == "copied":
                v["copy"] = "project/alias.py"
            if change == "private":
                f["files"][0]["opened"] = False
            if change == "folder":
                event["result"] = {"values": [v]}
            if change == "ambiguous":
                f["files"][0]["editable"] = False
            with self.subTest(problem=change):
                self.assertNotIn("change", choices(f))

    def test_evidence_selects_handles_individually(self):
        f = deepcopy(FRAMES["edit"][1])
        view, = f["recent"]
        for i in range(2, 6):
            obs = deepcopy(view)
            obs["result"].update(span=f"s{i}", editable=i % 2 == 1)
            f["recent"].append(obs)
        c = choices(f)
        self.assertEqual(c["finish"]["refs"]["items"]["enum"], ["s1", "s2", "s3", "s4", "s5"])
        self.assertEqual(c["change"]["edits"]["maxItems"], 3)
        for kind in c["change"]["edits"]["items"]["anyOf"]:
            self.assertEqual(kind["properties"]["span"]["enum"], ["s1", "s3", "s5"])

    def test_unknown_route_schema_or_partial_input_remains_unchanged(self):
        f = FRAMES["edit"][1]
        ps = f["permissions"]
        cases = [dict(f, permissions=dict(ps, **{key: value})) for key, value in
                 (("private_edits", 1), ("sandboxed", 1), ("project_edits", True),
                  ("host_commands", True), ("live", False))]
        cases += [dict(f, addons={}), dict(f, recent=None), dict(f, continued=True), dict(f, instructions="new"),
                  dict(f, goal=None), dict(f, omissions=1), dict(f, mode="fix"), dict(f, checks={}),
                  dict(f, base="unknown"), dict(f, remaining_edits=False), dict(f, files=[{}])]
        for value in [prompt(item) for item in cases] + ["bad", "changed\n" + prompt(f), None]:
            self.assertIs(mask.narrow(PEER, value, SCHEMA), SCHEMA)
        other = dict(SCHEMA, title="changed")
        self.assertIs(mask.narrow(PEER, prompt(f), other), other)

    def test_runtime_changes_only_response_format_for_a_single_decode(self):
        class Base:
            def create_chat_completion(self, **args):
                self.calls.append(args)
                return self.sample

        p = load_peer()
        mask.install(p)
        runtime = p.checked_runtime(Base)()
        runtime.calls = []
        runtime.sample = {"usage": {"prompt_tokens": 44, "completion_tokens": 8}}
        original = deepcopy(SCHEMA)
        for frame in (FRAMES["edit"][1], FRAMES["ask"][0], FRAMES["edit"][2]):
            msg = [{"role": "user", "content": prompt(frame)}]
            request = dict(temperature=0, response_format={"type": "json_object", "schema": SCHEMA},
                           max_tokens=4096, messages=msg)
            self.assertIs(runtime.create_chat_completion(**request), runtime.sample)
            call = runtime.calls[-1]
            self.assertIs(call["messages"], msg)
            self.assertEqual(call, dict(request, response_format=dict(type="json_object", schema=mask.narrow(
                p, prompt(frame), SCHEMA))))
        self.assertEqual(len(runtime.calls), 3)
        self.assertEqual(SCHEMA, original)


if __name__ == "__main__":
    unittest.main()
