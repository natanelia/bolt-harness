#!/usr/bin/env python3
"""Protocol consumer tests. In-memory event fixtures never leave this process."""
import copy
import json
from pathlib import Path
import unittest

import ci_check as ci


def fixture(key="python-external"):
    terminal = json.loads((Path(__file__).resolve().parents[1]/"evidence/acceptance"/(key+".json")).read_bytes())
    r = terminal["receipt"]
    result = []

    def emit(kind, **kwargs):
        result.append(dict(schema="bolt.event/1", seq=len(result)+1, task=r["task"], event=kind, **kwargs))

    emit("plan", base=r["base"], limits=r["limits"], profile=r["environment"]["profile"], route="external",
         host_publication=False, guest=r["environment"]["runner"], scope="stale-link/1", checks=44,
         exposure="selected file to offline Linux guest only", account="local, no credentials",
         aggregate_memory_enforced=False)
    for s in r["trace"]["spans"]:
        name = s["operation"]
        if name != "setup":
            emit("start", operation=name, revision=s["revision"])
        if name in ("baseline", "candidate"):
            emit("guest_created", phase=name, effect=("1" if name == "baseline" else "2")*32)
        emit("span", span=s)
        if name in ("baseline", "candidate"):
            obs = r["before"] if name == "baseline" else r["after"]
            emit("observation", phase=name, revision=s["revision"], witness=obs["witness"], inventory=44)
    result.append(terminal)
    return json.loads(json.dumps(result))


def encode(events):
    return b"".join(json.dumps(event, separators=(",", ":")).encode()+b"\n" for event in events)


class Protocol(unittest.TestCase):
    def setUp(self):
        self.events = fixture()
        self.r = self.events[-1]["receipt"]
        self.raw = encode(self.events)

    def grade(self, raw, **kwargs):
        config = dict(exit_code=0, lang="python", budget=120, memory=1024,
                      started_ms=self.r["started_ms"]-10, finished_ms=self.r["started_ms"]+50000,
                      wall_us=50_000_000)
        return ci.assess(raw, **{**config, **kwargs})[0]

    def test_independent_reference(self):
        self.assertEqual(len(list(ci.cases())), 44)
        self.assertEqual(self.r["before"]["digest"], ci.expected("baseline")["digest"])
        self.assertEqual(self.r["after"]["digest"], ci.expected("candidate")["digest"])
        self.assertEqual(self.grade(self.raw), "verified")
        ts = fixture("typescript-external")
        start = ts[-1]["receipt"]["started_ms"]
        self.assertEqual(self.grade(encode(ts), lang="typescript", started_ms=start-1,
                                    finished_ms=start+51_000), "verified")

    def test_every_event_required(self):
        self.assertEqual(len(self.events), 21)
        for i in range(len(self.events)):
            cut = copy.deepcopy(self.events)
            del cut[i]
            for seq, event in enumerate(cut, 1):
                event["seq"] = seq
            with self.subTest(omitted=i):
                self.assertEqual(self.grade(encode(cut)), "unresolved")

    def test_terminal_and_bounds(self):
        for candidate in (b"", self.raw[:-1], self.raw+b" \n", self.raw+b"\n", self.raw+self.raw,
                          self.raw.replace(b'"seq":1,', b'"seq":1,"seq":1,', 1),
                          self.raw.replace(b'"seq":1,', b'"seq":true,', 1),
                          self.raw.replace(b'"seq":1,', b'"seq":NaN,', 1),
                          self.raw.replace(b'"seq":1,', b'"seq":1.0,', 1),
                          self.raw.replace(b'"seq":1,', b'"seq":9,', 1),
                          b"\xff"+self.raw, b" "*ci.MAX_EVENT+self.raw, b"\n"*ci.MAX_STREAM):
            self.assertEqual(self.grade(candidate), "unresolved")
        self.assertEqual(self.grade(self.raw, exit_code=1), "unresolved")
        self.assertEqual(self.grade(self.raw, memory=1023), "unresolved")
        self.assertEqual(self.grade(self.raw, lang="javascript"), "unresolved")
        self.assertEqual(self.grade(self.raw, wall_us=120_000_001), "exhausted")
        self.assertEqual(self.grade(self.raw, candidate="1"*64), "stale")
        self.assertEqual(self.grade(self.raw, finished_ms=self.r["valid_until_ms"]), "unresolved")
        self.assertEqual(self.grade(self.raw, started_ms=self.r["started_ms"]+1), "unresolved")

    def test_positive_claim_cannot_survive_mutations(self):
        changes = [
            ("route", "recipe"), ("host_changes", ["graph.py"]), ("policy", "other"),
            ("unresolved_effects", ["unconfirmed"]), ("reasons", ["stale"]),
            ("usage/model_calls", 1), ("usage/amount_microusd", 1), ("usage/guest_attempts", 1),
            ("contract/required", 1), ("contract/digest", "0"*64), ("environment/network", "on"),
            ("base/path", "extra.py"), ("base/bytes", 99999999), ("candidate/content", "1"*64),
            ("candidate/revision", self.r["base"]["revision"]), ("before/reproduced", False),
            ("before/witness/output", [["A", "C"]]), ("before/first_failure/expected", []),
            ("after/phase", "baseline"), ("after/passed", 1), ("after/digest", "0"*64),
            ("after/failed", 4), ("after/skips", 1), ("after/witness/output", []),
            ("after/boundary/output", []), ("after/previous_unchanged", False),
            ("after/first_failure", {"id": 0}), ("obligations/1/state", "stale"),
            ("obligations/4/evidence_refs", []), ("obligations/2/inputs", []),
            ("trace/spans/3/metrics/truncated", True), ("trace/spans/6/metrics/command_exit", 1),
            ("trace/first_valid_candidate_us", None), ("trace/spans/1/parents", []),
            ("trace/spans/7/revision", "stale"), ("trace/spans/3/seq", 0),
        ]
        for path, bad in changes:
            events = copy.deepcopy(self.events)
            target = events[-1]["receipt"]
            *parts, key = path.split("/")
            for part in parts:
                target = target[int(part)] if isinstance(target, list) else target[part]
            target[key] = bad
            with self.subTest(path=path):
                self.assertEqual(self.grade(encode(events)), "unresolved")

    def test_no_implicit_authority(self):
        for status, code in ci.CODES.items():
            if status == "verified":
                continue
            event = dict(schema="bolt.event/1", event="terminal", seq=1, exit=code, status=status)
            self.assertEqual(self.grade(encode([event]), exit_code=code), status)
        read = dict(schema="bolt.event/1", event="terminal", seq=1, exit=0, status="answered")
        self.assertEqual(self.grade(encode([read])), "unresolved")
        self.assertEqual(self.grade(encode([self.events[-1]])), "unresolved")

    def test_effect_and_span_binding(self):
        for kind in ("guest_created", "observation", "span", "plan", "start"):
            events = copy.deepcopy(self.events)
            items = [e for e in events if e["event"] == kind]
            if kind == "guest_created":
                items[1]["effect"] = items[0]["effect"]
            elif kind == "observation":
                items[-1]["inventory"] = 1
            elif kind == "span":
                items[-1]["span"]["finish_us"] += 1
            elif kind == "plan":
                items[0]["host_publication"] = True
            else:
                items[0]["revision"] = "n/a"
            self.assertEqual(self.grade(encode(events)), "unresolved")


if __name__ == "__main__":
    unittest.main()
