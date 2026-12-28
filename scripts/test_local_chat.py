"""Test model and cache boundaries without loading native model code or a TUI."""
from contextlib import contextmanager
import hashlib
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parents[1] / "integrations/local"
spec = importlib.util.spec_from_file_location("bound_chat", HERE / "chat.py")
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)


class Prefix:
    expiry = 1024
    remaining = Mock(return_value=2)
    infer = Mock(return_value="answer")
    clear = Mock()
    retain = Mock()


@contextmanager
def fake(cached=True):
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        path = folder / "model.gguf"
        body = b"GGUF" + b"x" * (256 * 1024 + 11)
        path.write_bytes(body)
        digest = hashlib.sha256(body).hexdigest()
        decision = Prefix() if cached else Mock(return_value="answer")
        peer = SimpleNamespace(PrefixSession=Prefix, llama_backend=Mock(return_value=(digest, decision)))
        cfg = SimpleNamespace(threads=3, reuse_prefix=cached, guided=True)
        library = SimpleNamespace(__version__="0.3.19", llama_supports_gpu_offload=lambda: False)
        with path.open("rb") as source, patch.dict(sys.modules, llama_cpp=library):
            handle = app.LazyModel(peer, source.fileno(), digest, cfg)
            yield folder, path, handle, peer, decision, library


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux descriptor and PID semantics")
class LocalChat(unittest.TestCase):
    def test_prefix_lifecycle(self):
        with fake() as (_, path, lazy, peer, target, _library):
            cached = lazy.cached()
            self.assertIsInstance(cached, Prefix)
            self.assertIsNone(cached.remaining())
            cached.clear()
            peer.llama_backend.assert_not_called()
            self.assertEqual(app.identity(lazy.fd), hashlib.sha256(path.read_bytes()).hexdigest())
            self.assertEqual(os.lseek(lazy.fd, 0, 1), 0)
            check = Mock()
            self.assertEqual(cached.infer("request", check, 3, "profile", "key"), "answer")
            target.infer.assert_called_once_with("request", check, 3, "profile", "key")
            self.assertEqual(check.call_count, 2)
            cached.retain()
            target.retain.assert_called_once()
            self.assertEqual(cached.remaining(), 2)
            cached.clear()
            target.clear.assert_called_once()
            cached.infer("request", check, 3, "profile", "key")
            peer.llama_backend.assert_called_once_with(Path(f"/proc/self/fd/{lazy.fd}"), 3, op_first=True,
                                                      guide=True, interrupt_eval=True, reuse_prefix=True)

    def test_peer_reads_a_frame_before_and_after_loading(self):
        entry = importlib.util.spec_from_file_location("reference_peer", HERE / "peer.py")
        peer = importlib.util.module_from_spec(entry)
        entry.loader.exec_module(peer)
        with fake() as (_, _, lazy, module, target, _):
            cached = lazy.cached()
            self.assertIsNone(cached.expiry)
            conn = Mock()
            conn.recv.side_effect = [b"fir", b"st", b"next"]
            self.assertEqual(peer.exact(conn, 5, cached), b"first")
            module.llama_backend.assert_not_called()
            lazy.load(lambda: None)
            self.assertEqual(cached.expiry, 1024)
            with patch.object(peer.select, "select", return_value=([conn], [], [])) as ready:
                self.assertEqual(peer.exact(conn, 4, cached), b"next")
                ready.assert_called_once_with([conn], [], [], 2)
            target.expiry = None
            self.assertIsNone(cached.expiry)

    def test_no_prefix(self):
        with fake(False) as (_, _, lazy, peer, target, _library):
            check = Mock()
            self.assertEqual(lazy("request", check), "answer")
            self.assertEqual(lazy("other", check), "answer")
            peer.llama_backend.assert_called_once()
            self.assertEqual(target.call_count, 2)

    def test_model_changed_before_dispatch(self):
        with fake(False) as (_, path, lazy, peer, *_):
            original = path.read_bytes()
            path.write_bytes(b"GGUFother")
            with self.assertRaises(ValueError):
                lazy("request", lambda: None)
            path.write_bytes(original)
            with self.assertRaises(ValueError):
                lazy("request", lambda: None)
            peer.llama_backend.assert_not_called()

    def test_import_and_runtime_failure(self):
        for reason in ("native", "version", "identity", "cache", "accelerator"):
            with self.subTest(reason=reason), fake() as (_, _, lazy, peer, _, lib):
                if reason == "native":
                    peer.llama_backend.side_effect = SystemExit("private input")
                if reason == "version":
                    lib.__version__ = "unknown"
                if reason == "identity":
                    peer.llama_backend.return_value = ("f" * 64, Prefix())
                if reason == "cache":
                    peer.llama_backend.return_value = (lazy.expected, Mock())
                if reason == "accelerator":
                    lib.llama_supports_gpu_offload = lambda: True
                for _ in range(2):
                    with self.assertRaises(ValueError) as error:
                        lazy.load(lambda: None)
                    self.assertEqual(str(error.exception), "")
                self.assertLessEqual(peer.llama_backend.call_count, 1)

    def test_cancel_before_and_after_load(self):
        with fake(False) as (_, _, lazy, peer, target, _):
            with self.assertRaises(EOFError):
                lazy("request", Mock(side_effect=EOFError))
            peer.llama_backend.assert_not_called()
            with self.assertRaises(EOFError):
                lazy("request", Mock(side_effect=[None, EOFError]))
            peer.llama_backend.assert_called_once()
            target.assert_not_called()

    def test_only_the_owned_endpoint_is_removed(self):
        with tempfile.TemporaryDirectory(prefix="bolt-chat-", dir="/tmp") as tmp:
            root = Path(tmp)
            p = root / "profile.json"
            original = app.private(root)
            p.write_text("untouched")
            app.cleanup(root, (0, 0))
            self.assertEqual(p.read_text(), "untouched")
            with self.assertRaises(ValueError):
                app.private(root.parent)
            alt = root / "alias"
            alt.symlink_to(p)
            with self.assertRaises(SystemExit):
                app.regular(alt)
            with self.assertRaises(SystemExit):
                app.regular(Path("relative"))
            alt.unlink()
            app.cleanup(root, original)
            self.assertFalse(root.exists())

    def test_profile_records_explicit_type_and_no_authentication(self):
        import io
        import json
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp, patch.object(sys, "stdout", io.StringIO()):
            root = Path(tmp)
            cfg = SimpleNamespace(save_profile=root / "local.json", threads=1, memory_mib=128, guided=False,
                                  reuse_prefix=False, fixture=True)
            with patch.dict(os.environ, {"BOLT_LOCAL_SECRET": "not-for-the-profile"}):
                app.save_profile(cfg, Path("/chosen/bh"), -1, None)
            body = cfg.save_profile.read_bytes()
            self.assertEqual(cfg.save_profile.stat().st_mode & 0o777, 0o600)
            self.assertNotIn(b"not-for-the-profile", body)
            self.assertTrue(json.loads(body)["fixture"])
            with self.assertRaises(SystemExit):
                app.save_profile(cfg, Path("/other/bh"), -1, None)
            self.assertEqual(cfg.save_profile.read_bytes(), body)
            cfg.save_profile = root / "other.json"
            with patch.object(app.Path, "cwd", return_value=root), self.assertRaises(SystemExit):
                app.save_profile(cfg, Path("/chosen/bh"), -1, None)
            root.chmod(0o755)
            with self.assertRaises(SystemExit):
                app.save_profile(cfg, Path("/chosen/bh"), -1, None)
            self.assertFalse(cfg.save_profile.exists())

    def test_parser_rejects_incompatible_controls(self):
        import io
        for args in (["--threads", "0"], ["--memory-mib", "63"], ["--guided"], ["--reuse-prefix"],
                     ["--sha256", "a" * 64], ["--gguf", "fake"]):
            with (self.subTest(args=args), patch.object(sys, "argv", ["chat", "/bh", "--fixture", *args]),
                  patch.object(sys, "stderr", io.StringIO()), patch.object(app, "launch") as start,
                  self.assertRaises(SystemExit)):
                app.main()
            start.assert_not_called()


if __name__ == "__main__":
    unittest.main()
