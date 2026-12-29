"""Verify only the optional companion and its minimal published measurement set."""
from hashlib import sha256
from pathlib import Path
import json
import tempfile
import unittest
import local_overlay as p


class Companion(unittest.TestCase):
    def test_download_and_guide(self):
        path = p.ROOT/"dist/downloads"/p.NAME
        content = p.regular(path, 5*p.MIB, p.HASH)
        self.assertGreater(len(content), 0)
        page = (p.ROOT/"dist/local.html").read_text()
        self.assertIn('href="downloads/'+p.NAME+'" download', page)
        self.assertIn(f'<code id="digest">{p.HASH}</code>', page)
        self.assertIn(f"{len(content)/p.MIB:.1f} MiB", page)
        self.assertIn("5.0.0-alpha.12 and the 0.3.0 launcher", page)
        self.assertIn("openat2", page)
        self.assertNotIn("LOCAL_", page)

    def test_measures_same_pair_and_excludes_warmup(self):
        def encode(values):
            return b"\n".join(json.dumps(v).encode() for v in values)

        rows = [{"prepare_ns": 5100000000}, {"pair": 0}]
        for n in range(1, 101):
            # The two processes peak at different times. Measure the sum per pair.
            v = dict(ns=2_000_000*n, app_pss_kib=200 if n <= 40 else 100,
                     peer_pss_kib=200 if n > 60 else 100)
            rows.append(dict(pair=n, deferred=v))
        self.assertEqual(p.headline(encode(rows)),
                         dict(LOCAL_P50="100.0", LOCAL_P95="190.0", LOCAL_PSS="0.3", LOCAL_SETUP="5.1"))
        with self.assertRaises(ValueError):
            p.headline(encode(rows[:-1]))
        for bad in (0, True, 1.0):
            rows[-1]["deferred"]["app_pss_kib"] = bad
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                p.headline(encode(rows))

    def test_data(self):
        meta, *rows = map(json.loads, (p.ROOT/"dist/downloads/Bolt-Local-startup.jsonl").read_bytes().splitlines())
        self.assertEqual(meta['source_sha256'], p.RAW)
        self.assertEqual(meta["percentiles"], "nearest rank")
        self.assertEqual(meta["schema"], "bolt.local.launch-summary/2")
        self.assertEqual([v["pair"] for v in rows], list(range(101)))
        for v in rows:
            self.assertEqual(set(v), {"direct","deferred","pair","order"})
            for k in ("direct", "deferred"):
                self.assertEqual(set(v[k]), {"ns", "app_pss_kib", "peer_pss_kib"})
                self.assertTrue(all(type(n) is int and n > 0 for n in v[k].values()))

    def test_modified_or_linked_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp)/p.NAME
            file.write_bytes(b"new")
            with self.assertRaises(ValueError):
                p.regular(file, p.MIB, p.HASH)
            link = Path(tmp)/"link"
            link.symlink_to(file)
            with self.assertRaises(ValueError):
                p.regular(link, p.MIB, sha256(file.read_bytes()).hexdigest())
        with self.assertRaises(ValueError):
            p.samples(b'{"rounds":100}\n')
        with self.assertRaises(ValueError):
            p.local_link(b"new landing page")

    def test_previous_releases_unchanged(self):
        root = p.ROOT/"dist"
        header = (root/"index.html").read_text()
        self.assertEqual(header.count('href="local.html"'), 2)
        text = (root/"downloads/SHA256SUMS").read_text()
        self.assertNotIn(p.NAME, text)
        self.assertNotIn("Bolt-Local", text)


if __name__ == "__main__":
    unittest.main()
