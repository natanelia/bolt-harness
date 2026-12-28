"""No model, process, terminal, network or credential is used in these tests."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import preview11
import prefix as p
import wire as w
from test_peer_prefix import fake_cpu


def example(i):
    access = w.expected_access(w.ACCESS[i//2])
    recent = [dict(op="inspect", result=dict(span="line"))] if i % 2 else []
    state = dict(permissions=access, recent=recent, mode="ask", goal=w.permissions.READ)
    return dict(prompt="Example template\n" + json.dumps(state) + "\n", response_schema={"a": 1, "b": 2},
                cache_scope=("a" if i < p.FORGET else "b") * 32, model=w.MODEL, max_tokens=4096)


def recording():
    recorder = w.Recorder(123, dict(socket="local", memory_mib=4096), b"fake-key", lambda: None)
    for i in range(w.CALLS):
        result = recorder.infer(example(i), lambda: None, recorder.pid, recorder.profile, recorder.key)
        assert result["action"]["op"] == w.coordinates(i)["phase"]
        assert result["input_tokens"] == result["output_tokens"] == 0 and "cached_input_tokens" not in result
    # Synthetic requests exercise the recorder. Replay uses the fixed envelope pin.
    assert len({row["prefix"] for row in recorder.rows}) == 1
    for row in recorder.rows:
        row["prefix"] = p.ENVELOPE
    return recorder


def decoder(*, reuse=3):
    binding = fake_cpu()
    model = p.peer.checked_runtime(binding.Llama)(n_batch=2)
    cursor = {"ids": [0, 1, 2, 3, 4, 5]}
    model.input_ids.__getitem__.side_effect = lambda s: cursor["ids"][s] if s.stop is not None else model.input_ids

    def predict(**kwargs):
        model.calls.append(kwargs)
        i = (len(model.calls)-1) % w.CALLS
        assert kwargs["temperature"] == 0 and kwargs["max_tokens"] == 1
        assert kwargs["messages"] == [dict(role="user", content=example(i)["prompt"])]
        assert kwargs["response_format"]["schema"] == example(i)["response_schema"]
        ids = [1, 2, 3, 4, 5, i + 7]
        start = min(model.n_tokens, reuse)
        model.n_tokens = model.decode_length = start
        model.eval(ids[start:])
        cursor["ids"] = ids
        return dict(choices=[dict(finish_reason="length", message=dict(content="unused-output"))],
                    usage=dict(completion_tokens=1, prompt_tokens=6, total_tokens=7))

    model.create_chat_completion = predict
    return p.peer.PrefixSession(binding, model, w.MODEL, None)


class PermissionRequest(unittest.TestCase):
    def test_ask_permissions(self):
        self.assertEqual(w.expected_access("r"), w.expected_access("y"))
        self.assertTrue(w.expected_access("f")["live"])
        self.assertFalse(w.expected_access("f")["host_commands"])
        self.assertFalse(w.expected_access("s")["private_edits"])
        self.assertEqual(len(set(zip(w.ROUTE, w.ROUTE[1:]))), 16)

    def test_fixed_actions_only(self):
        log = recording()
        p.validate_requests(log.rows)
        self.assertEqual(len(log.rows), 36)
        self.assertEqual(len({row["prefix"] for row in log.rows}), 1)

    def test_reject_privilege_or_identity_change(self):
        def call(index, **fields):
            r = recording()
            r.requests, r.rows = r.requests[:index], r.rows[:index]
            return r.infer(dict(example(index), **fields), lambda: None, r.pid, r.profile, r.key)

        key = w.ACCESS.index("f") * 2
        for index, updates in [
            (key, dict(prompt=example(key)["prompt"].replace('"host_commands": false', '"host_commands": true'))),
            (key, dict(cache_scope="c" * 32)), (p.FORGET, dict(cache_scope="a" * 32)),
            (1, dict(response_schema={"b": 2, "a": 1})), (1, dict(model="c" * 64)),
            (1, dict(prompt="New instructions\n" + example(1)["prompt"])),
            (1, dict(prompt=example(1)["prompt"].replace('"ask"', '"chat"'))),
        ]:
            with self.subTest(index=index, fields=list(updates)), self.assertRaises(ValueError):
                call(index, **updates)

    def test_unexpected_envelope_fails_even_if_stable(self):
        rows = recording().rows
        for row in rows:
            row["prefix"] = "f" * 64
        with self.assertRaises(ValueError):
            p.validate_requests(rows)


class PromptReplay(unittest.TestCase):
    def test_one_token_left_for_evaluation(self):
        self.assertEqual(p.common_tokens([1, 2, 3], [1, 2, 3]), 2)
        self.assertEqual(p.common_tokens([1, 2], [1, 2, 3, 4]), 2)
        self.assertEqual(p.common_tokens([], [1]), 0)

    def test_use_measured_counts_and_clear_afterward(self):
        session, cache = recording(), decoder()
        rows = list(p.evaluate(session, cache))
        result = p.summary(session.rows, rows, True)
        self.assertEqual(result["decoder_calls"], 72)
        self.assertEqual(result["retain"], dict(requests=36, eligible_requests=34, expired=0, hits=34,
                                              input_tokens=216, matched_tokens=170, cached_input_tokens=102,
                                              evaluated=114))
        self.assertEqual(result["breakdown"]["changed"]["hits"], 12)
        self.assertEqual(result["breakdown"]["reselected"]["hits"], 4)
        self.assertEqual(result["breakdown"]["within_task"]["hits"], 18)
        self.assertEqual(rows[w.CALLS + p.FORGET]["cached_input_tokens"], 0)
        self.assertNotIn("unused-output", str(rows))
        self.assertIsNone(cache.current)
        self.assertIsNone(cache.decide)
        self.assertIsNone(cache.model.checkpoint)
        self.assertEqual(cache.model.n_tokens, 0)
        self.assertEqual(sum(cache.model.evals), 216 + 114)

    def test_eligible_without_reuse_is_a_miss(self):
        session = recording()
        rows = list(p.evaluate(session, decoder(reuse=0)))
        result = p.summary(session.rows, rows, True)
        self.assertEqual(result["retain"]["hits"], 0)
        self.assertEqual(result["retain"]["eligible_requests"], 34)
        self.assertEqual(result["retain"]["evaluated"], 216)

    def test_expiry_excludes_request(self):
        session, cache = recording(), decoder()
        original = cache.retain

        def expire_once():
            original()
            if len(cache.model.calls) == w.CALLS + 2:
                cache.expiry = 0

        cache.retain = expire_once
        result = p.summary(session.rows, list(p.evaluate(session, cache)), True)
        self.assertEqual(result["retain"]["expired"], 1)
        self.assertEqual(result["retain"]["hits"], 33)
        self.assertEqual(result["retain"]["eligible_requests"], 33)

    def test_controller_exit_stops_before_decode(self):
        session, cache = recording(), decoder()
        session.poll = lambda: 0
        with self.assertRaises(ValueError):
            list(p.evaluate(session, cache))
        self.assertFalse(cache.model.calls)

    def test_bad_decoder_stop_drops_context(self):
        session, cache = recording(), decoder()
        with patch.object(cache.model, "create_chat_completion", return_value=dict(
                usage=dict(prompt_tokens=10, completion_tokens=2, total_tokens=12))), self.assertRaises(ValueError):
            list(p.evaluate(session, cache))
        self.assertIsNone(cache.current)
        self.assertIsNone(cache.decide)
        self.assertIsNone(cache.model.checkpoint)

    def test_no_overcount_or_cross_scope(self):
        rows = list(p.evaluate(recording(), decoder()))
        for i, change in [(0, dict(cached_input_tokens=1, evaluated=5)), (1, dict(expired=True)),
                          (w.CALLS + p.FORGET, dict(cached_input_tokens=1, evaluated=5)),
                          (-1, dict(expired=True)), (-1, dict(common=4)), (-1, dict(output_tokens=True)),
                          (-1, dict(cached_input_tokens=6, evaluated=0)), (-1, dict(evaluated=4)),
                          (-1, dict(prompt="private"))]:
            bad = deepcopy(rows)
            bad[i].update(change)
            with self.subTest(i=i, change=change), self.assertRaises(ValueError):
                p.validate_evals(bad)


class Proof(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.multiple(p, PEER=preview11.PEER, BINARY=preview11.BINARY,
                                         INPUTS=(*p.INPUTS, preview11.HERE)))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "study.jsonl"
        self.session = recording()
        self.rows = list(p.evaluate(self.session, decoder()))
        self.control = "a" * 64

    def build(self, native=True):
        config = p.config([0, 1], self.control) if native else p.config()
        records = [dict(config=config), *self.session.rows]
        if native:
            records += [dict(setup_ns=123), *self.rows]
        body = b"".join(map(p.encode, records))
        end = dict(summary=p.summary(self.session.rows, self.rows if native else [], native),
                   digest=hashlib.sha256(body).hexdigest())
        return body + p.encode(end)

    def test_replay_requires_no_inference_and_distinguishes_control(self):
        with patch.object(p.peer, "llama_backend", side_effect=AssertionError), \
             patch.object(p, "presentations", side_effect=AssertionError):
            self.path.write_bytes(self.build(False))
            self.assertEqual(p.audit(self.path, scripted=True)["decoder_calls"], 0)
            with self.assertRaises(ValueError):
                p.audit(self.path, control=self.control)
            self.path.write_bytes(self.build())
            self.assertEqual(p.audit(self.path, control=self.control)["decoder_calls"], 72)
            with self.assertRaises(ValueError):
                p.audit(self.path, scripted=True)
            with self.assertRaises(ValueError):
                p.audit(self.path, control="0" * 64)

    def test_missing_duplicate_extra_and_modified_records(self):
        full = self.build()
        self.assertTrue(all(x not in full for x in (b"fake-key", b"unused-output", b"Example template",
                                                   w.permissions.READ.encode(), b"cache_scope")))
        for bad in [full[:-4], full + b"\n", full.replace(b'"common":5', b'"common":6', 1),
                    full.replace(b'"phase":"finish"', b'"phase":"inspect"', 1),
                    full.replace(b'"scopes":2', b'"scopes":2,"scopes":2', 1),
                    full.replace(b'"hits":34', b'"hits":33', 1), b"x" * 8193 + full]:
            self.path.write_bytes(bad)
            with self.assertRaises(ValueError):
                p.audit(self.path)


if __name__ == "__main__":
    unittest.main()
