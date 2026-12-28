"""Exercise loader pins, the handoff, mutation and cancellation without a model or interpreter subprocess."""
import hashlib
import importlib.util
import os
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variant import build


def fetch(path):
    spec = importlib.util.spec_from_file_location("trial_"+path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Parameters:
    use_extra_bufts = True
    use_mmap = True


class Loader(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="bolt-activate-", dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.temp = Path(tmp.name)
        self.init = 0
        self.closed = 0
        self.callback = lambda: None
        self.event = 0
        self.check = lambda: None
        self.extra = None
        self.file = self.temp/"model"
        self.data = b"GGUF"+b"R"*(9*1024*1024)
        self.file.write_bytes(self.data)
        self.model = hashlib.sha256(self.data).hexdigest()
        self.fd = os.open(self.file, os.O_RDONLY)
        self.addCleanup(os.close, self.fd)
        self.original = Path(f"/proc/self/fd/{self.fd}")
        os.lseek(self.fd, 7, os.SEEK_SET)
        holder = self

        class Fake:
            def __init__(self, model_path, **options):
                holder.init += 1
                self.model_params = Parameters()
                holder.extra = self.model_params.use_extra_bufts
                holder.observed = Path(model_path).read_bytes()
                holder.callback()

            def close(self):
                holder.closed += 1

        self.lib = SimpleNamespace(__version__="0.3.19", llama_supports_gpu_offload=lambda: False,
                                   llama_model_params=Parameters, llama_model_default_params=Parameters,
                                   Llama=Fake)
        self.prepare("single")

    def prepare(self, choice):
        folder = build(self.temp/choice, choice)
        self.peer = fetch(folder/"peer.py")
        self.chat = fetch(folder/"chat.py")
        self.pending = self.chat.LazyModel(self.peer, self.fd, self.model,
                                           SimpleNamespace(reuse_prefix=False, guided=False, threads=2))

    def point(self):
        self.event += 1
        self.check()

    def start(self):
        with patch.dict(sys.modules, llama_cpp=self.lib), patch.object(self.peer, "NativeCancel", return_value=None):
            return self.pending.load(self.point)

    def test_same_identity_once_per_load(self):
        self.assertIs(self.start(), self.start())
        self.assertTrue(self.extra)
        self.assertEqual(self.init, 1)
        self.assertEqual(self.observed, self.data)
        self.assertEqual(os.lseek(self.fd, 0, 1), 7)

    def test_mapping_applies_to_one_instance(self):
        self.prepare("mapped")
        self.start()
        self.assertFalse(self.extra)
        self.assertTrue(self.lib.llama_model_default_params().use_extra_bufts)
        self.assertEqual(self.observed, self.data)

    def test_stale_on_unchanged_length(self):
        self.file.write_bytes(b"GGUF"+"t".encode()*(len(self.data)-4))
        with self.assertRaises(ValueError):
            self.start()
        self.assertEqual(self.init, 0)
        self.file.write_bytes(self.data)
        with self.assertRaises(ValueError):
            self.start()
        self.assertEqual(self.init, 0)

    def test_preserve_original_over_renamed_path(self):
        self.file.rename(self.temp/"old")
        self.file.write_bytes(b"GGUFnew")
        self.start()
        self.assertEqual(self.observed, self.data)

    def test_changed_during_hash(self):
        def disturb():
            if self.event == 3:
                self.file.write_bytes(self.data[:8])
        self.check = disturb
        with self.assertRaises(ValueError):
            self.start()
        self.assertEqual(self.init, 0)

    def test_pin_must_be_descriptor(self):
        with self.assertRaises(ValueError):
            self.peer.authenticate_model(self.file, (self.fd, self.model, self.point))
        with self.assertRaises(ValueError):
            self.peer.authenticate_model(self.original, (-1, self.model, self.point))
        with self.assertRaises(ValueError):
            self.peer.authenticate_model(self.original, (self.fd, "1"*64, self.point))

    def test_model_change_during_construction(self):
        self.callback = lambda: self.file.write_bytes(self.data[:16])
        with self.assertRaises(ValueError):
            self.start()
        self.assertEqual((self.init, self.closed), (1, 1))
        self.assertIsNone(self.pending.backend)

    def test_cancellation_during_hash_latches(self):
        def cancel():
            if self.event == 3:
                raise EOFError
        self.check = cancel
        with self.assertRaises(EOFError):
            self.start()
        self.assertEqual(self.init, 0)
        with self.assertRaises(ValueError):
            self.start()

    def test_cancellation_during_load_closes(self):
        def cancel():
            if self.init:
                raise EOFError
        self.check = cancel
        with self.assertRaises(EOFError):
            self.start()
        self.assertEqual((self.init, self.closed), (1, 1))
        self.assertIsNone(self.pending.backend)

    def test_default_api_does_not_need_a_pin(self):
        self.assertEqual(self.peer.authenticate_model(self.file, None), (self.model, None))

    def test_reject_unsupported_cpu_route(self):
        self.prepare("mapped")
        self.lib.llama_supports_gpu_offload = lambda: True
        with self.assertRaises(ValueError):
            self.start()
        self.assertEqual(self.init, 0)


if __name__ == "__main__":
    unittest.main()
