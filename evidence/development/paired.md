# Why the tree reader stays serial

An [earlier experiment](read-ahead.md) parked the controller while helpers read files. This follow-up puts the controller to work on half the files. One helper reads the other half. Each can hold up to 32 small files in 64 KiB. The controller checks results in path order, preserving both full walks and the same revision. An item that does not fit falls back to the ordinary reader and incurs an extra open.

Across three synthetic trees, the new reader won 70 of 300 pairs. Median elapsed time got worse on all three. The largest tree took **48 ms longer** at the median, even though the child CPU counter went down by 28 ms. A typical run there had 477 voluntary context switches, up from five. This is evidence against adding the helper on this machine. The counters cannot establish how much of the delay is scheduling, storage or the extra work of coordinating batches.

| Files × bytes | Serial p50 / p95 ms | Paired p50 / p95 ms | Child CPU p50 ms, serial → paired | Max RSS p50 KiB, serial → paired | Paired wins |
| --- | ---: | ---: | ---: | ---: | ---: |
| [1,024 × 512](parallel-1024-512.jsonl) | 40.23 / 82.27 | 44.85 / 79.51 | 38.13 → 33.05 | 3,788 → 3,900 | 38 / 100 |
| [1,024 × 8,192](parallel-1024-8192.jsonl) | 75.67 / 109.42 | 86.61 / 131.74 | 73.98 → 72.06 | 3,788 → 3,900 | 21 / 100 |
| [8,192 × 512](parallel-8192-512.jsonl) | 235.33 / 311.09 | 283.39 / 372.61 | 233.59 → 205.28 | 3,788 → 3,898 | 11 / 100 |

These Linux x86-64 trials used four CPUs of quota on a Xeon Platinum 8573C. A fresh executable searched a recently written tree in each run. Each pair used randomized order after one warm-up pair. Eight literals produced seven locations and one absence. The revision, locations and final tree fingerprint agreed. Timings include process startup. Reported maximum RSS is a process estimate. Two low-frequency terminal retention probes shared the machine. No inference, project execution or network was involved.

## Reproduce

Use two fresh build directories from `84d58e5` and apply [the prototype](../../experiments/search/paired.patch) to the second. Both use `cargo zigbuild --offline --locked --release --features checkpoint --target x86_64-unknown-linux-musl`. Keep the target directories separate when switching between archived revisions. The source fingerprints embedded in the measured executables match those inputs. From the current tree, set `SERIAL` and `PAIR` to their executable paths and run each dimension above.

```sh
python3 -EsB scripts/bench_tree.py "$PAIR" --control "$SERIAL" \
  --files 8192 --width 512 --cycles 100 --counters --out trial.jsonl
python3 -EsB scripts/audit_reader.py trial.jsonl
python3 -EsB scripts/audit_reader.py evidence/development/parallel-*.jsonl
```
