#!/usr/bin/env python3
"""Offline controls. No PTY, executable, socket, model or user state is needed."""
import copy
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run
import protocol as p


class Protocol(unittest.TestCase):
    def test_cache_scope_and_static_schema(self):
        witness = p.Witness(None, None, None, None, None)
        request = dict(cache_scope="1"*32, model=p.peer.FIXTURE, max_tokens=4096,
                       prompt='Fixed\n{"batch":1}\n', response_schema={"answer": "string"})
        self.assertEqual(witness.envelope(request), {"batch": 1})
        self.assertEqual(witness.envelope(dict(request, prompt='Fixed\n{"batch":2}\n')), {"batch": 2})
        for change in (dict(cache_scope="2"*32), dict(response_schema={}), dict(prompt="Other\n{}"),
                       dict(prompt="Fixed\n"+request["cache_scope"]), dict(max_tokens=2)):
            with self.assertRaises(ValueError):
                witness.envelope(dict(request, **change))

    def test_narrowing_discards_all_private_hints(self):
        minimal = dict(goal=p.goal(3, "narrow"), mode="ask", files=[], recent=[],
                       permissions=dict(live=False, project_edits=False, host_commands=False))
        p.policy(minimal, Path("."), 3, "narrow", 0)
        for marker in ("../other/rate.py", "folder1", p.answer(1, "edit"), p.answer(3, "follow"),
                       p.goal(2, "follow"), *p.draft(2), "RATE = 40"):
            with self.assertRaises(ValueError):
                p.policy(dict(minimal, conversation={"previous": [marker]}), Path("."), 3, "narrow", 0)
        with self.assertRaises(ValueError):
            p.policy(dict(minimal, files=[{"editable": True}]), Path("."), 3, "narrow", 0)

    def test_regrant_starts_empty(self):
        ctx = dict(goal=p.goal(4, "return"), mode="ask", files=[], recent=[], project="project",
                   permissions=dict(live=True, sandboxed=True, project_edits=False,
                                    host_commands=False, private_edits=False))
        p.policy(ctx, Path("."), 4, "return", 0)
        with self.assertRaises(ValueError):
            p.policy(dict(ctx, files=[{"private": True}]), Path("."), 4, "return", 0)
        with self.assertRaises(ValueError):
            p.policy(dict(ctx, previous=p.answer(1, "follow")), Path("."), 4, "return", 0)

    def test_private_follow_up_requires_both_new_values(self):
        ctx = {"recent": [dict(result=dict(copy=name, span=str(j), text=value, editable=False))
                          for j, (name, value) in enumerate(zip(p.COPIES, p.draft(10), strict=True))]}
        self.assertEqual(p.decision(ctx, 10, "follow", 2)["refs"], ["0", "1"])
        with self.assertRaises(ValueError):
            p.decision(ctx, 11, "follow", 2)
        ctx["recent"][1]["result"]["text"] = p.ORIGINAL[1]
        with self.assertRaises(ValueError):
            p.decision(ctx, 10, "follow", 2)

    def test_missing_report_is_unknown(self):
        witness = SimpleNamespace(prompt_bytes=120, request_bytes=600, response_bytes=0)
        ledger = dict(decisions=1, local_requests=1, reported_turns=0, edits=0, checks=0, guest_attempts=0,
                      codex_invocations=0, chatgpt_requests=0, api_key_calls=0, invalid_actions=0,
                      repeated_reads=0, billed_microusd=None, input_tokens=None, output_tokens=None,
                      cached_input_tokens=None, new_input_tokens=None,
                      token_coverage=dict(attempts=1, reported=0, complete=False, cache_reports=0,
                                          reasoning_reports=0, effective_cached_share=None,
                                          eligible_hit_rate=None, source="local peer", scope="reported turns only"),
                      cache=dict(reporting_turns=0, coverage=0.0, positive_reads=None, covered_input_tokens=None,
                                 covered_cached_tokens=None, observed_share=None, eligible_hit_rate=None,
                                 observed_hit_rate=None),
                      transport=dict(request_bodies=1, projection_bytes=120, request_body_bytes=600,
                                     response_bytes_observed=None,
                                     scope="serialized bodies on measured attempts, excludes headers and framing"))
        p.usage(ledger, "stop", 9, witness)
        for key in ("input_tokens", "output_tokens", "cached_input_tokens", "new_input_tokens"):
            with self.assertRaises(ValueError):
                p.usage(dict(ledger, **{key: 0}), "stop", 9, witness)
        for change in (dict(api_key_calls=1), dict(guest_attempts=1), dict(reported_turns=1),
                       dict(cache=dict(ledger["cache"], eligible_hit_rate=1.0)),
                       dict(transport=dict(ledger["transport"], request_body_bytes=601))):
            with self.assertRaises(ValueError):
                p.usage(dict(ledger, **change), "stop", 9, witness)

    def test_audit_accepts_only_ordered_complete_pages(self):
        tasks = list(map(str, range(1, 14)))
        common = dict(schema="bolt.session/1", session="fixture", turns=13, latest="13",
                      recorded="cancelled", current=False, context_restored=False,
                      grants_restored=0, effects_replayed=0)
        first = dict(common, entries=[dict(task=str(i), turn=i) for i in range(1, 13)],
                     through=12, more=True, replay="all", journals_checked=13)
        last = dict(common, entries=[dict(task="13", turn=13)], through=13, more=False,
                    replay="latest", journals_checked=1)
        run.verify_page(first, "fixture", tasks, 0)
        run.verify_page(last, "fixture", tasks, 12)
        for change in (dict(more=False), dict(entries=first["entries"][::-1]),
                       dict(journals_checked=12), dict(effects_replayed=1), dict(grants_restored=1)):
            with self.assertRaises(ValueError):
                run.verify_page(dict(first, **change), "fixture", tasks, 0)
        with self.assertRaises(ValueError):
            run.verify_page(dict(last, entries=[]), "fixture", tasks, 12)

    def test_rendering(self):
        self.assertEqual(p.footer(4), "4 requests · 225 cached · 56% cached")
        self.assertEqual(p.footer(1260), "1260 requests · 94.4k cached · 74% cached")


