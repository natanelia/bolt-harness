"""Scoped KV tests with a deterministic fake of the pinned decoder, no weights."""
import contextlib
import hmac
import io
import json
import os
from pathlib import Path
import secrets
import socket
import struct
import sys
import tempfile
import types
import unittest
from unittest.mock import MagicMock, call, patch

from check_local import peer


def fake_cpu():
    """Simulate decoded positions separately from the binding's token cursor."""
    native = types.SimpleNamespace(__version__="0.3.19")
    native._utils = types.SimpleNamespace(suppress_stdout_stderr=lambda disable: contextlib.nullcontext())
    native.llama_supports_gpu_offload = lambda: False
    native.llama_model_has_encoder = native.llama_model_is_recurrent = lambda _: False
    native.llama_model_is_hybrid = lambda _: False
    native.llama_model_has_decoder = lambda _: True
    native.llama_model_n_swa = lambda _: 0
    native.llama_get_memory = lambda model: model
    native.llama_synchronize = lambda _: None
    native.llama_memory_seq_pos_min = lambda model, _: 0 if model.decode_length else -1
    native.llama_memory_seq_pos_max = lambda model, _: model.decode_length - 1

    def clear(model, wipe):
        assert wipe
        model.decode_length = 0
        model.clears += 1

    def trim(model, sequence, start, end):
        assert sequence == 0 and end == -1
        model.decode_length = min(start, model.decode_length)
        return True

    native.llama_memory_clear = clear
    native.llama_memory_seq_rm = trim

    class Model:
        draft_model = cache = None

        def __init__(self, n_batch, **_kwargs):
            self.ctx = self.model = self
            self.n_batch = n_batch
            self.n_tokens = self.decode_length = self.clears = 0
            self.input_ids = MagicMock()
            self.calls = []
            self.evals = []
            self.reuse = 4
            self.on_chunk = lambda: None
            self.usage = {}
            self.skip_prefill = False
            self.body = '{"action":{"op":"finish"}}'

        def reset(self):
            self.n_tokens = 0

        def eval(self, tokens):
            self.evals.append(len(tokens))
            self.n_tokens += len(tokens)
            self.decode_length = self.n_tokens
            self.on_chunk()

        def create_chat_completion(self, **kwargs):
            self.calls.append(kwargs)
            # An eight-token prompt. Force the native prefix to be shorter
            # than an apparent match to expose string-based accounting.
            start = min(self.n_tokens, self.reuse)
            self.n_tokens = self.decode_length = start
            if not self.skip_prefill:
                self.eval(list(range(start, 8)))
                self.eval([123])
            return dict(usage={"prompt_tokens": 8, "completion_tokens": 2, **self.usage},
                        choices=[dict(finish_reason="stop", message=dict(content=self.body))])

    native.Llama = Model
    return native


def load_backend(binding, **options):
    with tempfile.TemporaryDirectory() as temp, patch.dict(sys.modules, llama_cpp=binding):
        source = Path(temp) / "synthetic.gguf"
        source.write_bytes(b"synthetic model")
        return peer.llama_backend(source, 1, 3, reuse_prefix=True, **options)


class PrefixOptions(unittest.TestCase):
    def test_fixture_cannot_claim_native_reuse(self):
        with patch.object(sys, "argv", ["peer.py", "unused", "--fixture", "--memory-mib", "128",
                                        "--reuse-prefix"]), contextlib.redirect_stderr(io.StringIO()) as err:
            with self.assertRaises(SystemExit):
                peer.main()
        self.assertIn("--reuse-prefix requires --gguf", err.getvalue())

    def test_unsupported_platform_is_explicit(self):
        with patch.object(sys, "platform", "darwin"), self.assertRaisesRegex(SystemExit, "Linux"):
            load_backend(fake_cpu())


