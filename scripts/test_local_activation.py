"""Verify the real digest/constructor handoff with a fake CPU library and a temporary file."""
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import os
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import patch

LOCAL = Path(__file__).resolve().parents[1]/"integrations/local"


def load(name):
    spec = spec_from_file_location("test_activation_"+name,LOCAL/(name+".py"))
    mod = module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


chat, peer = load("chat"), load("peer")


@unittest.skipUnless(sys.platform=="linux", "The Linux peer uses an open descriptor")
class Activation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"weights"
        # One full checkpoint and a partial last block.
        self.data = b"GGUF"+b"\xa5"*(8<<20)
        self.path.write_bytes(self.data)
        self.model = sha256(self.data).hexdigest()
        self.fd = os.open(self.path, os.O_RDONLY)
        self.addCleanup(os.close,self.fd)
        self.original = Path(f"/proc/self/fd/{self.fd}")
        os.lseek(self.fd, 3, os.SEEK_SET)
        self.opened = self.closed = self.calls = 0
        self.stop = None
        self.during = lambda:None
        self.before_return = lambda:None
        case = self

        class Fake:
            def __init__(self, model_path, **options):
                case.opened += 1
                case.bound = Path(model_path)
                case.during()

            def close(self):
                case.closed += 1
                case.before_return()

        self.runtime = SimpleNamespace(__version__="0.3.19", llama_supports_gpu_offload=lambda:False, Llama=Fake)
        opts = SimpleNamespace(reuse_prefix=False, guided=False, threads=2)
        self.model_loader = chat.LazyModel(peer,self.fd,self.model,opts)

    def checkpoint(self):
        self.calls += 1
        if self.stop:
            self.stop()

    def start(self):
        with patch.dict(sys.modules,llama_cpp=self.runtime), patch.object(peer,"NativeCancel",return_value=None):
            return self.model_loader.load(self.checkpoint)

    def test_one_check_no_offset_change_or_path_reopen(self):
        self.path.rename(self.path.with_name("original"))
        self.path.write_bytes(b"GGUFother")
        with patch.object(peer,"authenticate_model",wraps=peer.authenticate_model) as auth:
            self.assertIs(self.start(),self.start())
        auth.assert_called_once()
        self.assertEqual(self.opened,1)
        self.assertEqual(self.bound,self.original)
        self.assertEqual(os.lseek(self.fd,0,os.SEEK_CUR),3)
        self.assertEqual(self.bound.read_bytes(),self.data)

    def test_abort_verification_then_new_request(self):
        def cancel():
            if self.calls == 3:
                raise EOFError
        self.stop = cancel
        with patch.object(peer,"authenticate_model",wraps=peer.authenticate_model) as auth:
            with self.assertRaises(chat.ActivationStopped):
                self.start()
            self.assertIsNone(self.model_loader.backend)
            self.assertEqual((self.opened,self.closed),(0,0))
            self.assertIs(self.start(),self.start())
            self.assertEqual(auth.call_count,2)
        self.assertEqual(self.opened,1)

    def test_different_bytes_after_cancellation_are_still_refused(self):
        def cancel():
            if self.calls == 3:
                raise EOFError
        self.stop = cancel
        with self.assertRaises(chat.ActivationStopped):
            self.start()
        self.path.write_bytes(self.data[:-1]+b"B")
        with self.assertRaises(ValueError):
            self.start()
        self.path.write_bytes(self.data)
        with self.assertRaises(ValueError):
            self.start()
        self.assertEqual(self.opened,0)

    def test_changed_during_digest(self):
        def modify():
            if self.calls==3:
                self.path.write_bytes(b"GGUFshort")
        self.stop = modify
        with self.assertRaises(ValueError):
            self.start()
        self.assertEqual(self.opened,0)

    def test_change_inside_constructor_closes_and_blocks_retry(self):
        self.during = lambda:self.path.write_bytes(b"GGUFchanged")
        with self.assertRaises(ValueError):
            self.start()
        self.assertEqual((self.opened,self.closed),(1,1))
        self.assertIsNone(self.model_loader.backend)
        self.path.write_bytes(self.data)
        with self.assertRaises(ValueError):
            self.start()
        self.assertEqual(self.opened,1)

    def test_cancelled_native_load_is_closed_before_new_request(self):
        def cancel():
            if self.opened==1:
                raise EOFError
        self.stop = cancel
        with self.assertRaises(chat.ActivationStopped):
            self.start()
        self.assertEqual((self.opened,self.closed),(1,1))
        self.assertIsNone(self.model_loader.backend)
        self.stop = None
        self.assertIsNotNone(self.start())
        self.assertEqual(self.opened,2)

    def test_library_eof_is_not_a_disconnected_request(self):
        def fail():
            raise EOFError
        self.during = fail
        for _ in range(2):
            with self.assertRaises(ValueError):
                self.start()
        self.assertEqual(self.opened,1)

    def test_uncertain_teardown_keeps_failure_latched(self):
        def cancel():
            if self.opened:
                raise EOFError
        def fail():
            raise RuntimeError("native diagnostic")
        self.stop = cancel
        self.before_return = fail
        for _ in range(2):
            with self.assertRaises(ValueError) as error:
                self.start()
            self.assertEqual(str(error.exception),"")
            self.stop = None
        self.assertEqual((self.opened,self.closed),(1,1))

    def test_descriptor_identity_before_data(self):
        for path, fd in ((self.path,self.fd),(self.original,-1),(self.original,True)):
            with self.assertRaises(ValueError):
                peer.authenticate_model(path, (fd,self.model,self.checkpoint))
        self.assertEqual(self.calls,0)
        self.assertEqual(peer.authenticate_model(self.path,None),(self.model,None))


if __name__ == "__main__":
    unittest.main()
