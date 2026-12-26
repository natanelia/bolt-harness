"""Recompute measurements from the fixed-object ELF layout experiment."""
import contextlib
import gzip
import io
import json
from pathlib import Path
import tempfile
import unittest

import audit_commands
import bench_layout
import bench_layout_guest
import bench_patch

ROOT = Path(__file__).resolve().parents[1] / "evidence" / "development" / "layout"


def write(path, rows):
    path.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows))


class Screening(unittest.TestCase):
    def test_relinks(self):
        with gzip.open(ROOT / "screen.jsonl.gz", "rb") as stream, tempfile.TemporaryDirectory() as work:
            info = json.loads(next(stream))
            variants = info["variants"]
            self.assertEqual(info["schema"], "bolt.layout.screen/1")
            self.assertTrue(info["revision"].startswith("69b5fbf"))
            self.assertEqual(len(variants), 30)
            self.assertEqual(len({v["sha256"] for v in variants.values()}), 30)
            data = Path(work) / "pair.jsonl"
            readers = {"bolt.command-cost/1": audit_commands.audit, bench_layout_guest.SCHEMA: bench_layout_guest.audit,
                       bench_layout.LEGACY: bench_layout.audit, bench_layout.SCHEMA: bench_layout.audit}
            seen, failures, matched = set(), {}, set()
            for line in stream:
                result = json.loads(line)
                name = result["id"]
                self.assertNotIn(name, seen)
                seen.add(name)
                variant = name.split("-")[1]
                records = result["records"]
                header = records[0]
                self.assertEqual(header["binaries"],
                                 {"control": variants["original"]["sha256"], "trial": variants[variant]["sha256"]})
                write(data, records)
                with self.subTest(id=name), contextlib.redirect_stdout(io.StringIO()):
                    if result["status"] == "complete":
                        readers[header["schema"]](data)
                        matched.add(variant)
                    else:
                        failures[name] = result["status"]
                        if result["status"] == "observer error":
                            self.assertEqual(len(records), 1)
                        else:
                            with self.assertRaisesRegex(ValueError, "inconsistent memory"):
                                bench_layout.audit(data)
            self.assertEqual(matched, set(variants) - {"original"})
            self.assertEqual(len(seen), 42)
            self.assertEqual(failures, {"s2-dialog": "inconsistent samples", "v2-task": "inconsistent samples",
                                        "v2r-serde": "observer error"})

    def test_invalid_command_records(self):
        with gzip.open(ROOT / "screen.jsonl.gz", "rb") as stream:
            raw = next(line for line in stream if b'"id":"cmd-xcl-2"' in line)
        for change in ("missing", "arm", "counter", "time", "summary", "extra"):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as tmp:
                rows = json.loads(raw)["records"]
                if change == "missing":
                    del rows[12]
                elif change == "arm":
                    rows[11]["arm"] = rows[12]["arm"]
                elif change == "counter":
                    del rows[6]["minor_faults"]
                elif change == "time":
                    rows[4]["wall_ns"] = -1
                elif change == "summary":
                    rows[-1]["summary"]["read"]["control"]["cpu_us"]["p50"] += 1
                elif change == "extra":
                    rows.append({})
                out = Path(tmp) / "invalid.jsonl"
                write(out, rows)
                with self.assertRaises(ValueError):
                    audit_commands.audit(out)


class FreshLayout(unittest.TestCase):
    def setUp(self):
        self.binaries, self.revisions = {}, {}
        for arm, rev in zip(bench_layout.ARMS, ("69b5fbf", "1b9e012"), strict=True):
            h, row = map(json.loads, (ROOT / f"{rev}.jsonl").read_bytes().splitlines())
            self.assertTrue(h["revision"].startswith(rev) and h["checkpoint"])
            self.assertEqual((row["target"], row["exit"], row["llvm_ir"]["modules"]),
                             ("x86_64-unknown-linux-musl", 0, 94))
            self.binaries[arm] = row["sha256"]
            self.revisions[arm] = h["revision"]

    def test_local_and_guest_observations(self):
        for name, reader, n in (("placement", bench_layout, 100), ("guest-placement", bench_layout_guest, 3)):
            path = ROOT / (name + ".jsonl")
            with path.open("rb") as source, contextlib.redirect_stdout(io.StringIO()):
                head = json.loads(next(source))
                self.assertEqual(head["binaries"], self.binaries)
                self.assertEqual(head["schema"], reader.SCHEMA)
                for rows in reader.audit(path).values():
                    self.assertEqual(len(rows), n)

    def test_installs_and_evidence(self):
        shared = None
        for series, copies in (("placement", 0), ("copies", 8)):
            for cpu in (2, 3):
                path = ROOT / f"{series}-{cpu}.jsonl"
                head, proof, _ = audit_commands.audit(path)
                self.assertEqual(head["binaries"], self.binaries)
                self.assertEqual((head["cycles"], head["affinity"], head.get("copies", 0)), (200, [cpu], copies))
                # A fresh live file has a different inode. The audit compares
                # its read and search identities within each series.
                stable = (head["help"], head["source"], proof["version"], proof["ask"])
                shared = shared or stable
                self.assertEqual(stable, shared)

    def test_private_patch_and_inverse_export(self):
        head, pairs = bench_patch.audit(ROOT / "patch.jsonl")
        self.assertEqual({arm: t["sha256"] for arm, t in head["tools"].items()}, self.binaries)
        self.assertEqual({arm: t["revision"] for arm, t in head["tools"].items()}, self.revisions)
        self.assertEqual(len(pairs), len(bench_patch.CASES) * 2)
        self.assertEqual({len(samples) for samples in pairs.values()}, {100})

    def test_reject_copy_drift(self):
        rows = list(map(json.loads, (ROOT / "copies-2.jsonl").read_bytes().splitlines()))
        rows[14]["copy"] ^= 1
        with tempfile.TemporaryDirectory() as tmp:
            trial = Path(tmp) / "records.jsonl"
            write(trial, rows)
            with self.assertRaisesRegex(ValueError, "executable copy"):
                audit_commands.audit(trial)


if __name__ == "__main__":
    unittest.main()
