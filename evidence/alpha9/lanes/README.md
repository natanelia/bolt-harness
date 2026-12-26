# Keep AC when B disappears

Linux x86-64 · Bolt 5.0.0-alpha.9 · [Six frozen examples](../../../tests/fixtures/lanes/acceptance.json)

Removing B from AB, AC and BA must return AC. The caller’s original list must retain all three links. That second requirement distinguishes a correct return value from a destructive edit.

| Input | Result |
| --- | --- |
| [Delete every link](clear.jsonl) | Failed four examples, including the one that requires AC. |
| [Change the list in place](mutate.jsonl) | Failed four examples, including the snapshot check. |
| [Scripted repair](scripted.jsonl) | The first edit failed. The second met all six requirements. |
| [Correct external diff](correct.jsonl) | The independent checker reached the same candidate and checked all six examples. |
| [Stale revision](stale.jsonl) | Stopped before starting a guest. |

## What took time

On the [scripted path](scripted.trace.jsonl) the baseline took 4.450 s, the longest individual stage. Checking the rejected edit cost another 4.078 s. The first eligible result appeared after 12.601 s and the task ended at 12.604 s. For the [external patch](correct.trace.jsonl), the candidate check took 4.887 s, the first eligible result appeared at 9.779 s and the task ended at 9.782 s.

| Delivery | Fresh guests | Create | Start to exit | QEMU wall time | Peak QEMU RSS | Peak sampled controller PSS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Scripted | 3 | 3.054 s | 8.693 s | 7.100 s | 176,376 KiB | 2,402 KiB |
| External | 2 | 2.595 s | 6.662 s | 5.507 s | 176,012 KiB | 2,362 KiB |

[Guest timings](carrier.json) split container creation from attached execution. The latter includes QEMU. The emulator already accounts for guest memory. These are individual process readings. The aggregate workload peak is unknown.

Creation accounts for 24.2% and 26.5% of the two elapsed times. A 15% reduction in total time from creation alone would require cutting creation time by 61.9% and 56.5%, respectively, holding other intervals fixed. These single observations cannot measure a speedup over a previous release. The scripted choices used no paid model. Both results await human review.

## Check the record

From the package root on Linux with Python 3.11+, replay the [recorded tasks](report.json) and independently sum the intervals. These commands do not run project code.

```sh
python3 -EsB scripts/audit_lanes.py evidence/alpha9/lanes
python3 -EsB scripts/analyze_carrier.py evidence/alpha9/lanes --release alpha.9
```

Add `--binary /path/to/bh` to check the executable as well. A fresh collection requires the matching [offline Linux guest](../../../docs/RUNNER.md), the frozen build and an unused output directory.

```sh
python3 -EsB scripts/check_lanes.py /path/to/bh --out lanes-new
python3 -EsB scripts/analyze_carrier.py lanes-new --binary /path/to/bh --release alpha.9
```
