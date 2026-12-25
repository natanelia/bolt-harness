"""Exercise the optional llama binding without installing it or opening a socket."""
import hashlib
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import MagicMock, patch

from check_local import peer


class ModelPeer(unittest.TestCase):
    def backend(self, threads):
        runtime = MagicMock()
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "fake.gguf"
            source.write_bytes(b"synthetic weights")
            with patch.dict(sys.modules, llama_cpp=types.SimpleNamespace(Llama=runtime)):
                digest, decide = peer.llama_backend(source, threads)
            self.assertEqual(digest, hashlib.sha256(source.read_bytes()).hexdigest())
            runtime.assert_called_once_with(model_path=str(source), n_ctx=16384, n_threads=threads,
                                            n_threads_batch=threads, n_gpu_layers=0, use_mmap=True, verbose=False)
        return runtime.return_value, decide

    @staticmethod
    def result(content, finish="stop"):
        return dict(usage=dict(prompt_tokens=87, completion_tokens=19),
                    choices=[dict(finish_reason=finish, message=dict(content=content))])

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
