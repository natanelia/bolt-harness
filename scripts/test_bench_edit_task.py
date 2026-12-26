"""Mutation controls for the edit experiment. Does not run any command or model."""
from collections import defaultdict
from copy import deepcopy
import hashlib
from pathlib import Path
import tempfile
import unittest

import bench_edit_task as bench
from edit_task_audit import exact_diff, proof, texts, validate
from test_bench_read_task import tape as read_tape, serialize


def sample(arm, position=0, cycle=7):
    before, after = texts(cycle)
    private = arm == "bolt"
    data = {"checkout": after}
    if private:
        data = dict(checkout=before, patch=exact_diff(before, after), inverse=exact_diff(after, before),
                    receipt=proof(before, after, "a"*64))
    count = 2 if private else 3
    original = hashlib.sha256(before.encode()).hexdigest()
    return dict(cycle=cycle, arm=arm, position=position, tools=bench.peer.TOOLS[arm],
                protocol=bench.peer.read.PROTOCOLS[arm], source_sha256=original, read_sha256=original,
                artifact=data, requests=count, request_bytes=[128]*count, metadata_fallback=(arm == "codex"),
                exit=0, auxiliary=0, errors=0, first_ns=5, first_reply_ns=10, evidence_ns=15, edit_reply_ns=20,
                edit_ack_ns=25, final_reply_ns=None if private else 30, result_ns=35, wall_ns=40, reaped_ns=45,
                export_ns=20 if private else None, artifact_ns=70, stdout_bytes=420, stderr_bytes=0, cpu_us=2,
                maxrss_kib=4100)


def tape():
    head = read_tape()[0]
    head.update(schema=bench.SCHEMA, scope=bench.SCOPE, tools=deepcopy(bench.peer.TOOLS),
                prompt_sha256=bench.peer.sha(bench.peer.PROMPT))
    head["drivers"].update(dict.fromkeys(("edit_worker", "edit_audit", "edit_script", "revision_codec"), "a"*64))
    head["drivers"]["acceptance"] = hashlib.sha256(bench.CHECKS).hexdigest()
    measured, rows = defaultdict(list), []
    for cycle, sequence in bench.order(head["cycles"]):
        for index, arm in enumerate(sequence):
            row = sample(arm, index, cycle)
            if not cycle:
                row["maxrss_kib"] += 111
            else:
                measured[arm].append(row)
            rows.append(row)
    return [head, *rows, dict(summary=bench.summary(measured), end=dict(time_ns=100))]


