# Search and large-file excerpts

Bolt 5.0.0-alpha.12 · codex-cli 0.172.0-alpha.2 · Linux 6.18.64 x86-64 · INTEL(R) XEON(R) PLATINUM 8573C · 400000 100000 CPU quota and period in µs · 16 GiB cgroup limit

Each condition used a warm file cache and generated ASCII TypeScript. One warm-up preceded 100 randomized rounds. Times show p50 / p95 in ms by nearest rank. Paired cells show the number of rounds with a lower Bolt value and the median of the 100 Bolt-to-control ratios. No model ran.

## Four literal queries

A warm Bolt terminal runs `/find-all` or four separate `/find` commands, including rechecks. Times end at the next prompt. Selection and setup are excluded. Both direct and warm Codex commands run ripgrep 15.2.0 (rev e89fff89ac) with one or four workers. Each path must find the first, middle and final identifiers and confirm one absence. Bolt also checks excerpts and revision continuity. Grouped PSS samples one Bolt process at the prompt.

| Selection | Grouped | Separate | Codex j1 | Codex j4 | Direct j1 | Direct j4 | Grouped PSS in MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [128 KiB · 1 file](find-128-1.jsonl) | 0.826 / 2.661 | 2.271 / 5.653 | 41.773 / 100.985 | 40.742 / 87.371 | 2.962 / 5.443 | 2.945 / 10.197 | 3.793 / 3.793 |
| [8,192 KiB · 1 file](find-8192-1.jsonl) | 10.822 / 15.364 | 29.261 / 40.686 | 44.726 / 91.401 | 43.465 / 103.876 | 6.993 / 12.357 | 6.970 / 9.874 | 3.922 / 3.922 |
| [32,768 KiB · 1 file](find-32768-1.jsonl) | 44.217 / 69.411 | 116.557 / 170.747 | 61.470 / 114.959 | 64.265 / 123.191 | 21.063 / 36.828 | 21.632 / 37.776 | 3.926 / 3.926 |
| [4,096 KiB · 1 file](find-4096-1.jsonl) | 5.497 / 9.662 | 15.647 / 27.882 | 42.864 / 80.450 | 44.280 / 110.652 | 4.989 / 14.502 | 5.235 / 12.952 | 3.918 / 3.918 |
| [4,096 KiB · 1,024 files](find-4096-1024.jsonl) | 22.743 / 39.377 | 73.980 / 131.320 | 49.814 / 93.796 | 47.594 / 87.502 | 10.447 / 23.067 | 10.368 / 23.759 | 3.805 / 3.805 |
| [4,096 KiB · 8,192 files](find-4096-8192.jsonl) | 124.046 / 172.612 | 338.914 / 446.289 | 95.299 / 157.170 | 71.056 / 113.101 | 53.515 / 90.902 | 31.750 / 57.576 | 3.926 / 3.930 |

| Grouped vs | Separate | Codex j1 | Codex j4 | Direct j1 | Direct j4 |
| --- | ---: | ---: | ---: | ---: | ---: |
| [128 KiB · 1 file](find-128-1.jsonl) | 94 · 0.387× | 100 · 0.020× | 100 · 0.021× | 94 · 0.282× | 96 · 0.287× |
| [8,192 KiB · 1 file](find-8192-1.jsonl) | 98 · 0.374× | 100 · 0.243× | 100 · 0.246× | 8 · 1.573× | 2 · 1.601× |
| [32,768 KiB · 1 file](find-32768-1.jsonl) | 99 · 0.381× | 91 · 0.730× | 95 · 0.704× | 1 · 2.195× | 3 · 2.096× |
| [4,096 KiB · 1 file](find-4096-1.jsonl) | 99 · 0.359× | 100 · 0.134× | 100 · 0.131× | 36 · 1.088× | 37 · 1.064× |
| [4,096 KiB · 1,024 files](find-4096-1024.jsonl) | 99 · 0.333× | 98 · 0.462× | 97 · 0.473× | 3 · 2.184× | 4 · 2.246× |
| [4,096 KiB · 8,192 files](find-4096-8192.jsonl) | 100 · 0.366× | 17 · 1.255× | 3 · 1.703× | 3 · 2.309× | 0 · 3.816× |

One launch per condition, in ms, outside the measured rounds.

| Selection | Bolt prompt | Codex initialized |
| --- | ---: | ---: |
| [128 KiB · 1 file](find-128-1.jsonl) | 2.368 | 232.906 |
| [8,192 KiB · 1 file](find-8192-1.jsonl) | 2.602 | 226.212 |
| [32,768 KiB · 1 file](find-32768-1.jsonl) | 3.939 | 265.157 |
| [4,096 KiB · 1 file](find-4096-1.jsonl) | 5.296 | 400.443 |
| [4,096 KiB · 1,024 files](find-4096-1024.jsonl) | 4.699 | 210.605 |
| [4,096 KiB · 8,192 files](find-4096-8192.jsonl) | 3.597 | 178.712 |

## Eight excerpts from 32 MiB

The [read trial](excerpts.jsonl) checks 2,048 bytes across eight disjoint four-line excerpts. A fresh Bolt command includes source screening, recheck, JSON decoding and range validation. The same /usr/bin/sed (GNU sed) 4.9 command runs directly and through warm Codex. Codex initialization took 278.668 ms once outside these timings.

| Path | Elapsed ms | Bolt lower · ratio |
| --- | ---: | ---: |
| bolt | 41.675 / 57.277 | — |
| sed | 37.997 / 55.061 | 22 · 1.093× |
| codex | 77.751 / 127.137 | 99 · 0.543× |

Bolt observation used 25.518 / 38.397 ms and recheck used 12.737 / 18.439 ms, both included above.

## Separate child memory trial

A [second run](read-peak.jsonl) uses the same excerpts and two Bolt releases. Linux `wait4` records peak RSS and CPU time of each freshly launched child. It excludes the launcher and reports no memory measurements for Codex or sed. Peak RSS counts shared resident pages in full.

| Build | Child ms | CPU ms | Peak RSS in KiB |
| --- | ---: | ---: | ---: |
| 5.0.0-alpha.12 | 36.556 / 52.889 | 36.168 / 52.774 | 3372 / 3376 |
| 5.0.0-alpha.11 | 36.285 / 51.153 | 35.954 / 49.923 | 3552 / 3556 |

| 5.0.0-alpha.12 vs 5.0.0-alpha.11 | Child time | CPU time | Peak RSS |
| --- | ---: | ---: | ---: |
| Lower · ratio | 50 · 0.999× | 46 · 1.002× | 100 · 0.949× |

## Three concurrent readers on 8,192 files

The same randomized rounds include one additional command, `/find-all --parallel`. Each invocation reported all 8,192 files in both passes. The default grouped path above still uses one reader. This comparison counts elapsed time and prompt PSS. It does not measure the readers' combined CPU time, which can rise with parallelism.

Parallel elapsed p50 / p95 was 70.458 / 134.246 ms. PSS at the next prompt was 3.930 / 3.934 MiB.

| Compared with | Parallel lower out of 100 | Median paired ratio |
| --- | ---: | ---: |
| Default grouped | 94 | 0.595× |
| Codex with four workers | 50 | 1.000× |
| Direct ripgrep with four workers | 2 | 2.182× |