class Capture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sample = dict.fromkeys(run.FIELDS, 512)
        host = dict(machine="x86_64", cpu=4, nice=10, mem_kib=1024, processor="test",
                    linux="6.1.0", python="3.12")
        ambient = dict.fromkeys(run.AMBIENT, 0) | dict.fromkeys(run.PRESSURE)
        count = p.WARM+p.MEASURE
        header = dict(run.identity(), initial=sample, host=host, cycles=count, start=ambient)
        finish = dict(checked=4*count+1, dispatches=count*p.PER_CYCLE+1, end=ambient, sample=sample,
                      envelope=p.ENVELOPE, control=dict(stop_to_eof_ns=10, stop_to_editor_ns=20))
        rows = [dict(cycle=i, intervals={name: dict.fromkeys(run.INTERVAL, i) for name in p.PHASES},
                     receipts=i*4, dispatches=i*p.PER_CYCLE, warm=i <= p.WARM, sample=sample)
                for i in range(1, count+1)]
        cls.data = [header, *rows, finish]
        cls.summary = run.summarize(cls.data)

    def test_nearest_rank_omits_first_five(self):
        totals = self.summary["intervals"]["four_turn_sum"]["wall_ns"]
        self.assertEqual(totals, dict(n=100, minimum=24, maximum=420, p50=220, p95=400))

    def test_reject_changed_claims(self):
        for index, field, change in ((0, "binary", "0"*64), (1, "receipts", 3),
                                     (6, "warm", True), (103, "dispatches", 0),
                                     (-1, "checked", 420), (-1, "envelope", "1"*64),
                                     (-1, "raw_private_context", "no")):
            data = copy.deepcopy(self.data)
            data[index][field] = change
            with self.assertRaises(ValueError):
                run.summarize(data)

    def test_sealed_record_and_partial_writes(self):
        lines = [p.encode(row)+b"\n" for row in [*self.data, self.summary]]
        valid = b"".join(lines)
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            file = Path(tmp)/"sample"
            file.write_bytes(valid)
            self.assertEqual(run.replay(file), self.summary)
            for invalid in (valid[:-1], valid+b"\n", b"".join(lines[1:]),
                            b'{"n":1,"n":1}\n', b" "*9000,
                            valid.replace(b'"wall_ns":52', b'"wall_ns":54', 1)):
                file.write_bytes(invalid)
                with self.assertRaises(ValueError):
                    run.replay(file)


if __name__ == "__main__":
    unittest.main()
