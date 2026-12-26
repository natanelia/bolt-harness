"""Exercise the optional llama binding without installing it or opening a socket."""
import hashlib
import json
import os
from pathlib import Path
import sys
import socket
import tempfile
import types
import unittest
from unittest.mock import MagicMock, patch

from check_local import peer


class ModelPeer(unittest.TestCase):
    def backend(self, threads, batch_tokens=512, *, op_first=False, native=None, answer_example=False):
        runtime = MagicMock()

        class Model:
            def __init__(self, **kwargs):
                runtime(**kwargs)
                runtime.instance = self
                self.ctx = "cpu"
                self.n_batch = kwargs["n_batch"]
                self.reset = runtime.return_value.reset
                self.create_chat_completion = runtime.return_value.create_chat_completion

            def eval(self, tokens):
                runtime.return_value.eval(tokens)

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "fake.gguf"
            source.write_bytes(b"synthetic weights")
            binding = types.SimpleNamespace() if native is None else native
            binding.Llama = Model
            with patch.dict(sys.modules, llama_cpp=binding):
                digest, decide = peer.llama_backend(source, threads, batch_tokens, op_first=op_first,
                                                    interrupt_eval=native is not None, answer_example=answer_example)
            self.assertEqual(digest, hashlib.sha256(source.read_bytes()).hexdigest())
            runtime.assert_called_once_with(model_path=str(source), n_ctx=16384, n_threads=threads,
                                            n_batch=batch_tokens, n_ubatch=batch_tokens,
                                            n_threads_batch=threads, n_gpu_layers=0, use_mmap=True, verbose=False)
        return runtime.instance, decide

    @staticmethod
    def result(content, finish="stop"):
        return dict(usage=dict(prompt_tokens=87, completion_tokens=19),
                    choices=[dict(finish_reason=finish, message=dict(content=content))])

    def test_operation_first_grammar_preserves_every_field_and_prompt(self):
        variants = []
        for name, extra in (("change", "edits"), ("finish", "answer"), ("inspect", "path"),
                            ("run", "name"), ("discover", "name")):
            props = {extra: {"type": "string"}, "op": {"type": "string", "enum": [name]}}
            variants.append(dict(properties=props, required=list(props), additionalProperties=False))
        schema = dict(properties=dict(action=dict(anyOf=variants)), required=["action"])
        original = json.dumps(schema)
        for opted_in in (False, True):
            model, decide = self.backend(1, op_first=opted_in)
            model.create_chat_completion.return_value = self.result('{"action":{"op":"run","name":"required"}}')
            decide(dict(prompt="same exact input", response_schema=schema, max_tokens=4096))
            args = model.create_chat_completion.call_args.kwargs
            self.assertEqual(args["messages"][0]["content"], "same exact input")
            generated = args["response_format"]["schema"]
            self.assertEqual(schema, generated)
            self.assertEqual(json.dumps(schema), original)
            for variant in generated["properties"]["action"]["anyOf"]:
                self.assertEqual(next(iter(variant["properties"])) == "op", opted_in)
        variants[0]["required"].remove("op")
        with self.assertRaises(ValueError):
            peer.operation_first(schema)

    @staticmethod
    def binding():
        module = MagicMock()
        module.__version__ = "0.3.19"
        module.ggml_abort_callback.side_effect = lambda callback: callback
        module.llama_get_memory.return_value = "kv"
        return module

    def test_answer_example_is_opt_in_and_preserves_the_exact_state(self):
        state = dict(mode="ask", recent=[dict(result=dict(span="s4", text="data\u2028data"))])
        data = json.dumps(state, ensure_ascii=False)
        policy = "first\nsecond\n"
        orig = policy + data + "\n"
        self.assertEqual(peer.prompt_state(orig), (len(policy), state))
        self.assertEqual(peer.prompt_state(orig.rstrip("\n")), (len(policy), state))
        self.assertEqual(peer.decide_fixture(dict(prompt=orig))["action"]["refs"], ["s4"])
        for enabled in (True, False):
            model, decide = self.backend(2, answer_example=enabled)
            model.create_chat_completion.return_value = self.result('{"action":{"op":"finish"}}')
            request = dict(prompt=orig, response_schema={}, max_tokens=96)
            decide(request)
            message, = model.create_chat_completion.call_args.kwargs["messages"]
            self.assertEqual(message["content"], policy + (peer.ANSWER_EXAMPLE + "\n" if enabled else "") + data + "\n")
            self.assertEqual(request["prompt"], orig)
        self.assertEqual(peer.with_answer_example(policy + data), policy + peer.ANSWER_EXAMPLE + "\n" + data)
        room = 65536 - len((peer.ANSWER_EXAMPLE + "\n" + orig).encode())
        self.assertEqual(len(peer.with_answer_example("x"*room + orig).encode()), 65536)
        for ignored in ("x"*(room+1) + orig, policy + json.dumps(dict(state, mode="fix")), policy + json.dumps(dict(state, recent=[])),
                        "文"*21800 + orig, "legacy"):
            self.assertEqual(peer.with_answer_example(ignored), ignored)
        with self.assertRaises(ValueError):
            peer.with_answer_example(policy + '{"mode":"ask","mode":"fix","recent":[1]}')

    def test_native_abort_is_scoped_and_clears_interrupted_state(self):
        binding = self.binding()
        model, decide = self.backend(2, native=binding)
        request = dict(prompt="sample", response_schema={}, max_tokens=32)
        hook = model.bolt_abort_hook
        binding.llama_set_abort_callback.assert_called_once_with(model.ctx, hook, None)
        seen = []

        def inside(**_kwargs):
            self.assertTrue(hook(None))
            self.assertTrue(hook(None))
            raise RuntimeError("aborted")

        def disconnected():
            seen.append("before")
            raise EOFError

        model.create_chat_completion.side_effect = inside
        with self.assertRaises(EOFError):
            decide(request, disconnected)
        self.assertIsNone(model.checkpoint)
        self.assertFalse(hook(None))
        self.assertEqual(seen, ["before"])
        binding.llama_synchronize.assert_called_once_with(model.ctx)
        binding.llama_memory_clear.assert_called_once_with("kv", True)
        self.assertEqual(model.reset.call_count, 2)

        def resumed(**_kwargs):
            self.assertFalse(hook(None))
            return self.result('{"action":{"op":"discover","name":"tools"}}')

        model.create_chat_completion.side_effect = resumed
        reply = decide(request, lambda: seen.append("after"))
        self.assertEqual(reply["action"]["op"], "discover")
        self.assertEqual(seen, ["before", "after"])
        self.assertFalse(hook(None))
        binding.llama_memory_clear.assert_called_once()

    def test_native_reset_failure_stops_even_when_the_backend_returns_text(self):
        for missing in (True, False):
            binding = self.binding()
            if missing:
                binding.llama_get_memory.return_value = None
            else:
                binding.llama_memory_clear.side_effect = RuntimeError("secret")
            model, decide = self.backend(2, native=binding)

            def returns_anyway(**_kwargs):
                self.assertTrue(model.bolt_abort_hook(None))
                return self.result('{"action":{"op":"run","name":"required"}}')

            model.create_chat_completion.side_effect = returns_anyway
            with self.assertRaises(SystemExit) as ex:
                decide(dict(prompt="sample", response_schema={}, max_tokens=32),
                       MagicMock(side_effect=OSError("socket closed")))
            self.assertNotIn("secret", str(ex.exception))
            self.assertIsNone(model.checkpoint)
            self.assertTrue(model.bolt_abort_hook(None))

    def test_unsupported_callback_is_not_silently_ignored(self):
        binding = self.binding()
        binding.__version__ = "unknown"
        with self.assertRaises(SystemExit):
            self.backend(1, native=binding)
        binding.llama_set_abort_callback.assert_not_called()

    def test_checkpoint_cadence_preserves_prompt_tokens(self):
        for batch in (1, 16, 64, 512):
            model, _ = self.backend(2, batch)
            with self.subTest(batch=batch):
                tokens = list(range(1061))
                seen, checkpoints = [], []
                model.checkpoint = lambda: checkpoints.append(len(seen))
                with patch.object(type(model).__bases__[0], "eval",
                                  lambda _self, piece: seen.extend(piece)):
                    model.eval(tokens)
                self.assertEqual(tokens, seen)
                self.assertEqual(checkpoints, list(range(0, len(tokens), batch)) + [len(tokens)])

    def test_both_compute_phases_obey_the_same_request(self):
        for threads in (1, 2, 16):
            model, decide = self.backend(threads)
            model.create_chat_completion.return_value = self.result('{"action":{"op":"discover","name":"checks"}}')
            for prompt in ("first", "second"):
                proposal = decide(dict(prompt=prompt, response_schema={"type": "object"}, max_tokens=4096))
                self.assertEqual(proposal, dict(input_tokens=87, output_tokens=19,
                                                action=dict(op="discover", name="checks")))
                args = model.create_chat_completion.call_args.kwargs
                self.assertEqual(args["messages"], [{"role":"user", "content":prompt}])
                self.assertEqual(args["max_tokens"], 4096)
                self.assertEqual(args["response_format"]["schema"], {"type": "object"})
            self.assertEqual(model.reset.call_count, 2)

    def test_abandon_prompt_at_a_batch_boundary_and_release_the_connection(self):
        model, decide = self.backend(2, batch_tokens=3)
        req = dict(prompt="sample", response_schema={}, max_tokens=32)
        seen = []
        failed = False

        def observe(_self, tokens):
            seen.append(tokens)
            if not failed:
                client.close()

        base = type(model).__bases__[0]

        def generate(**_kwargs):
            model.eval(list(range(7)))
            model.eval([42])
            return self.result('{"action":{"op":"discover","name":"checks"}}')

        model.create_chat_completion.side_effect = generate
        with patch.object(base, "eval", observe):
            server, client = socket.socketpair()
            with server, client:
                with self.assertRaises(EOFError):
                    decide(req, peer.connection_check(server))
            self.assertEqual(seen, [[0, 1, 2]])
            self.assertIsNone(model.checkpoint)
            failed = True
            server, client = socket.socketpair()
            with server, client:
                seen.clear()
                self.assertEqual(decide(req, peer.connection_check(server))["output_tokens"], 19)
                self.assertEqual(seen, [[0, 1, 2], [3, 4, 5], [6], [42]])
                self.assertIsNone(model.checkpoint)

    def test_unexpected_bytes_also_stop_inference(self):
        read, write = os.pipe()
        with os.fdopen(read, "rb") as server, os.fdopen(write, "wb", buffering=0) as client:
            check = peer.connection_check(server)
            check()
            client.write(b"x")
            with self.assertRaises(EOFError):
                check()

    def test_incomplete_or_ambiguous_model_proposals_never_cross_the_socket(self):
        model, decide = self.backend(1)
        for text, finish in [('{"action":{}}', "length"), ('{"action":{},"action":{}}', "stop"),
                             ('{"action":{"nested":[{"k":1,"k":2}]}}', "stop"),
                             ('{"action":{},"ignored":0}', "stop"), ('{"action":{"op":NaN}}', "stop"),
                             ('{"action":[]}', "stop"), ('[]', "stop"), ('{"action":', "stop"),
                             ('{"action":{"op":"'+"a"*65536+'"}}', "stop")]:
            with self.subTest(finish=finish, bytes=len(text)):
                model.create_chat_completion.return_value = self.result(text, finish)
                with self.assertRaises(ValueError):
                    decide(dict(prompt="sample", response_schema={}, max_tokens=32))


if __name__ == "__main__":
    unittest.main()
