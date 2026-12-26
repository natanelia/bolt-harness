"""Replay protocol controls without executing any CLI or contacting any endpoint."""
from collections import Counter, defaultdict
import hashlib
from pathlib import Path
import tempfile
import unittest

import bench_read_task as bench
from test_read_task_audit import sample


def tape():
    identifier = "b" * 64
    artifact = dict(sha256=identifier, bytes=1)
    tools = {arm: artifact.copy() for arm in bench.ARMS}
    tools["codex"]["package"] = dict.fromkeys(bench.tty.CODEX_PARTS, artifact)
    tools["pi"].update(node=artifact, modules=dict(artifact, entries=1))
    runtime = set(bench.tty.runtime_files(Path("."))) | set(map(str, bench.runtime()))
    drivers = dict.fromkeys(("script", "launcher", "wait4", "bwrap", "bench", "tty",
                             "local", "simulated", "audit"), identifier)
    drivers.update(runtime=dict.fromkeys(runtime, artifact), python="Python 3.13.1",
                   libraries=dict.fromkeys(bench.cli.LIBRARIES, identifier))
    h = dict(schema=bench.SCHEMA, cycles=4, arms=bench.ARMS, seed=bench.SEED, scope=bench.SCOPE,
             protocols=bench.peer.PROTOCOLS, tools=bench.peer.TOOLS, binaries=tools, drivers=drivers,
             versions=dict(bolt="bh 1.0.0", codex="codex-cli 1.0.0", pi="1.0.0",
                           claude="1.0.0 (Claude Code)", node="v20.0.0"),
             prompt_sha256=bench.peer.sha(bench.peer.PROMPT), warmups=1,
             host=dict(machine="x86_64", os="Linux"), start=dict(time_ns=5))
    rows = []
    samples = defaultdict(list)
    for cycle, order in bench.order(h["cycles"]):
        for pos, arm in enumerate(order):
            row = dict(sample(cycle), position=pos, arm=arm, tool=h["tools"][arm], protocol=h["protocols"][arm])
            rows.append(row)
            if cycle:
                samples[arm].append(row)
            else:
                row["maxrss_kib"] = 111
    return [h, *rows, dict(end=dict(time_ns=50), summary=bench.summary(samples))]


def serialize(data):
    prefix = b"".join(map(bench.cli.encode, data[:-1]))
    return prefix + bench.cli.encode(dict(data[-1], records_sha256=hashlib.sha256(prefix).hexdigest()))


class ReadFixture(unittest.TestCase):
    def test_balanced_four_way_order(self):
        pairs, positions = Counter(), Counter()
        for cycle, arms in bench.order(100):
            self.assertEqual(set(arms), set(bench.ARMS))
            if cycle:
                positions.update(enumerate(arms))
                pairs.update(zip(arms, arms[1:]))
        self.assertEqual((len(positions), set(positions.values())), (16, {25}))
        self.assertEqual((len(pairs), set(pairs.values())), (12, {25}))

    def test_recompute_after_reframing(self):
        with tempfile.TemporaryDirectory() as d:
            file = Path(d)/"task.jsonl"
            complete = serialize(tape())
            file.write_bytes(complete)
            header, stats = bench.audit(file)
            self.assertEqual(header["cycles"], 4)
            self.assertEqual(stats["bolt"]["maxrss_kib"], dict(n=4, p50=4096, p95=4096))
            for modified in (complete[:-1], complete+b"\n", complete.replace(b"4096", b"4097", 1)):
                file.write_bytes(modified)
                with self.assertRaises(ValueError):
                    bench.audit(file)
            for corrupt in (
                    lambda x: x[0].update(cycles=2),
                    lambda x: x[0]["drivers"]["runtime"].clear(),
                    lambda x: x[0].update(prompt_sha256="0"*64),
                    lambda x: x.pop(1),
                    lambda x: x.insert(3, x[2]),
                    lambda x: x[5].update(cycle=0),
                    lambda x: x[-1]["summary"]["pi"]["wall_ns"].update(p50=1)):
                rows = tape()
                corrupt(rows)
                file.write_bytes(serialize(rows))
                with self.assertRaises(ValueError):
                    bench.audit(file)


if __name__ == "__main__":
    unittest.main()
