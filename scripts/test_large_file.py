"""Cross-check the large-file evidence against the actual release captures."""
import contextlib
import gzip
import io
import json
from pathlib import Path
import tempfile
import unittest

import audit_commands
import bench_find_all
import bench_layout
import bench_ranges

ROOT = Path(__file__).resolve().parents[1] / "evidence" / "development" / "large-file"


def first(path):
    with path.open("rb") as f:
        return json.loads(next(f))


class LargeFile(unittest.TestCase):
    def setUp(self):
        self.builds = {}
        for arm, rev, modules in [("control", "1b9e012", 94), ("trial", "b4b56f4", 98)]:
            header, row = map(json.loads, (ROOT / f"{rev}.jsonl").read_bytes().splitlines())
            self.assertTrue(header["revision"].startswith(rev) and header["checkpoint"])
            self.assertEqual((row["target"], row["exit"], row["llvm_ir"]["modules"]),
                             ("x86_64-unknown-linux-musl", 0, modules))
            self.builds[arm] = row["sha256"]
        self.assertNotEqual(*self.builds.values())

    def test_twelve_relinks_record_both_binaries_and_all_pairs(self):
        with gzip.open(ROOT / "screen.jsonl.gz", "rb") as capture, tempfile.TemporaryDirectory() as folder:
            h = json.loads(next(capture))
            self.assertEqual(h["schema"], "bolt.layout.screen/1")
            self.assertEqual(h["revision"], first(ROOT / "b4b56f4.jsonl")["revision"])
            variants = h["variants"]
            self.assertEqual(len(variants), 13)
            self.assertEqual(len({v["sha256"] for v in variants.values()}), 13)
            self.assertEqual(variants["original"]["sha256"], self.builds["trial"])
            remaining = set(variants) - {"original"}
            path = Path(folder) / "trial.jsonl"
            for raw in capture:
                row = json.loads(raw)
                name = row["id"].removeprefix("body1-")
                self.assertIn(name, remaining)
                remaining.remove(name)
                self.assertEqual(row["status"], "complete")
                self.assertTrue(variants[name]["script"].endswith("INSERT BEFORE .text;\n"))
                records = row["records"]
                self.assertEqual(records[0]["binaries"], {"control": self.builds["trial"],
                                                           "trial": variants[name]["sha256"]})
                self.assertEqual((records[0]["cycles"], records[0]["copies"]), (12, 4))
                path.write_text("".join(json.dumps(r) + "\n" for r in records))
                with contextlib.redirect_stdout(io.StringIO()):
                    bench_layout.audit(path)
            self.assertFalse(remaining)

    def test_both_formats_across_threshold(self):
        for kib in (128, 1023, 1024, 4096, 8192, 32768):
            with self.subTest(kib=kib):
                path = ROOT / f"ranges-{kib}.jsonl"
                h = first(path)
                self.assertEqual((h["kib"], h["cycles"], "live_upgrade" in h), (kib, 100, kib >= 1024))
                self.assertEqual({k: v["sha256"] for k, v in h["binaries"].items()},
                                 {"control": self.builds["control"], "bolt": self.builds["trial"]})
                stats = bench_ranges.audit(path, verbose=False)
                self.assertEqual({k: v["n"] for k, v in stats.items()}, {"bolt": 100, "control": 100})

    def test_same_codex_build_for_reads_and_searches(self):
        path = ROOT / "excerpts-codex.jsonl"
        h = first(path)
        tools = h["binaries"]
        self.assertEqual((tools["bolt"]["sha256"], h["kib"]), (self.builds["trial"], 32768))
        self.assertEqual(bench_ranges.audit(path, verbose=False)["codex"]["n"], 100)
        for kib in (128, 8192, 32768):
            path = ROOT / f"find-{kib}.jsonl"
            query = first(path)
            self.assertEqual((query["files"], query["kib"], query["cycles"]), (1, kib, 100))
            for name in ("bolt", "codex"):
                self.assertEqual(tools[name], query["binaries"][name])
            stats = bench_find_all.audit(path)
            self.assertEqual(set(stats), {"group", "four", "rg1", "rg4", "codex1", "codex4"})
            self.assertEqual({v["n"] for v in stats.values()}, {100})

    def test_terminal_and_cli_memory(self):
        path = ROOT / "layout.jsonl"
        h = first(path)
        self.assertEqual((h["binaries"], h["copies"]), (self.builds, 8))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual({len(v) for v in bench_layout.audit(path).values()}, {100})
        for cpu in (2, 3):
            header, _, _ = audit_commands.audit(ROOT / f"commands-{cpu}.jsonl")
            self.assertEqual(header["binaries"], self.builds)
            self.assertEqual((header["copies"], header["cycles"], header["affinity"]), (8, 100, [cpu]))


if __name__ == "__main__":
    unittest.main()
