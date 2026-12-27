"""Replay generated local trials. No installed model, socket or guest is needed."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

import bench_peer as lab
import check_local_stop as stop
from check_peer_grammar import verify as verify_grammar

ROOT = lab.ROOT / "evidence/development/local"


class TrialAudit(unittest.TestCase):
    def test_grammar_audit_allows_only_one_field_moving_first(self):
        grammar = 'action-0 ::= "{" space action-0-a-kv "," space action-0-op-kv "}" space'
        expected = 'action-0 ::= "{" space action-0-op-kv "," space action-0-a-kv "}" space'
        shape = dict(properties=dict(action=dict(anyOf=[{}])))
        def check(after):
            emitted = iter([grammar+"\nend", after])
            return verify_grammar(shape, shape, lambda _: next(emitted))
        self.assertEqual(check(expected+"\nend")["moved"], 1)
        for bad in (expected, grammar+"\nend", expected+"\nnext",
                    expected.replace("op-kv", "b-kv")+"\nend"):
            with self.assertRaises(ValueError):
                check(bad)

    def test_correctness_requires_the_answer_even_when_cited(self):
        _, rows = lab.audit(ROOT/"fixture.jsonl")
        self.assertEqual([lab.exact(r) for r in rows], [False, False, True, True])
        ask, _, fix, _ = rows
        self.assertTrue(ask["cited"])
        self.assertTrue(lab.exact(dict(ask, correct_answer=True)))
        for key in ("cited", "empty_patch"):
            self.assertFalse(lab.exact(dict(ask, correct_answer=True, **{key: False})))
        for key in ("exact_patch", "checks_passed", "checks_total"):
            self.assertFalse(lab.exact(dict(fix, **{key: False})))

    def test_incomplete_or_contaminated_trials_do_not_count(self):
        sample = list(map(json.loads, (ROOT/"fixture.jsonl").read_text().splitlines()))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"trial.jsonl"
            for case in ("omission", "order", "wrong_model", "checkout", "unresolved", "paid", "usage",
                         "calls", "receipt", "guest", "read_only", "green", "duplicate", "clock", "memory",
                         "missing_check", "time", "focus", "stale"):
                data = copy.deepcopy(sample)
                ask, fix = data[1], data[-2]
                if case == "omission":
                    data.pop(2)
                elif case == "order":
                    data[2], data[1] = data[1], data[2]
                elif case == "wrong_model":
                    ask["model"] = "1"*64
                elif case == "checkout":
                    ask["checkout_unchanged"] = False
                elif case == "unresolved":
                    fix["unresolved"] = 1
                elif case == "paid":
                    ask["usage"]["chatgpt_requests"] = 1
                elif case == "usage":
                    ask["usage"]["input_tokens"] = 4
                elif case == "calls":
                    ask["spans"].pop()
                elif case == "receipt":
                    fix["historical_match"] = False
                elif case == "guest":
                    ask["usage"]["guest_attempts"] = 1
                elif case == "read_only":
                    ask["usage"]["edits"] = 1
                elif case == "green":
                    fix["checks_passed"] = 2
                elif case == "duplicate":
                    fix["id"] = ask["id"]
                elif case == "clock":
                    fix["first_eligible_us"] = fix["elapsed_us"]+1
                elif case == "missing_check":
                    fix["spans"].pop()
                elif case == "time":
                    ask["spans"][-1]["us"] = ask["wall_us"] + 1
                elif case == "focus":
                    data[2]["spans"][3]["op"] = "inspect"
                elif case == "stale":
                    fix["candidate"] = "unknown"
                elif case == "memory":
                    ask["peer_kib"]["VmHWM"] = 0
                with self.subTest(case=case), self.assertRaises(ValueError):
                    path.write_text("".join(json.dumps(d)+"\n" for d in data))
                    lab.audit(path)

    def test_prefix_read_counters_and_traffic_replay_even_on_a_provider_failure(self):
        current = ROOT.with_name("adaptive")
        for name in ("control-fixture", "adaptive-1-peer", "guided-1-peer", "lean-peer", "baseline-peer"):
            with self.subTest(name=name):
                h, rows = lab.audit(current/(name+".jsonl"))
                if name == "guided-1-peer":
                    self.assertEqual([lab.exact(row) for row in rows], [False, False, True, True])
                    self.assertEqual(rows[1]["status"], "provider")
                    self.assertIsNone(rows[1]["cache"]["observed_hit_rate"])
                if name == "adaptive-1-peer":
                    self.assertTrue(h["reuse_prefix"])
                    self.assertEqual(rows[-1]["cache"]["covered_cached_tokens"], 1136)

    def test_reject_unearned_hits_missing_bytes_and_mislabeled_coaching(self):
        h, rows = lab.audit(ROOT.with_name("adaptive")/"adaptive-1-peer.jsonl")
        for field, change in (("cache", dict(reporting_turns=True)),
                              ("cache", dict(eligible_hit_rate=1.0)),
                              ("cache", dict(observed_hit_rate=1.0)),
                              ("cache", dict(covered_cached_tokens=1137)),
                              ("transport", dict(response_bytes_observed=None)),
                              ("transport", dict(request_bodies=True)),
                              ("transport", dict(projection_bytes=0)),
                              ("transport", dict(request_body_bytes=0)),
                              ("coaching", dict(shape="invented")),
                              ("coaching", dict(decision=1)),
                              ("coaching", dict(context_bytes=0)),
                              ("coaching", dict(trigger="guided"))):
            row = copy.deepcopy(rows[-1])
            row[field].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                lab.audit_result(h, row)
        for patch in (dict(help_level="minimal"), dict(reuse_prefix=False)):
            with self.assertRaises(ValueError):
                lab.audit_result(dict(h, **patch), rows[-1])

    def test_presentations_must_be_recorded_and_require_real_inference(self):
        rows = list(map(json.loads, (ROOT/"operation-first.jsonl").read_text().splitlines()))
        fixture = list(map(json.loads, (ROOT/"fixture.jsonl").read_text().splitlines()))

        def read(directory, trial, **changes):
            path = Path(directory)/"sample"
            header = dict(trial[0], **changes)
            path.write_text("".join(json.dumps(row)+"\n" for row in [header, *trial[1:]]))
            return lab.audit(path)

        with tempfile.TemporaryDirectory() as tmp:
            setting = dict(schema=lab.SCHEMA, interrupt_eval=False)
            header, _ = read(tmp, rows, **setting, answer_example=True)
            self.assertTrue(header["answer_example"])
            for value in (None, 1, "yes"):
                with self.subTest(example=value), self.assertRaises(ValueError):
                    read(tmp, rows, **setting, answer_example=value)
            with self.assertRaises(ValueError):
                read(tmp, rows, answer_example=True)
            with self.assertRaises(ValueError):
                read(tmp, fixture, **setting, batch_tokens=None, operation_first=False, answer_example=True)

    def test_unmodified_peer_charged_all_blocked_attempts(self):
        header, rows = lab.audit(ROOT/"standard.jsonl")
        self.assertEqual(header["runtime"], "0.3.19")
        self.assertEqual([r["status"] for r in rows], ["blocked", "blocked"])
        self.assertEqual([r["usage"]["local_requests"] for r in rows], [2, 2])
        self.assertFalse(any(lab.exact(r) for r in rows))
        self.assertEqual(sum(r["usage"]["input_tokens"] for r in rows), 3830)
        self.assertEqual(sum(r["usage"]["output_tokens"] for r in rows), 149)

    def test_operation_order_comparison_preserves_first_request_sizes_and_checks(self):
        before, plain = lab.audit(ROOT/"standard.jsonl")
        after, alternate = lab.audit(ROOT/"operation-first.jsonl")
        self.assertTrue(after["operation_first"])
        for key in ("binary", "runtime", "model", "memory_mib", "threads", "fixture"):
            self.assertEqual(before[key], after[key])
        self.assertEqual(lab.batch_size(before, "bolt.peer-trial"), lab.batch_size(after, "bolt.peer-trial"))
        for a, b in zip(plain, reversed(alternate), strict=True):
            for key in ("task", "mode", "base", "checker"):
                self.assertEqual(a[key], b[key])
            original, changed = [next(s for s in r["spans"] if s["op"] == "local") for r in [a, b]]
            self.assertEqual(original["tokens"]["input"], changed["tokens"]["input"])
            self.assertEqual(original["bytes_in"], changed["bytes_in"])
            self.assertEqual(b["usage"]["local_requests"], 1)
        self.assertTrue(lab.exact(alternate[0]))
        self.assertFalse(lab.exact(alternate[1]))

    def test_interruption_trials_preserve_batch_settings_and_limits(self):
        ids = set()
        for batch in (512, 128, 64, 32, 16, 4):
            result = json.loads((ROOT/f"stop-{batch}.json").read_bytes())
            stop.audit(result)
            self.assertEqual(lab.batch_size(result, "bolt.peer-stop"), batch)
            self.assertEqual([r["completed_checkpoints"] for r in result["samples"]], [1, 1, 1])
            mem = result["peer_kib"]
            self.assertTrue(0 < mem["VmRSS"] <= mem["VmHWM"] <= 1024*result["memory_mib"])
            ids.add(tuple(result[k] for k in ("binary", "source", "model", "memory_mib", "threads")))
        self.assertEqual(len(ids), 1)

    def test_legacy_batch_inferred_only_for_the_recorded_peer(self):
        stop_trial = json.loads((ROOT/"stop-512.json").read_bytes())
        self.assertEqual(lab.batch_size(stop_trial, "bolt.peer-stop"), 512)
        with self.assertRaises(ValueError):
            stop.audit(dict(stop_trial, peer="a"*64))
        with self.assertRaises(ValueError):
            stop.audit(dict(stop_trial, batch_tokens=64))
        current = dict(stop_trial, schema="bolt.peer-stop/2", batch_tokens=64)
        stop.audit(current)
        for size in (0, 513, None, True, 1.5):
            with self.subTest(size=size), self.assertRaises(ValueError):
                stop.audit(dict(current, batch_tokens=size))
        fixture = json.loads((ROOT/"fixture-stop.json").read_bytes())
        with self.assertRaises(ValueError):
            stop.audit(dict(fixture, schema="bolt.peer-stop/2", batch_tokens=32))

    def test_real_cpu_abort_clears_every_interrupted_batch_before_the_repair(self):
        result = json.loads((ROOT/"stop-native.json").read_bytes())
        reference = json.loads((ROOT/"stop-512.json").read_bytes())
        stop.audit(result)
        self.assertTrue(result["interrupt_eval"] and result["operation_first"])
        self.assertEqual(result["batch_tokens"], 512)
        for key in ("binary", "model", "source", "memory_mib", "threads"):
            self.assertEqual(result[key], reference[key])
        self.assertEqual([s["native_resets"] for s in result["samples"]], [1, 1, 1])
        after = result["after"]
        self.assertEqual(after["task"], "fix")
        self.assertTrue(lab.exact(after))
        self.assertEqual(after["usage"]["local_requests"], 1)
        with self.assertRaises(ValueError):
            stop.audit(dict(result, interrupt_eval=False))
        for resets in (True, 1.0, 2, -1):
            trial = copy.deepcopy(result)
            trial["samples"][1]["native_resets"] = resets
            with self.subTest(resets=resets), self.assertRaises(ValueError):
                stop.audit(trial)

    def test_respond_to_an_independent_task_after_cancellation(self):
        result = json.loads((ROOT/"fixture-after-fix.json").read_bytes())
        stop.audit(result)
        self.assertFalse(result["interrupt_eval"])
        self.assertTrue(lab.exact(result["after"]))
        self.assertEqual(result["after"]["task"], "fix")
        for key, value in (("interrupt_eval", True), ("operation_first", True), ("batch_tokens", 512)):
            with self.subTest(field=key), self.assertRaises(ValueError):
                stop.audit(dict(result, **{key: value}))
        for change in ("reset", "stale", "unreported", "source", "check"):
            trial = copy.deepcopy(result)
            row = trial["after"]
            if change == "reset":
                trial["samples"][0]["native_resets"] = 1
            if change == "stale":
                row["historical_match"] = False
            if change == "unreported":
                row["usage"]["reported_turns"] = 0
            if change == "source":
                row["checkout_unchanged"] = False
            if change == "check":
                row["checks_passed"] = 1
            with self.subTest(change=change), self.assertRaises(ValueError):
                stop.audit(trial)

    def test_stop_requires_both_sides_and_a_fresh_handshake(self):
        result = json.loads((ROOT/"fixture-stop.json").read_bytes())
        stop.audit(result)
        for key in ("controller_ns", "peer_ns", "signal_after_ns", "completed_checkpoints",
                    "reconnected", "exit", "edits"):
            trial = copy.deepcopy(result)
            trial["samples"][-1][key] = 1 if key == "edits" else 0
            with self.subTest(field=key), self.assertRaises(ValueError):
                stop.audit(trial)


if __name__ == "__main__":
    unittest.main()
