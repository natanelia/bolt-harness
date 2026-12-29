"""Make changed binaries, metadata, symlinks and extra files fail without extraction."""
import gzip
from hashlib import sha256
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import package_local as bundle


class LocalDistribution(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.files = {"nymcode": b"a", "nymcode-local": b"b", "instructions": b"sample\n"}

    def test_supervisor_and_runtime_are_pinned_together(self):
        import bench_local_chat12 as bench_local_chat
        self.assertEqual(bundle.APP + ".tar.gz", bundle.apps.archive_name("linux-x86_64", bundle.local_release.VERSION))
        self.assertEqual(bundle.NYMCODE, bundle.local_release.EXECUTABLE)
        self.assertEqual((bundle.NYMCODE, bundle.STARTER), (bench_local_chat.CONTROL, bench_local_chat.STARTER))
        self.assertIn("native/src/supervision.rs", bundle.INPUTS)
        for name, pin in bundle.INPUTS.items():
            bundle.read(bundle.ROOT / bundle.LOCAL / name, pin)
        base = bundle.ROOT / bundle.LOCAL / "native"
        self.assertEqual({k for k in bundle.INPUTS if k.endswith(".rs")},
                         {"native/src/" + f.name for f in (base / "src").glob("*.rs")})
        manifest = bundle.tomllib.loads((base / "Cargo.toml").read_text())
        self.assertEqual(manifest["package"]["version"], bundle.VERSION)

    def test_both_external_digest_and_distribution_check_are_required(self):
        app = self.root / (bundle.APP + ".tar.gz")
        app.write_bytes(b"zip")
        digest = sha256(b"zip").hexdigest()
        with patch.object(bundle, "audited_pair") as checked:
            for pin in (None, "", "0"*64, "x"*64):
                with self.subTest(pin=pin), self.assertRaises(ValueError):
                    bundle.files(app, self.root / "nymcode-local", self.root, pin)
            checked.assert_not_called()
            with patch.object(bundle.apps, "inspect", side_effect=ValueError("mismatch")) as inspect, \
                    self.assertRaisesRegex(ValueError, "mismatch"):
                bundle.files(app, self.root / "nymcode-local", self.root, digest)
            checked.assert_called_once_with(self.root)
            inspect.assert_called_once_with(b"zip", "linux-x86_64", checked.return_value, include=True)

    def test_input_pin_and_notice_collisions(self):
        app = self.root / (bundle.APP + ".tar.gz")
        app.write_bytes(b"app")
        digest = sha256(b"app").hexdigest()
        path = bundle.LOCAL + "peer.py"
        origin = {path: (bundle.ROOT / path).read_bytes(), "nymcode": b"trusted"}
        with patch.object(bundle, "NYMCODE", sha256(b"trusted").hexdigest()), \
                patch.object(bundle, "audited_pair"):
            for key in ("LOCAL.md", "LOCAL.json", "nymcode-local", path, bundle.LOCAL + "chat.py",
                        bundle.LOCAL + "native/src/supervision.rs"):
                with self.subTest(key=key), patch.object(bundle.apps, "inspect", return_value={**origin, key:b"old"}), \
                        self.assertRaisesRegex(ValueError, "occupies|Unknown terminal|Packaged sources"):
                    bundle.files(app, self.root / "nymcode-local", self.root, digest)

    def test_reject_stale_compiled_sources(self):
        files = {"nymcode-local":b"binary\0original bridge\0original decoder\0",
                 bundle.LOCAL+"chat.py":b"original bridge",
                 bundle.LOCAL+"peer.py":b"original decoder"}
        bundle.compiled_inputs(files)
        for name in ("chat.py", "peer.py"):
            for data in (b"", b"changed source"):
                with self.subTest(name=name, data=data), self.assertRaises(ValueError):
                    bundle.compiled_inputs({**files, bundle.LOCAL+name: data})

    def test_repeated_builds_match_with_fixed_modes(self):
        a = bundle.package(self.root, self.files)
        other = self.root / "other"
        other.mkdir()
        b = bundle.package(other, dict(reversed(tuple(self.files.items()))))
        self.assertEqual(a, b)
        self.assertEqual(bundle.header("nymcode-local", b"x").mode, 0o755)
        self.assertEqual(bundle.header("instructions", b"x").mode, 0o644)
        with self.assertRaises(FileExistsError):
            bundle.package(other, self.files)

    def test_metadata_content_and_extra_items_are_bound(self):
        download = bundle.package(self.root, self.files)
        path = self.root / download["file"]
        for key in self.files:
            with self.assertRaises(ValueError):
                bundle.verify(path, dict(self.files, **{key: b"other"}))
        with self.assertRaises(ValueError):
            bundle.verify(path, dict(self.files, extra=b"confidential"))
        original = bundle.image(self.files)
        for data in (original[:-1], original + b"\0", bytes([original[0] ^ 4]) + original[1:]):
            with path.open("wb") as f, gzip.GzipFile(filename="", mode="wb", fileobj=f, mtime=0, compresslevel=9) as stream:
                stream.write(data)
            with self.assertRaises(ValueError):
                bundle.verify(path, self.files)

    def test_reject_symlink_wrong_identity_and_oversize(self):
        f = self.root / "a"
        f.write_bytes(b"test")
        link = self.root / "b"
        link.symlink_to(f)
        self.assertEqual(bundle.read(f, sha256(b"test").hexdigest()), b"test")
        with self.assertRaises(ValueError):
            bundle.read(link)
        with self.assertRaises(ValueError):
            bundle.read(f, "0" * 64)
        with f.open("wb") as stream:
            stream.truncate(bundle.LIMIT + 1)
        with self.assertRaises(ValueError):
            bundle.read(f)

    def test_trailing_empty_gzip_member(self):
        download = bundle.package(self.root, self.files)
        path = self.root / download["file"]
        with path.open("ab") as stream:
            stream.write(gzip.compress(b""))
        with self.assertRaises(ValueError):
            bundle.verify(path, self.files)


if __name__ == "__main__":
    unittest.main()
