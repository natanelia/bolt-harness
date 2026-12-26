# Directory reader comparison

**Decision.** Keep the existing bounded reader in alpha.8. A per-worker buffer helped on large directories. The improvement fell short of the [efficiency promotion criterion](../../../../docs/PRD.md#11-release-criteria-and-build-order), and CPU time rose on the repeat. Adding another worker made the main workload worse.

For the [navigation pilot](README.md) the newest 10,000 task journals and checkpoints were all genuine. These follow-up trials isolate the cost of selecting the ten newest records. Only the ten visible tasks and their matching checkpoints per store are real. Older candidates are regular empty files with valid filenames and lower modification ranks. All three builds re-authorize and read each visible record. The fixture puts the source out of reach before measurement. It checks both executable and checker IDs, output rows and a full before/after store manifest.

Each data set uses 200 balanced pairs per row with an excluded warm-up for both executables. Each launch runs in a new process on the same warm directory. Paired ratios divide the candidate's time by its matched control time. A ratio below 1 favors the candidate. The wall columns are standalone percentiles in milliseconds. CPU covers user and system time in the reaped child. Setup and manifest checks are separate. For a mixed store N includes N task journals and N one-turn checkpoints. The count for a journals-only store is N.

| Trial | N | Command | Control p50 / p95 | Candidate p50 / p95 | Median paired wall ratio | Median paired CPU ratio |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| [Small](cursor-100.json) | 100 | tasks alone | 6.12 / 11.13 | 6.22 / 12.90 | 1.015 | 1.047 |
| [Small](cursor-100.json) | 100 | tasks, mixed | 6.50 / 12.90 | 6.76 / 10.96 | 1.034 | 1.008 |
| [Small](cursor-100.json) | 100 | sessions, mixed | 7.17 / 11.96 | 6.90 / 11.48 | 1.018 | 1.027 |
| [Medium](cursor-1k.json) | 1,000 | tasks alone | 9.03 / 15.44 | 8.89 / 14.38 | 1.039 | 0.994 |
| [Medium](cursor-1k.json) | 1,000 | tasks, mixed | 9.74 / 15.91 | 9.51 / 15.41 | 1.009 | 1.012 |
| [Medium](cursor-1k.json) | 1,000 | sessions, mixed | 10.38 / 16.05 | 10.43 / 16.17 | 1.008 | 1.004 |
| [First](cursor-10k.json) | 10,000 | tasks alone | 24.81 / 38.73 | 21.32 / 32.51 | 0.860 | 1.005 |
| [First](cursor-10k.json) | 10,000 | tasks, mixed | 31.81 / 47.30 | 27.29 / 40.32 | 0.858 | 0.991 |
| [First](cursor-10k.json) | 10,000 | sessions, mixed | 32.47 / 57.02 | 28.14 / 40.75 | 0.866 | 0.959 |
| [Repeat](cursor-confirm.json) | 10,000 | tasks alone | 25.15 / 36.34 | 22.02 / 30.64 | 0.874 | 0.976 |
| [Repeat](cursor-confirm.json) | 10,000 | tasks, mixed | 31.47 / 45.24 | 27.70 / 42.02 | 0.903 | 1.019 |
| [Repeat](cursor-confirm.json) | 10,000 | sessions, mixed | 32.81 / 44.55 | 28.92 / 42.19 | 0.905 | 1.060 |
| [Fourth worker](four-v-cursor.json) | 10,000 | tasks alone | 22.53 / 36.71 | 22.14 / 33.98 | 0.939 | 1.031 |
| [Fourth worker](four-v-cursor.json) | 10,000 | tasks, mixed | 27.94 / 41.81 | 29.07 / 40.26 | 1.024 | 1.075 |
| [Fourth worker](four-v-cursor.json) | 10,000 | sessions, mixed | 30.04 / 43.33 | 30.02 / 47.94 | 1.025 | 1.095 |

All 3,000 measured pairs completed. One synthetic family, host load and the placement of names on disk limit generalization. The smaller cases are noisy. Setup in the second large trial was 12.22 s versus 4.59 s in the first, despite nominally identical parameters. This compares navigation only. No inference, billing or code execution was involved.

## Reproduce

Use separate clean source directories at `c6b0941` with the exact Linux toolchain from the [build guide](../../../../docs/BUILD.md). Build the control unchanged. In the second directory apply [cursor.patch](../../../../experiments/sessions/reader/cursor.patch). For the final comparison, compare that result with a third clean copy containing only [four.patch](../../../../experiments/sessions/reader/four.patch). Each patch is relative to the control. The last variant keeps the 16 KiB main buffer and adds up to three 8 KiB helpers for a total of 40 KiB. Its source comment misstates the main buffer as 8 KiB. The original patch is preserved so the measured build can be reproduced.

The [driver](../../../../scripts/bench_history_candidates.py) uses Python 3.11+ on Linux. Set `CONTROL` and `CANDIDATE` to the resulting executables. The default output above uses 200 pairs per shape. A separate pass checks every archived report offline.

```sh
cargo zigbuild --offline --locked --release --bin bh --features checkpoint --target x86_64-unknown-linux-musl -j 3
python3 -ISB scripts/bench_history_candidates.py --control "$CONTROL" --candidate "$CANDIDATE" --names 10000 --pairs 200 --out trial.json
dir=evidence/development/terminal/session-window
for name in cursor-100 cursor-1k cursor-10k cursor-confirm four-v-cursor
do
  python3 -ISB scripts/bench_history_candidates.py --audit "$dir/$name.json"
done
```
