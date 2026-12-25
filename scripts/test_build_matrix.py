"""Check the release builder's frozen Git inputs without running a compiler."""
from io import BytesIO
import os
from pathlib import Path
import stat
import tempfile
import unittest

from build_matrix import extract_objects

OID = "a"*40


def entry(name, digest=OID, mode="100644", kind="blob"):
    return f"{mode} {kind} {digest}\t{name}"


def frame(data, oid=OID):
    return f"{oid} blob {len(data)}\n".encode()+data+b"\n"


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