@unittest.skipUnless(sys.platform.startswith("linux"), "needs Linux SO_PEERCRED")
class PrefixPeer(unittest.TestCase):
    def setUp(self):
        self.binding = fake_cpu()
        self.identity, self.cache = load_backend(self.binding)
        self.model = self.cache.model
        self.key = secrets.token_bytes(32)
        self.profile = dict(schema="bolt.local/1", socket="/synthetic/profile", memory_mib=1024,
                            model_sha256=self.identity, reuse_prefix=True)
        self.request = dict(model=self.identity, cache_scope=secrets.token_hex(16), max_tokens=4096,
                            response_schema={"type": "object", "properties": {}}, prompt="synthetic prompt")

    def send(self, *, request=None, corrupt=False, profile=None, server_wrapper=None):
        profile = self.profile if profile is None else profile
        frame = json.dumps(self.request if request is None else request).encode()
        salt, nonce = secrets.token_bytes(32), secrets.token_bytes(32)
        pair = salt + nonce
        auth = hmac.digest(self.key, peer.REQUEST + pair + frame, "sha256")
        # Keep the protocol test offline. The pipe provides a real pollable
        # connection for cancellation while BytesIO simulates framed I/O.
        incoming = io.BytesIO(salt + struct.pack(">I", len(frame)) + (bytes(32) if corrupt else auth) + frame)
        outgoing = io.BytesIO()
        read, write = os.pipe()
        with os.fdopen(read, "rb") as monitor, os.fdopen(write, "wb") as self.client:
            server = MagicMock()
            server.getsockopt.return_value = struct.pack("3i", os.getpid(), os.geteuid(), 0)
            server.fileno.return_value = monitor.fileno()
            server.recv.side_effect = incoming.read
            server.sendall.side_effect = outgoing.write
            conn = server if server_wrapper is None else server_wrapper(server)
            with patch.object(peer.secrets, "token_bytes", return_value=nonce):
                peer.handle(conn, profile, self.key, self.cache)
        wire = outgoing.getvalue()
        binding = self.identity.encode() + struct.pack(">Q", profile["memory_mib"])
        self.assertEqual(wire[:64], nonce + hmac.digest(self.key, peer.HELLO + pair + binding, "sha256"))
        if len(wire) == 64:
            return None
        body = wire[100:]
        self.assertEqual(wire[64:68], struct.pack(">I", len(body)))
        self.assertEqual(wire[68:100], hmac.digest(self.key, peer.RESPONSE + pair + body, "sha256"))
        result = json.loads(body)
        self.assertEqual(set(result), {"action", "input_tokens", "output_tokens", "cached_input_tokens"})
        self.assertEqual((result["input_tokens"], result["output_tokens"]), (8, 2))
        self.assertIs(type(result["cached_input_tokens"]), int)
        return result["cached_input_tokens"]

    def assert_cold(self):
        self.assertIsNone(self.cache.remaining())
        self.assertTrue(self.cache.current is None)
        self.assertIsNone(self.model.checkpoint)
        self.assertIsNone(self.model.prefill)
        self.assertEqual((self.model.n_tokens, self.model.decode_length), (0, 0))

    def test_exact_native_count_cold_partial_and_fallback(self):
        self.assertEqual(self.send(), 0)
        self.assertEqual(self.model.evals, [3, 3, 2, 1])
        self.assertEqual(self.model.decode_length, 8)
        self.assertEqual(self.send(), 4)
        self.assertEqual(self.model.evals[-3:], [3, 1, 1])
        self.model.reuse = 0
        self.assertEqual(self.send(), 0)
        for call in self.model.calls:
            self.assertEqual(call, dict(messages=[dict(role="user", content=self.request["prompt"])],
                                        response_format=dict(type="json_object", schema=self.request["response_schema"]),
                                        max_tokens=4096, temperature=0))
        self.assertIsNone(self.model.prefill)
        self.assertEqual(self.model.clears, 0)

    def test_only_one_slot_across_scopes_schema_and_profiles(self):
        self.assertEqual(self.send(), 0)
        for change in (dict(cache_scope=secrets.token_hex(16)), dict(response_schema={}),
                       dict(response_schema={"properties": {}, "type": "object"})):
            with self.subTest(field=next(iter(change))):
                self.assertEqual(self.send(request=dict(self.request, **change)), 0)
                self.assertEqual(self.send(), 0)
        for change in (dict(socket="/another/profile"), dict(memory_mib=2048)):
            self.assertEqual(self.send(profile=dict(self.profile, **change)), 0)
            self.assertEqual(self.send(), 0)
        with patch.object(os, "getpid", return_value=os.getpid() + 1):
            self.assertEqual(self.send(), 0)
        self.assertEqual(self.send(), 0)

        def different_pid(conn):
            wrapped = MagicMock(wraps=conn)
            wrapped.getsockopt.return_value = struct.pack("3i", os.getpid() + 1, os.geteuid(), 0)
            return wrapped

        self.assertEqual(self.send(server_wrapper=different_pid), 0)
        self.assertEqual(self.send(), 0)
        self.key = secrets.token_bytes(32)
        self.assertEqual(self.send(), 0)
        self.assertEqual(self.model.clears, 15)
        self.model.input_ids.fill.assert_called_with(0)

    def test_idle_expiry_and_handshake_deadline(self):
        with patch.object(peer.time, "clock_gettime", return_value=10) as clock:
            self.assertEqual(self.send(), 0)
            self.assertEqual(self.cache.remaining(), 30)
            clock.return_value = 39.5
            self.assertEqual(self.cache.remaining(), .5)
            clock.return_value = 40
            self.assertEqual(self.send(), 0)
            self.assertEqual(self.model.clears, 1)
            clock.return_value = 71
            self.assert_cold()

    def test_serve_advertises_only_opted_in_profiles_and_expires_without_traffic(self):
        with patch.object(peer.time, "clock_gettime", return_value=1):
            self.assertEqual(self.send(), 0)
            for backend in (self.cache, peer.decide_fixture):
                enabled = backend is self.cache
                with (tempfile.TemporaryDirectory() as tmp, patch.object(os, "umask"),
                      patch.object(socket, "socket") as factory, contextlib.redirect_stdout(io.StringIO())):
                    listener = factory.return_value.__enter__.return_value
                    listener.accept.side_effect = [socket.timeout(), StopIteration()] if enabled else [StopIteration()]
                    directory = Path(tmp) / "peer"
                    with self.assertRaises(StopIteration):
                        peer.serve(directory, 1024, self.identity, backend, self.key)
                    profile = json.loads((directory / "profile.json").read_bytes())
                    expected = dict(schema="bolt.local/1", memory_mib=1024, socket=str(directory / "peer.sock"),
                                    model_sha256=self.identity)
                    if enabled:
                        expected["reuse_prefix"] = True
                        self.assertEqual(listener.settimeout.call_args_list, [call(30), call(None)])
                        self.assert_cold()
                    else:
                        listener.settimeout.assert_not_called()
                    self.assertEqual(profile, expected)

    def test_slow_frame_cannot_keep_an_expiring_prefix_alive(self):
        with patch.object(peer.time, "clock_gettime", return_value=1) as clock:
            self.assertEqual(self.send(), 0)
            clock.return_value = 29
            with patch.object(peer.select, "select", return_value=([], [], [])) as wait:
                self.assertEqual(self.send(), 0)
                self.assertEqual(wait.call_args.args[-1], 2)
        self.assertEqual(self.model.clears, 1)

    def test_native_interrupt_invalidates_the_prefix_once(self):
        self.binding.ggml_abort_callback = lambda callback: callback
        self.binding.llama_set_abort_callback = lambda *_: None
        _, self.cache = load_backend(self.binding, interrupt_eval=True)
        self.model = self.cache.model
        self.assertEqual(self.send(), 0)

        def abort():
            self.client.close()
            self.assertTrue(self.model.bolt_abort_hook(None))
            raise RuntimeError("interrupted")

        self.model.on_chunk = abort
        with self.assertRaises(EOFError):
            self.send()
        self.assert_cold()
        self.assertEqual(self.model.clears, 1)
        self.assertFalse(self.model.bolt_abort_hook(None))
        self.model.on_chunk = lambda: None
        self.assertEqual(self.send(), 0)

    def test_bad_auth_disagreement_and_unknown_inputs_clear_before_inference(self):
        self.assertEqual(self.send(), 0)
        self.assertIsNone(self.send(corrupt=True))
        self.assert_cold()
        for change in (dict(model="0" * 64), dict(max_tokens=4086)):
            self.assertIsNone(self.send(request=dict(self.request, **change)))
        self.assertIsNone(self.send(profile=dict(self.profile, reuse_prefix=False)))
        for change in (dict(max_tokens=4096.0), dict(prompt=None), dict(response_schema=[]),
                       dict(unknown=True)):
            with self.assertRaises(ValueError):
                self.send(request=dict(self.request, **change))
        self.assertEqual(len(self.model.calls), 1)
        self.assert_cold()

    def test_scope_required_and_strict(self):
        invalid = [None, False, 1, [], {}, "", "a" * 31, "0" * 33, "A" * 32, "g" * 32, "１" * 32]
        for scope in invalid:
            self.assertEqual(self.send(), 0)
            with self.assertRaises(ValueError):
                self.send(request=dict(self.request, cache_scope=scope))
            self.assert_cold()
        missing = self.request.copy()
        del missing["cache_scope"]
        with self.assertRaises(ValueError):
            self.send(request=missing)
        self.assertEqual(len(self.model.calls), len(invalid))

    def test_disconnect_during_decode_and_during_delivery_clears(self):
        self.assertEqual(self.send(), 0)
        self.model.on_chunk = lambda: self.client.close()
        with self.assertRaises(EOFError):
            self.send()
        self.assert_cold()
        self.model.on_chunk = lambda: None

        def lost_reply(conn):
            wrapped = MagicMock(wraps=conn)
            wrapped.sendall.side_effect = [None, BrokenPipeError()]
            return wrapped

        with self.assertRaises(BrokenPipeError):
            self.send(server_wrapper=lost_reply)
        self.assert_cold()
        self.assertEqual(self.send(), 0)

    def test_inconsistent_usage_or_missing_eval_is_never_reported(self):
        for usage in (dict(prompt_tokens=7), dict(prompt_tokens=8.0), dict(completion_tokens=True),
                      dict(completion_tokens=4097), dict(completion_tokens=0), dict(total_tokens=9),
                      dict(total_tokens=10.0)):
            self.model.usage = usage
            with self.assertRaises(ValueError):
                self.send()
            self.assert_cold()
        self.model.usage = {}
        self.model.skip_prefill = True
        with self.assertRaises(ValueError):
            self.send()
        self.assert_cold()

    def test_malformed_output_and_native_faults_invalidate_prior_context(self):
        self.assertEqual(self.send(), 0)
        self.model.body = "invalid"
        with self.assertRaises(ValueError):
            self.send()
        self.assert_cold()
        self.model.body = '{"action":{}}'
        self.assertEqual(self.send(), 0)
        self.model.decode_length = 3
        with self.assertRaises(ValueError):
            self.send()
        self.assert_cold()
        self.binding.llama_memory_seq_rm = lambda *_: False
        with self.assertRaises(ValueError):
            self.send()
        self.assert_cold()

    def test_native_clear_failure_stops_without_reporting_raw_diagnostics(self):
        self.send()
        self.binding.llama_memory_clear = MagicMock(side_effect=RuntimeError("private"))
        with self.assertRaises(SystemExit) as err:
            self.send(corrupt=True)
        self.assertNotIn("private", str(err.exception))

    def test_unsupported_backend_fails_at_startup(self):
        for attr, value in (("__version__", "0.3.20"), ("llama_memory_seq_rm", None),
                            ("llama_memory_seq_pos_min", None), ("llama_model_n_swa", lambda _: 512),
                            ("llama_model_is_recurrent", lambda _: True),
                            ("llama_model_is_hybrid", lambda _: True),
                            ("llama_supports_gpu_offload", lambda: True)):
            with self.subTest(attr=attr), patch.object(self.binding, attr, value), self.assertRaises(SystemExit):
                load_backend(self.binding)


if __name__ == "__main__":
    unittest.main()