class EditVerifier(unittest.TestCase):
    def test_independent_source_and_expected_preservation(self):
        seen = set()
        for cycle in range(501):
            source, after = texts(cycle)
            self.assertEqual(source, bench.peer.source(cycle))
            self.assertNotIn(source, seen)
            seen.add(source)
            self.assertEqual(source.count("Grey"), 2)
            self.assertEqual(after.count("Grey"), 1)
            self.assertIn('FALLBACK = "Grey"', after)
        self.assertEqual(bench.CHECKS, bench.oracle.compact(bench.oracle.CONTRACT))

    def test_exact_bytes_reject_replace_all_and_extra_writes(self):
        for arm in ("pi", "codex", "claude"):
            good = sample(arm)
            validate(good)
            before, after = texts(good["cycle"])
            for invalid in [before, before.replace("Grey", "Gray"), after.rstrip(), after.replace("\n", "\r\n"),
                            after.replace("42", "43"), texts(3)[1]]:
                with self.subTest(arm=arm, outcome=invalid):
                    row = deepcopy(good)
                    row["artifact"]["checkout"] = invalid
                    with self.assertRaises(ValueError):
                        validate(row)

    def test_patch_inverse_scope_revision_and_grades_are_independent(self):
        original = sample("bolt")
        validate(original)
        for field in ("patch", "inverse", "checkout"):
            row = deepcopy(original)
            row["artifact"][field] = row["artifact"][field].replace("Grey", "Gray")
            with self.assertRaises(ValueError):
                validate(row)
        for field in original["artifact"]["receipt"]:
            row = deepcopy(original)
            receipt = row["artifact"]["receipt"]
            receipt[field] = float(receipt[field]) if field == "patch_bytes" else "b"*64
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate(row)

    def test_clock_and_route_constraints(self):
        for arm in bench.ARMS:
            row = sample(arm)
            # Final bytes may be delivered after wait4 but must be captured by reaping.
            validate(dict(row, result_ns=41))
            invalid = dict(arm="other", cycle=501, position=True, tools=["read"], protocol="live",
                           source_sha256="a"*64, read_sha256="b"*64, metadata_fallback=0, auxiliary=1,
                           requests=1, errors=1, request_bytes=[1], cpu_us=0, maxrss_kib=0, exit=False,
                           stdout_bytes=131073, evidence_ns=5, edit_reply_ns=25, edit_ack_ns=50,
                           final_reply_ns=42, result_ns=46, wall_ns=18, reaped_ns=72,
                           export_ns=50, artifact_ns=43)
            for k, v in invalid.items():
                with self.subTest(arm=arm, field=k), self.assertRaises(ValueError):
                    validate(dict(row, **{k: v}))

    def test_verify_raw_order_and_recompute_summary_even_with_valid_new_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.jsonl"
            rows = tape()
            path.write_bytes(serialize(rows))
            head, stats = bench.audit(path)
            self.assertEqual(head["cycles"], 4)
            self.assertEqual(stats["bolt"]["maxrss_kib"], dict(n=4, p50=4100, p95=4100))
            self.assertEqual(stats["codex"]["metadata_fallback_runs"], 4)
            for invalid in [serialize(rows)[:-1], serialize(rows)+b"\n", serialize(rows).replace(b"4100", b"4101")]:
                path.write_bytes(invalid)
                with self.assertRaises(ValueError):
                    bench.audit(path)
            for corrupt in (
                    lambda r: r[0].update(seed=1),
                    lambda r: r[0]["tools"].update(bolt=["ask"]),
                    lambda r: r[0]["drivers"].update(acceptance="b"*64),
                    lambda r: r[0]["drivers"].pop("edit_worker"),
                    lambda r: r[0]["binaries"]["codex"]["package"].clear(),
                    lambda r: r.pop(1),
                    lambda r: r.insert(4, r[2]),
                    lambda r: r[1].update(cycle=1),
                    lambda r: r[2].update(arm="bogus"),
                    lambda r: r[-1]["summary"]["bolt"]["result_ns"].update(p95=36)):
                data = deepcopy(rows)
                corrupt(data)
                path.write_bytes(serialize(data))
                with self.assertRaises(ValueError):
                    bench.audit(path)

    def test_changing_checker_across_rounds_is_inconsistent_even_with_recomputed_proof(self):
        rows = tape()
        first = next(x for x in rows if x.get("arm") == "bolt")
        first["artifact"]["receipt"] = proof(*texts(first["cycle"]), "b"*64)
        validate(first)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "changed.jsonl"
            path.write_bytes(serialize(rows))
            with self.assertRaises(ValueError):
                bench.audit(path)

    def test_command_uses_only_private_work_and_readonly_driver_binds(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = root / "bh"
            for path in (binary, root/"worker"):
                path.touch()
            argv = bench.command("bolt", binary, None, root, 1)
            self.assertIn("--clearenv", argv)
            self.assertIn("--unshare-all", argv)
            self.assertIn("--new-session", argv)
            self.assertEqual(argv[argv.index("--cap-drop")+1], "ALL")
            for target in ("/work", "/tmp", "/home"):
                self.assertEqual(argv[argv.index(target)-1], "--tmpfs")
            self.assertNotIn("--bind", argv)
            self.assertEqual(argv[argv.index("/contract/counts.json")-2], "--ro-bind")
            self.assertEqual(argv[argv.index("--")+1:],
                             [str(bench.setup.PYTHON), "-ISB", "/measure", "bolt", "1", "/app/bh"])


if __name__ == "__main__":
    unittest.main()
