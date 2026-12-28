"""Make changed binaries, metadata, symlinks and extra files fail without extraction."""
import gzip
from hashlib import sha256
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import package_local as bundle


class LocalDistribution(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.files = {"bh": b"a", "bh-local": b"b", "instructions": b"sample\n"}

    def test_reject_stale_compiled_sources(self):
        files = {"bh-local":b"binary\0original bridge\0original decoder\0",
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
        self.assertEqual(bundle.header("bh-local", b"x").mode, 0o755)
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
