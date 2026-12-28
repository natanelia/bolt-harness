"""Synthetic grade and accounting controls. Never open a client, peer or model."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock

import report_transfer10 as lab


def sample(arm, stage="inference"):
    bolt = arm.startswith("bolt-")
    config = dict(seconds=240, edits=2, decisions=4, context=16384, max_tokens=4096,
                  model=lab.MODEL, cpu=[2, 3], batch_tokens=512, threads=2, request_seconds=150,
                  reuse_prefix=False, temperature=0, limits=dict(seconds=240, max_model_calls=4, max_changes=2))
    if bolt:
        config.update(arm=arm[5:], scripted=stage == "scripted")
    else:
        config["form"] = stage
    records = []
    for i, (case, task) in enumerate(lab.ORDER):
        exact = stage != "inference" or i < 3
        row = dict(case=case, task=task, status="ok" if exact else "incomplete")
        if bolt:
            row["grade"] = dict(exact_patch=task == "fix", delivered=exact)
            row["usage"] = dict(local_requests=2, reported_turns=1, input_tokens=120, output_tokens=48)
            records.append(dict(observation=row, peer_launch_us=5, total_us=14))
        else:
            row.update(grade=dict(exact=exact), elapsed_us=9, turns=[dict(input_tokens=120, output_tokens=48), {}])
            records.append(row)
    return dict(config=config, setup_us=5), records


class TransferTests(TestCase):
    def test_charge_every_attempt_and_keep_missing_usage(self):
        for arm in lab.ADAPTERS:
            head, records = sample(arm)
            rows = lab.align(arm, "inference", head, records)
            outcome = lab.result(arm, head, records, rows)
            self.assertEqual(outcome["exact_answers"], 1)
            self.assertEqual(outcome["exact_saves"], 2)
            self.assertEqual(outcome["saved_or_answered"], [True] * 3 + [False] * 5)
            self.assertEqual(outcome["requests"], 16)
            self.assertEqual(outcome["unreported"], 8)
            self.assertEqual(outcome["reported_input_tokens"], 960)
            self.assertEqual(outcome["reported_output_tokens"], 384)
            self.assertEqual(outcome["total_us"], 8 * 14 if arm.startswith("bolt-") else 5 + 8 * 9)
            self.assertEqual(outcome["includes_setup_us"], 8 * 5 if arm.startswith("bolt-") else 5)
            self.assertEqual(outcome["status"], {"incomplete": 5, "ok": 3})

    def test_no_usage_and_no_delivery(self):
        for arm in ("bolt-guided", "codex"):
            head, records = sample(arm)
            rows = lab.align(arm, "inference", head, records)
            for row in rows:
                row["grade"].update(delivered=False, exact=False)
                if "usage" in row:
                    row["usage"]["reported_turns"] = 0
                else:
                    row["turns"] = [{}]
            outcome = lab.result(arm, head, records, rows)
            self.assertEqual(outcome["exact_answers"] + outcome["exact_saves"], 0)
            self.assertIsNone(outcome["reported_output_tokens"])
            self.assertIsNone(outcome["reported_input_tokens"])

    def test_only_exact_controls(self):
        for arm in lab.ADAPTERS:
            head, records = sample(arm, "scripted")
            rows = lab.align(arm, "scripted", head, records)
            rows[2]["grade"].update(delivered=False, exact=False)
            with self.assertRaises(ValueError):
                lab.align(arm, "scripted", head, records)
            with self.assertRaises(ValueError):
                lab.align(arm, "inference", head, records)

    def test_order_and_limits(self):
        for arm in lab.ADAPTERS:
            head, records = sample(arm)
            with self.assertRaises(ValueError):
                lab.align(arm, "inference", head, records[::-1])
            for k, value in (("cpu", [1, 2]), ("reuse_prefix", True), ("model", "other"), ("request_seconds", 99)):
                with self.assertRaises(ValueError):
                    lab.align(arm, "inference", dict(config=dict(head["config"], **{k: value})), records)
            head["config"]["limits"]["max_changes"] = 1
            head["config"]["edits"] = 1
            with self.assertRaises(ValueError):
                lab.align(arm, "inference", head, records)

    def test_incomplete_or_linked_data_never_replayed(self):
        with TemporaryDirectory() as temp, mock.patch.object(lab.subprocess, "run") as run:
            path = lab.corpus(Path(temp), "pi", "inference")
            path.write_bytes(b"{}")
            with self.assertRaises(ValueError):
                lab.audit(path.parent, "pi", "inference")
            sibling = lab.corpus(Path(temp), "pi", "scripted")
            sibling.symlink_to(path)
            with self.assertRaises(ValueError):
                lab.audit(path.parent, "pi", "scripted")
            run.assert_not_called()

    def test_codex_binds_both_prerequisites(self):
        with TemporaryDirectory() as temp, mock.patch.object(lab.subprocess, "run") as run:
            path = lab.corpus(Path(temp), "codex", "inference")
            path.write_bytes(b"{}\n" * 10)
            run.return_value = SimpleNamespace(returncode=1)
            with self.assertRaisesRegex(ValueError, "Replay rejected"):
                lab.audit(path.parent, "codex", "inference")
            cmd = run.call_args.args[0]
            self.assertEqual(cmd[-4:], ["--scripted", path.parent / "codex-scripted.jsonl",
                                       "--tokens", path.parent / "codex-tokenize.jsonl"])
            self.assertEqual(cmd[1], "-ISB")
            self.assertEqual(cmd[2], lab.LAB / "codex-transfer/transfer.py")

    def test_changed_data_fails(self):
        with TemporaryDirectory() as temp, mock.patch.object(lab.subprocess, "run") as run:
            path = lab.corpus(Path(temp), "claude", "inference")
            path.write_bytes(b"{}\n" * 10)
            def change(*args, **kwargs):
                path.write_bytes(b"[]\n" * 10)
                return SimpleNamespace(returncode=0)
            run.side_effect = change
            with self.assertRaisesRegex(ValueError, "Changed during replay"):
                lab.audit(path.parent, "claude", "inference")
