"""Synthetic replay and wire tests. These fixtures are not performance samples."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import bench_flood_chat as f


def simulated(index, mib=32):
    total = mib * f.PER_MIB
    pause = total // 2 + 256
    hold = 70_000_000

    def stamp(frame):
        return frame * 12_500 + (hold if frame > pause else 0)

    key, start = total // 8, total // 4
    points = dict(key=key, echo=key+2, clear=key+3, empty=key+4, submit=start, visible=start+160,
                  returned=start+168, submit_stop=total//2, xoff=pause, restored=pause+2,
                  edit=pause+4, edited=pause+6, discard=pause+8, cleared=pause+10)
    times = {k: [stamp(v) + 100, v] for k, v in points.items()}
    off = times["xoff"][0]
    times.update(answer=[times["submit"][0]+1_000_000, None],
                 ready=[times["submit_stop"][0]+1_000_000, None], stop=[off+27_000_000, pause],
                 gone=[off+41_000_000, None], xon=[off+hold, pause])
    memory = dict(Rss=6000, Pss=3300, Pss_Anon=2200, Pss_File=1100, Pss_Shmem=0, SwapPss=0,
                  fds=8, threads=2, approx_hwm_kib=6200)
    receipts = {s: dict(f.expected(s), task=f.sha(f"{index}-{s}".encode())) for s in ("answered", "cancelled")}
    return dict(index=index, frames=total, chat_bytes=1280, received_bytes=mib*f.MIB+1280,
                events=times, marks=[stamp(pos) for pos in range(f.PER_MIB, total+1, f.PER_MIB)],
                active=memory.copy(), idle=memory, peer_pss_kib=7900, driver_pss_kib=12000,
                receipts=receipts, blocked=off+f.SETTLE_NS+1000, unblocked=off+hold+50_000)


def recording(profile="smoke"):
    cycles, mib = f.PROFILE[profile]
    machine = {"time_ns": 1, "load": [0, 0, 0], "cpu": "simulation", "memory_events": "",
               "memory_limit": None, "memory.current": None, "memory.peak": None,
               "memory.swap.current": None, "memory.pressure": None}
    head = dict(schema=f.SCHEMA, binary=f.lab.sha(Path(__file__)), drivers=f.drivers(), cycles=cycles,
                mib=mib, profile=profile, warmups=1, host="Linux", kernel="simulated", machine="test",
                cpu="test", affinity=[0], python="test", controls=deepcopy(f.controls()),
                first_prompt_ns=1, initial=machine)
    rows = [simulated(i, mib) for i in range(cycles+1)]
    # Exercise the warm-up exclusion with synthetic latency and memory outliers.
    rows[0]["marks"][-1] += 1_000_000_000
    rows[0]["idle"]["Pss"] -= 777
    replay = [(r, f.check_row(r, i, mib, set())) for i, r in enumerate(rows)]
    return [head, *rows, dict(final=machine.copy(), summary=f.summary(replay, cycles))]


def pack(records):
    # Recompute integrity even after tampering to exercise semantic checks.
    prefix = b"".join(f.encode(r) for r in records[:-1])
    return prefix + f.encode(dict(records[-1], digest=f.sha(prefix)))


class Wire(unittest.TestCase):
    def test_fragmented_master_and_visible_text(self):
        data = b"echo" + f.frame(1) + "⚡".encode()
        data += b"".join(f.frame(i) for i in range(2, f.PER_MIB+1)) + f.EMPTY
        probe = f.Frames()
        for offset in range(0, len(data), 4093):
            probe.feed(data[offset:offset+4093], offset)
        self.assertFalse(probe.pending)
        self.assertEqual(probe.text, "echo⚡".encode() + f.EMPTY)
        self.assertEqual(probe.received, f.MIB + len(probe.text))
        self.assertEqual(probe.total, f.PER_MIB)
        self.assertEqual(len(probe.marks), 1)

    def test_corrupt_sequence_and_split_editor_instructions(self):
        block = f.frame(1)
        for data in (f.frame(2), block+block, block[:92]+b"z"+block[92:],
                     b"\x1b[2"+block+b"J", b"\xe2"+block+b"\x9a\xa1", b"x"*(128*1024+1)):
            with self.subTest(prefix=data[:12]), self.assertRaises(ValueError):
                f.Frames().feed(data, 1)

    def test_probe_and_pressure_have_distinct_interleaving_rules(self):
        import probe_pty_echo as probe
        frame = f.frame(1)
        self.assertEqual(probe.render(1, 2048), frame)
        for at in (0, len(frame), 1024):
            wire = frame[:at] + probe.ECHO + frame[at:]
            self.assertEqual(probe.position(wire, frame), at)
            if 0 < at < len(frame):
                with self.assertRaises(ValueError):
                    f.Frames().feed(wire, 0)
        for wire in (frame, frame + probe.ECHO * 2, probe.ECHO + frame[1:], frame + b"?" + probe.ECHO):
            with self.assertRaises(ValueError):
                probe.position(wire, frame)

    def test_partial_frame_is_pending(self):
        probe = f.Frames()
        probe.feed(f.frame(1)[:-1], 1)
        self.assertTrue(probe.pending)
        self.assertEqual(probe.total, 0)
        probe.feed(f.frame(1)[-1:] + b"edit", 2)
        self.assertFalse(probe.pending)
        self.assertEqual(probe.text, b"edit")


class Replay(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "simulation.jsonl"
        self.sample = recording()

    def audit(self, data):
        self.path.write_bytes(data)
        return f.audit(self.path, Path(__file__), "smoke")

    def test_smoke_stays_separate(self):
        with patch("subprocess.Popen", side_effect=AssertionError("Audit started a process")):
            result = self.audit(pack(self.sample))
            self.assertEqual(result["samples"], 2)
            self.assertEqual(result["minimum_interleaved_frames"], dict(key=2, answer=160, edit=2))
            intervals = result["intervals_ns"]
            self.assertEqual(intervals["key_to_echo"]["p95"], 25_000)
            self.assertEqual(intervals["send_to_answer"]["p50"], 1_000_000)
            self.assertEqual(intervals["paused"]["maximum"], 70_000_000)
            self.assertEqual(intervals["slowest_mib"]["maximum"], 6_400_000)
            self.assertEqual(result["retained_delta"]["Pss"], 777)
            self.assertEqual(result["flags"], [])
            with self.assertRaises(ValueError):
                f.audit(self.path)
            with self.assertRaises(ValueError):
                f.audit(self.path, f.HERE, "smoke")

    def test_simulated_full_profile(self):
        self.path.write_bytes(pack(recording("full")))
        result = f.audit(self.path)
        self.assertEqual(result["intervals_ns"]["flood"], dict(n=100, p50=3_270_000_000,
                                                              p95=3_270_000_000, maximum=3_270_000_000))

    def test_malformed_or_unfinished_capture(self):
        data = pack(self.sample)
        for broken in (b"", data[:-1], data+b"\n", b"x"*33000+b"\n",
                       b'{"a":1,"a":1}' + b"\n" + data,
                       data.replace(b'"cpu":"test"', b'"cpu":"next"', 1),
                       pack([*self.sample[:-1], {"failed": 2, "kind": "ValueError"}])):
            with self.subTest(length=len(broken)), self.assertRaises(ValueError):
                self.audit(broken)

    def test_rejects_changed_evidence_despite_recomputed_hash(self):
        mutations = (
            lambda head, row, tail: head["affinity"].append(0),
            lambda head, row, tail: head["drivers"].pop(f.HERE.name),
            lambda head, row, tail: head["controls"]["scope"][0].update(editable=True),
            lambda head, row, tail: row.update(index=True),
            lambda head, row, tail: row.update(received_bytes=1),
            lambda head, row, tail: row["events"].pop("visible"),
            lambda head, row, tail: row["events"]["echo"].__setitem__(1, row["events"]["key"][1]),
            lambda head, row, tail: row["events"]["gone"].__setitem__(0, 1),
            lambda head, row, tail: row["events"]["ready"].__setitem__(1, 500),
            lambda head, row, tail: row["events"]["edited"].__setitem__(1, row["events"]["edit"][1]),
            lambda head, row, tail: row["events"]["stop"].__setitem__(0, row["events"]["xoff"][0]+1),
            lambda head, row, tail: row.update(blocked=row["events"]["xoff"][0]+f.SETTLE_NS-1),
            lambda head, row, tail: row.update(unblocked=row["events"]["xon"][0]-1),
            lambda head, row, tail: row["marks"].pop(),
            lambda head, row, tail: row["marks"].__setitem__(2, row["marks"][1]),
            lambda head, row, tail: row["active"].update(Pss=0),
            lambda head, row, tail: row["receipts"].pop("cancelled"),
            lambda head, row, tail: row["receipts"]["cancelled"].update(exit=0),
            lambda head, row, tail: row["receipts"]["answered"].update(task=f.sha(b"0-answered")),
            lambda head, row, tail: row["receipts"]["answered"]["references"][0].update(revision="old"),
            lambda head, row, tail: tail["final"].pop("cpu"),
            lambda head, row, tail: tail["summary"]["intervals_ns"]["flood"].update(p95=1),
        )
        for mutate in mutations:
            with self.subTest(line=mutate.__code__.co_firstlineno), self.assertRaises(ValueError):
                altered = deepcopy(self.sample)
                mutate(altered[0], altered[2], altered[-1])
                self.audit(pack(altered))

    def test_misses_remain_reportable(self):
        rows = self.sample[1:-1]
        rows[-1]["marks"][-1] += f.PAUSE_LIMIT
        rows[-1]["idle"].update(Pss=6200, Rss=6500, fds=9)
        replay = [(r, f.check_row(r, i, 32, set())) for i, r in enumerate(rows)]
        self.sample[-1]["summary"] = f.summary(replay, 2)
        self.assertEqual(self.audit(pack(self.sample))["flags"],
                         ["pressure_stall", "retained_pss", "retained_descriptors"])


if __name__ == "__main__":
    unittest.main()
