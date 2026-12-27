"""Synthetic terminal frames and sample records only. No binaries or PTYs are opened."""
import copy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bench_typing10 as b


def edge(size):
    return {"40x12": 39, "80x24": 79, "120x30": 112}[size]


def text_row(size, text, erase=False):
    # Direct horizontal positioning, including the width cap on wide screens.
    clear = "\x1b[K" if erase else ""
    return (f"\x1b[2m│  \x1b[0m{text}{clear}"
            f"\x1b[{edge(size)}G\x1b[2m│\x1b[0m").encode()


HINT = "\x1b[2mAsk Bolt…\x1b[0m"


def welcome(size):
    rule = "─" * (edge(size) - 2)
    tools = f"/ Commands\x1b[{edge(size)-11}G\x1b[1;38;5;75mEnter ↵\x1b[0m"
    return (b"header\r\n" + b.PASTE +
            f"\x1b[2m╭{rule}╮\x1b[0m\r\r\n".encode() +
            text_row(size, HINT) + b"\r\r\n" + text_row(size, tools) +
            f"\r\r\n╰{rule}╯\r\r\n  Model · project  ? shortcuts\x1b[3A".encode() +
            b"\r\x1b[3C")


def sample(arm):
    row = dict.fromkeys(b.FIELDS, 1)
    row.update(ready_bytes=300, ready_ns=40, user_us=5, system_us=6, cpu_us=11, edit_bytes=5,
               idle_check_ns=b.IDLE_NS, total_bytes=306, observed_lifetime_ns=b.IDLE_NS+100,
               ghost=arm == "candidate")
    return row


def fake():
    sizes = list(b.SIZES)
    rows = [dict(trial=i, size=size, order=order, arms={arm:sample(arm) for arm in order})
            for i, size, order in b.schedule(sizes, 2)]
    return dict(schema=b.SCHEMA, driver=b.digest(b.HERE), before={}, after={},
                sha256=dict(control=b.CONTROL_SHA256, candidate="8"*64),
                samples=rows, plan=b.parameters(2, sizes), summary=b.summarize(rows, sizes, 2))


