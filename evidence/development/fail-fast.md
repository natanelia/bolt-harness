# Stopping a rejected group at a file boundary

Both scripted repairs needed three fewer guest starts. The third candidate passed all three files. The two earlier candidates stopped after the first and second files respectively when `--fail-fast` was enabled. Replaying all twenty task journals preserved the check results, launch counts and private revisions without another execution.

| Python action | Full starts | Opt-in starts | Full seconds | Opt-in seconds |
|---|---:|---:|---:|---:|
| Repair including failed attempts | 12 | 9 | 89.355 | 65.412 |
| Recheck clear-all with one more test | 8 | 6 | 61.916 | 42.436 |
| Recheck unchanged behavior | 6 | 4 | 47.202 | 22.967 |
| Recheck with opposite setting | 6 | 6 | 50.778 | 35.796 |
| Check external diff | 6 | 4 | 55.994 | 25.264 |
| Total | 38 | 29 | 305.244 | 191.875 |

| JavaScript action | Full starts | Opt-in starts | Full seconds | Opt-in seconds |
|---|---:|---:|---:|---:|
| Repair including failed attempts | 12 | 9 | 149.826 | 114.964 |
| Recheck clear-all with one more test | 8 | 6 | 105.544 | 83.562 |
| Recheck unchanged behavior | 6 | 4 | 86.671 | 55.826 |
| Recheck with opposite setting | 6 | 6 | 80.212 | 82.047 |
| Check external diff | 6 | 4 | 113.570 | 63.149 |
| Total | 38 | 29 | 535.824 | 399.548 |

Each arm starts with a function that drops outgoing edges from B and leaves stale incoming edges. Four session decisions inspect the source and submit three private candidates. The first keeps every link. The second clears every link. The third filters both endpoints. The ordered witnesses require removing AB, preserving AC and removing BA. The expanded contract adds BB. The external diff keeps every link.

All baselines run in full. Stopping on rejection requires a complete file with an identified failing assertion. Earlier evidence is protected. Switching the setting on recheck forces both sides to cover the entire inventory. A missing check is unavailable. The checker records exactly which files it omitted. Each accepted result has fresh evidence for the complete group. The script checks these properties against the receipt, replay, effect sequences, durations and the original checkout.

## Measurement limits

One observation per cell on a shared Linux x86-64 Xeon 8573C host with four CPU equivalents and a 16 GiB memory limit. Each start runs the pinned offline Linux guest in software emulation through rootless Docker with VFS storage. Tasks use a task launcher except for the extended group and external diff, which use a group launcher and individual starts respectively. The normal arm ran first for Python and second for JavaScript. Columns follow the parent repair, including when its option is inverted.

Elapsed time covers a fresh command through exit. Fixture generation, subsequent inspection, recovery and human review are separate. No paid inference, live account or external grading. The same six starts in the Python control varied by nearly 15 seconds. These observations support the reduced work count. More trials on other projects and machines are needed to estimate speed reliably. Keep the setting optional.

## Repeat the audit

[Recorded attempts](fail-fast.jsonl) from binary `69674ccbfaf94d01832c31788c1af2db9b53b3fabc94130897a7d3ff7f654792` built from `962e769`. The [driver](../../scripts/check_fail_fast.py) also accepts a path to a binary configured with that guest and a fresh `--out` path to run the experiment again.

```sh
python3 -EsB scripts/check_fail_fast.py --audit evidence/development/fail-fast.jsonl
python3 -EsB -m unittest discover -s scripts -p test_fail_fast.py
```
