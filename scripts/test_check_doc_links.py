import io
from pathlib import Path
import tarfile
import tempfile
import unittest
import zipfile

import check_doc_links as docs


FILES = {
    "README.md": b"[Guide](docs/Guide.md#run-the-cli) [Example](examples/) [Web](https://example.org)\n",
    "docs/Guide.md": (
        b"# Run the `CLI`!\n[Second](#run-the-cli-1) [Cart](../examples/cart.py#L2-L3)\n"
        b"~~~\n[fenced](missing)\n~~~\n`[inline](missing)`\n# Run the CLI\n"
    ),
    "examples/cart.py": b"one\ntwo\nthree\n",
    "licenses/third-party.md": b"[Upstream file](upstream.md)\n",
}


class DocumentationLinks(unittest.TestCase):
    def test_source_and_extracted_directory(self):
        self.assertEqual(docs.audit(FILES), (2, 4))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, body in FILES.items():
                (root / name).parent.mkdir(exist_ok=True)
                (root / name).write_bytes(body)
            self.assertEqual(docs.local(root), (2, 4))

    def test_static_page_fragments(self):
        def check(key, extra=b""):
            body = b"""<h1 id='A&amp;B'>Title</h1><!-- id='comment' -->
                <script>let s = '<div id="inside-script">';</script><p id="prompt"></p>"""
            return docs.audit({"README.md": f"[target](page.html#{key})".encode(),
                               "page.html": body + extra})
        for key in ("prompt", "A%26B"):
            self.assertEqual(check(key), (1, 1))
        for key in ("missing", "Prompt", "comment", "inside-script", "L1"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "missing page.html"):
                check(key)
        with self.assertRaisesRegex(ValueError, "Duplicate HTML id"):
            check("prompt", b'<div id="prompt"></div>')

    def test_missing_targets_report_the_referring_line(self):
        for link in ("docs/guide.md", "docs/Guide.md#missing", "../README.md",
                     "examples/cart.py#L0", "examples/cart.py#L3-L1", "examples/cart.py#L4"):
            with self.subTest(link=link), self.assertRaisesRegex(ValueError, r"README.md:2 missing"):
                docs.audit({**FILES, "README.md": FILES["README.md"] + f"[ref]({link})".encode()})

    def test_both_package_formats(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "demo.zip"
            with zipfile.ZipFile(path, "w") as package:
                for name, body in FILES.items():
                    package.writestr("demo/" + name, body)
            self.assertEqual(docs.archive(path), (2, 4))
            with zipfile.ZipFile(path, "a") as package:
                package.writestr("other/README.md", "")
            with self.assertRaisesRegex(ValueError, "one package directory"):
                docs.archive(path)
            path = Path(tmp) / "demo.tar.gz"
            with tarfile.open(path, "w:gz") as package:
                for name, body in FILES.items():
                    info = tarfile.TarInfo("demo/" + name)
                    info.size = len(body)
                    package.addfile(info, io.BytesIO(body))
            self.assertEqual(docs.archive(path), (2, 4))
            self.assertFalse((path.parent / "demo").exists())


if __name__ == "__main__":
    unittest.main()
