"""Check the release builder's frozen Git inputs without running a compiler."""
from contextlib import redirect_stderr
from io import BytesIO, StringIO
import os
from pathlib import Path
import stat
import tempfile
import unittest

from build_matrix import extract_objects, ir_workspace, parse_args

OID = "a"*40


def entry(name, digest=OID, mode="100644", kind="blob"):
    return f"{mode} {kind} {digest}\t{name}"


def frame(data, oid=OID):
    return f"{oid} blob {len(data)}\n".encode()+data+b"\n"


class CompilerDirectories(unittest.TestCase):
    def test_private_host_cache_requires_explicit_ir_capture(self):
        base = ["--out", "capture", "--target", "linux-x86_64"]
        for argv in (base, [*base, "--llvm-ir"]):
            self.assertFalse(parse_args(argv).share_host_tools)
        self.assertTrue(parse_args([*base, "--share-host-tools", "--llvm-ir"]).share_host_tools)
        with redirect_stderr(StringIO()) as error, self.assertRaises(SystemExit):
            parse_args([*base, "--share-host-tools"])
        self.assertIn("requires --llvm-ir", error.getvalue())

    def test_share_only_host_tools_within_one_capture(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp).resolve()
            host = out/"shared"
            host.mkdir()
            for i, target in enumerate(("x86_64-unknown-linux-musl", "aarch64-apple-darwin",
                                        "x86_64-unknown-linux-musl")):
                with ir_workspace(out, host, target) as root:
                    self.assertFalse((root/target).exists())
                    if i:
                        self.assertEqual((root/"release/tool").read_bytes(), b"compiler")
                    else:
                        (root/"release").mkdir()
                        (root/"release/tool").write_bytes(b"compiler")
                    (root/target/"release").mkdir(parents=True)
                    (root/target/"release/nymcode.ll").write_bytes(b"generated")
                self.assertFalse((root/target).exists())
            with ir_workspace(out, None, target) as private:
                self.assertFalse((private/"release/tool").exists())
            self.assertFalse(private.exists())

    def test_do_not_reuse_or_remove_unexpected_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp).resolve()
            host = out/"shared"
            target = "x86_64-unknown-linux-musl"
            stale = host/target/"release/nymcode.ll"
            stale.parent.mkdir(parents=True)
            stale.write_bytes(b"earlier")
            for cache, name in ((host, target), (out, target), (host, ".."), (host, "/")):
                with self.subTest(cache=cache, name=name), self.assertRaises(ValueError):
                    with ir_workspace(out, cache, name):
                        self.fail("Unexpected compiler dispatch")
                self.assertEqual(stale.read_bytes(), b"earlier")


class FrozenInputs(unittest.TestCase):
    def test_byte_exact_empty_binary_and_executable_blobs(self):
        binary = b"\n\x00\xffbinary\r\n" * 24000
        listing = "\n".join([entry("empty"), entry("src/agent.rs", "b"*64, "100755"), entry("next")])
        bodies = frame(b"")+frame(binary, "b"*64)+frame(b"x")
        with tempfile.TemporaryDirectory() as folder:
            requests, replies = BytesIO(), BytesIO(bodies)
            root = Path(folder)
            extract_objects(root, listing, requests, replies)
            self.assertEqual(requests.getvalue().decode(), f"{OID}\n{'b'*64}\n{OID}\n")
            self.assertEqual(replies.read(), b"")
            self.assertEqual((root/"empty").read_bytes(), b"")
            self.assertEqual((root/"src/agent.rs").read_bytes(), binary)
            self.assertEqual((root/"next").read_bytes(), b"x")
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE((root/"src/agent.rs").stat().st_mode), 0o500)
                self.assertEqual(stat.S_IMODE((root/"next").stat().st_mode), 0o400)

    def test_bad_response_never_advances_to_another_input(self):
        for invalid in (b"", frame(b"x", "b"*40), frame(b"x")[:-1], frame(b"x")[:-2],
                        frame(b"x").replace(b"blob", b"tree"), frame(b"x").replace(b" 1\n", b" 0\n"),
                        frame(b"x").replace(b" 1\n", b" -1\n")):
            with self.subTest(data=invalid), tempfile.TemporaryDirectory() as folder:
                requests = BytesIO()
                with self.assertRaises(ValueError):
                    extract_objects(Path(folder), entry("one")+"\n"+entry("two"),
                                    requests, BytesIO(invalid))
                self.assertEqual(requests.getvalue().decode(), OID+"\n")
                self.assertFalse((Path(folder)/"two").exists())

    def test_paths_and_objects_are_validated_before_request(self):
        for item in (entry("../outside"), entry("/abs"), entry("a//b"), entry("a/./b"), entry("a\\b"),
                     entry("a", "abc"), entry("a", "x"*40), entry("a", mode="120000"), entry("a", kind="tree")):
            with self.subTest(entry=item), tempfile.TemporaryDirectory() as folder:
                requests = BytesIO()
                with self.assertRaises(ValueError):
                    extract_objects(Path(folder), item, requests, BytesIO(frame(b"x")))
                self.assertEqual(requests.getvalue(), b"")


if __name__ == "__main__":
    unittest.main()