class Terminal(unittest.TestCase):
    def test_complete_frames_at_each_width(self):
        for size in b.SIZES:
            for arm, data in (("control", b"intro\r\n" + b.OLD), ("candidate", welcome(size))):
                with self.subTest(size=size, arm=arm):
                    ready = b.startup(data, arm, size)
                    self.assertTrue(ready)
                    if arm == "control":
                        output = (b"Q", b"7", b"\x1b[D\x1b[K", b"m", "\rask › \x1b[K".encode())
                    else:
                        first = b"\r" + text_row(size, "Q", True) + b"\r\x1b[4C"
                        clear = b"\r" + text_row(size, HINT, True) + b"\r\x1b[3C"
                        output = (first, b"7", b"\x1b[D \x1b[D", b"m", clear)
                    for block, (_, _, draft) in zip(output, b.STEPS, strict=True):
                        data += block
                        self.assertTrue(b.edited(data, arm, size, ready, draft))

    def test_early_markers_are_not_ready(self):
        self.assertIsNone(b.startup(b.PROMPT, "control", "80x24"))
        self.assertIsNone(b.startup(b.NEW, "candidate", "80x24"))
        full = welcome("80x24")
        for i in range(len(full)):
            self.assertIsNone(b.startup(full[:i], "candidate", "80x24"))
        with self.assertRaises(ValueError):
            b.startup(b.PASTE + b"invalid" + b.NEW, "candidate", "80x24")
        for old, new in ((b"\x1b[3A", b"\x1b[2A"), (b"\x1b[79G", b"\x1b[78G"),
                         ("╰".encode(), b" "), (HINT.encode(), b"")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                b.startup(full.replace(old, new), "candidate", "80x24")

    def test_partial_edits_and_missing_right_border_are_not_done(self):
        size = "120x30"
        data = welcome(size)
        initial = b.startup(data, "candidate", size)
        first = b"\r" + text_row(size, "Q", True) + b"\r\x1b[4C"
        for i in range(len(first)):
            self.assertFalse(b.edited(data + first[:i], "candidate", size, initial, "Q"))
        for bad in (b"\x1b[KQ", first.replace(b"112G", b"111G"), first + b"\x1b[?25l",
                    first + b"\x1b[B!\x1b[A\x1b[D"):
            with self.subTest(bad=bad):
                self.assertFalse(b.edited(data + bad, "candidate", size, initial, "Q"))

    def test_sentinel_cannot_replace_cell_validation(self):
        data = welcome("40x12")
        initial = b.startup(data, "candidate", "40x12")
        for bad in (b"Q", b"\x1b[KX", b"\x1b[KQ\x1b[D", b"\x1b[KQ\x1b[?25l",
                    b"\x1b[KQ\x1b[B!\x1b[A\x1b[D", b"\x1b[KQ\x1b["):
            with self.subTest(bad=bad):
                self.assertFalse(b.edited(data + bad, "candidate", "40x12", initial, "Q"))
        self.assertFalse(b.edited(data + b"\x1b[K", "candidate", "40x12", initial, ""))

    def test_reject_bad_cursor_and_control_sequences(self):
        for extra in (b"\x1b[?1049h", b"\x1b[?1000h", b"\x1b]52;", b"\x1b[2J", b"\x1b[3J",
                      b"\x1b[90C", b"\x1b[0G", b"\x1b[81G", b"\x1b[A", b"\a", b"\xff",
                      b.PASTE, b.END):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                b.image(b.OLD + extra, "80x24")

    def test_input_splits_and_style(self):
        text = welcome("80x24")
        self.assertIsNone(b.image(b.PASTE + "│".encode()[:-1], "80x24"))
        self.assertIsNone(b.image(text + b"\x1b[38;", "80x24"))
        self.assertEqual(b.image(text, "80x24"), b.image(text+b"\x1b[0m", "80x24"))

    def test_measurements_end_at_read_before_screen_validation(self):
        # A split multibyte prompt and split escape. The clock, readiness and reads are synthetic.
        blocks = [b.OLD[:-6], b.OLD[-6:-2], b.OLD[-2:]]
        with patch.object(b, "now", side_effect=[10, 11, 20, 30, 35, 43]), \
                patch.object(b.select, "select", side_effect=[([1], [], [])]*3+[([], [], [])]), \
                patch.object(b.os, "read", side_effect=blocks):
            result = b.receive(1, 9, lambda data:b.startup(data, "control", "80x24"), "ready")
            self.assertEqual(result, (b.OLD, 2, 34))

    def test_timeout_is_not_completion(self):
        with patch.object(b, "now", return_value=2), \
                patch.object(b.select, "select", return_value=([], [], [])):
            with self.assertRaises(TimeoutError):
                b.receive(1, 1, lambda data: False, "bad")


class Reports(unittest.TestCase):
    def test_balanced_paired_launches_and_pilot(self):
        rows = list(b.schedule(b.SIZES, 100))
        self.assertEqual(len(rows), 303)
        for size in b.SIZES:
            arms = [order[0] for i, geometry, order in rows if i and geometry == size]
            self.assertEqual([arms.count(arm) for arm in b.ARMS], [50, 50])
        self.assertEqual(b.distribution(range(1, 101)), dict(p50=50, p95=95, n=100, maximum=100))
        self.assertEqual(b.parameters(100, list(b.SIZES))["launches"], 606)
        self.assertTrue(b.parameters(2, ["40x12"])["pilot"])

    def test_ignored_warmup_and_malformed_records(self):
        report = fake()
        report["samples"][0]["arms"]["control"]["user_us"] += 1000
        report["samples"][0]["arms"]["control"]["cpu_us"] += 1000
        self.assertEqual(b.verify(report), report["summary"])
        for damage in (
            lambda r: r["samples"].pop(),
            lambda r: r["samples"][0]["order"].reverse(),
            lambda r: r["samples"][1]["arms"]["candidate"].update(first_ns=0),
            lambda r: r["samples"][1]["arms"]["candidate"].update(retype_bytes=0),
            lambda r: r["samples"][1]["arms"]["candidate"].update(cpu_us=99),
            lambda r: r["samples"][1]["arms"]["candidate"].update(total_bytes=9999),
            lambda r: r["samples"][1]["arms"]["candidate"].update(pss_ready_kib=True),
            lambda r: r["samples"][1]["arms"]["candidate"].update(observed_lifetime_ns=1),
            lambda r: r["samples"][1]["arms"]["candidate"].update(idle_check_ns=1),
            lambda r: r["samples"][1]["arms"]["candidate"].update(ghost=False),
            lambda r: r["plan"]["ready_hex"].update(candidate=b"\r\x1b[2C".hex()),
            lambda r: r["plan"].update(pilot=False),
            lambda r: r["plan"].update(argv=["chat"]),
            lambda r: r["sha256"].update(control="0"*64),
            lambda r: r["summary"].clear(),
        ):
            invalid = copy.deepcopy(report)
            damage(invalid)
            with self.assertRaises(ValueError):
                b.verify(invalid)


if __name__ == "__main__":
    unittest.main()
