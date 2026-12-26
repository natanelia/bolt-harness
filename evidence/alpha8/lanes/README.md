# Preserve the surviving link and the caller’s snapshot

Linux x86-64 · Bolt 5.0.0-alpha.8 · [Six fixed cases](../../../tests/fixtures/lanes/acceptance.json)

Removing B from AB, AC and BA must leave AC. The original list must still contain all three links. The test catches a stale AB, deletion of the surviving AC and mutation of the original list.

| Input | Observation |
| --- | --- |
| [Clear every link](clear.jsonl) | Failed four of six. The remaining AC was lost. |
| [Change the input in place](mutate.jsonl) | Failed four of six. The caller's list changed. |
| [Two scripted candidates](scripted.jsonl) | Rejected the first edit. All six checks supported the second. |
| [Correct external patch](correct.jsonl) | Independently checked the same base, resulting revision and patch. All six passed. |
| [Stale revision](stale.jsonl) | Stopped without launching a guest. |

The [scripted task](scripted.trace.jsonl) took 30.593 seconds. Its longest single stage was the baseline at 12.801 seconds. Checking the rejected patch took another 11.750 seconds. The [external patch](correct.trace.jsonl) took 16.390 seconds. Startup and attachment occupied 20.916 and 10.910 seconds across the two paths respectively, within the reported totals. The same host was also building other targets. These are single observations. The scripted choices used no paid model. Human review remains open.

From the source root, replay the observations without executing code from the fixture.

```sh
python3 -EsB scripts/audit_lanes.py evidence/alpha8/lanes
```

Supply `--binary /absolute/path/to/bh` to compare against your Linux x86-64 build. A new capture requires the approved [offline guest](../../../docs/RUNNER.md) and a fresh output directory.

```sh
python3 -EsB scripts/check_lanes.py /absolute/path/to/bh --out /tmp/bolt-lanes-new
```
