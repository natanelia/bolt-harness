# Search and large-file excerpts

Bolt 5.0.0-alpha.10 · codex-cli 0.172.0-alpha.2 · Linux 6.18.64 x86-64 · INTEL(R) XEON(R) PLATINUM 8573C · 400000 100000 CPU quota and period in µs · 16 GiB cgroup limit

Each condition used a warm file cache and generated ASCII TypeScript. One warm-up preceded 100 randomized rounds. Times show p50 / p95 in ms by nearest rank. Paired cells show the number of rounds with a lower Bolt value and the median of the 100 Bolt-to-control ratios. No model ran.

## Four literal queries

A warm Bolt terminal runs `/find-all` or four separate `/find` commands, including rechecks. Times end at the next prompt. Selection and setup are excluded. Both direct and warm Codex commands run ripgrep 15.2.0 (rev e89fff89ac) with one or four workers. Each path must find the first, middle and final identifiers and confirm one absence. Bolt also checks excerpts and revision continuity. Grouped PSS samples one Bolt process at the prompt.

| Selection | Grouped | Separate | Codex j1 | Codex j4 | Direct j1 | Direct j4 | Grouped PSS in MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [128 KiB · 1 file](find-128-1.jsonl) | 0.724 / 1.411 | 2.232 / 4.024 | 32.595 / 51.325 | 31.865 / 40.374 | 2.565 / 3.491 | 2.683 / 4.504 | 3.797 / 3.797 |
| [8,192 KiB · 1 file](find-8192-1.jsonl) | 10.622 / 17.893 | 27.855 / 41.681 | 37.769 / 55.128 | 38.310 / 60.321 | 6.654 / 9.827 | 6.573 / 10.540 | 3.988 / 3.988 |
| [32,768 KiB · 1 file](find-32768-1.jsonl) | 42.244 / 48.066 | 106.412 / 129.632 | 53.727 / 77.999 | 55.244 / 98.678 | 18.302 / 23.108 | 18.812 / 23.965 | 3.980 / 3.984 |
| [4,096 KiB · 1 file](find-4096-1.jsonl) | 5.580 / 7.258 | 14.859 / 21.238 | 36.183 / 62.022 | 36.203 / 66.436 | 4.738 / 6.565 | 4.732 / 6.811 | 3.988 / 3.988 |
| [4,096 KiB · 1,024 files](find-4096-1024.jsonl) | 21.539 / 31.918 | 54.522 / 65.886 | 42.112 / 63.237 | 41.620 / 81.731 | 9.210 / 14.188 | 9.508 / 14.055 | 3.859 / 3.887 |
| [4,096 KiB · 8,192 files](find-4096-8192.jsonl) | 117.350 / 155.972 | 297.301 / 366.195 | 88.175 / 130.618 | 66.792 / 88.251 | 50.928 / 63.619 | 32.399 / 44.024 | 3.812 / 3.816 |

| Grouped vs | Separate | Codex j1 | Codex j4 | Direct j1 | Direct j4 |
| --- | ---: | ---: | ---: | ---: | ---: |
| [128 KiB · 1 file](find-128-1.jsonl) | 99 · 0.324× | 100 · 0.022× | 100 · 0.023× | 100 · 0.279× | 100 · 0.271× |
| [8,192 KiB · 1 file](find-8192-1.jsonl) | 99 · 0.377× | 100 · 0.277× | 100 · 0.276× | 3 · 1.599× | 4 · 1.575× |
| [32,768 KiB · 1 file](find-32768-1.jsonl) | 100 · 0.387× | 98 · 0.774× | 98 · 0.746× | 3 · 2.285× | 0 · 2.221× |
| [4,096 KiB · 1 file](find-4096-1.jsonl) | 100 · 0.377× | 100 · 0.151× | 100 · 0.154× | 14 · 1.187× | 13 · 1.166× |
| [4,096 KiB · 1,024 files](find-4096-1024.jsonl) | 100 · 0.394× | 98 · 0.504× | 99 · 0.513× | 1 · 2.330× | 1 · 2.265× |
| [4,096 KiB · 8,192 files](find-4096-8192.jsonl) | 100 · 0.396× | 7 · 1.354× | 1 · 1.751× | 1 · 2.347× | 1 · 3.653× |

One launch per condition, in ms, outside the measured rounds.

| Selection | Bolt prompt | Codex initialized |
| --- | ---: | ---: |
| [128 KiB · 1 file](find-128-1.jsonl) | 2.745 | 233.248 |
| [8,192 KiB · 1 file](find-8192-1.jsonl) | 2.563 | 191.627 |
| [32,768 KiB · 1 file](find-32768-1.jsonl) | 2.653 | 168.965 |
| [4,096 KiB · 1 file](find-4096-1.jsonl) | 2.462 | 204.230 |
| [4,096 KiB · 1,024 files](find-4096-1024.jsonl) | 3.112 | 191.927 |
| [4,096 KiB · 8,192 files](find-4096-8192.jsonl) | 5.495 | 204.087 |

## Eight excerpts from 32 MiB

The [read trial](excerpts.jsonl) checks 2,048 bytes across eight disjoint four-line excerpts. A fresh Bolt command includes source screening, recheck, JSON decoding and range validation. The same /usr/bin/sed (GNU sed) 4.9 command runs directly and through warm Codex. Codex initialization took 189.852 ms once outside these timings.

| Path | Elapsed ms | Bolt lower · ratio |
| --- | ---: | ---: |
| bolt | 40.984 / 54.265 | — |
| sed | 37.509 / 46.811 | 17 · 1.085× |
| codex | 71.966 / 121.043 | 99 · 0.558× |

Bolt observation used 25.437 / 31.793 ms and recheck used 11.973 / 14.063 ms, both included above.

## Separate child memory trial

A [second run](read-peak.jsonl) uses the same excerpts and two Bolt releases. Linux `wait4` records peak RSS and CPU time of each freshly launched child. It excludes the launcher and reports no memory measurements for Codex or sed. Peak RSS counts shared resident pages in full.

| Build | Child ms | CPU ms | Peak RSS in KiB |
| --- | ---: | ---: | ---: |
| 5.0.0-alpha.10 | 39.460 / 55.674 | 39.232 / 54.987 | 3500 / 3504 |
| 5.0.0-alpha.9 | 36.100 / 53.327 | 35.890 / 53.155 | 3980 / 3984 |

| 5.0.0-alpha.10 vs 5.0.0-alpha.9 | Child time | CPU time | Peak RSS |
| --- | ---: | ---: | ---: |
| Lower · ratio | 30 · 1.062× | 29 · 1.063× | 100 · 0.879× |

## Three concurrent readers on 8,192 files

The same randomized rounds include one additional command, `/find-all --parallel`. Each invocation reported all 8,192 files in both passes. The default grouped path above still uses one reader. This comparison counts elapsed time and prompt PSS. It does not measure the readers' combined CPU time, which can rise with parallelism.

Parallel elapsed p50 / p95 was 65.523 / 96.196 ms. PSS at the next prompt was 3.816 / 3.820 MiB.

| Compared with | Parallel lower out of 100 | Median paired ratio |
| --- | ---: | ---: |
| Default grouped | 96 | 0.566× |
| Codex with four workers | 56 | 0.994× |
| Direct ripgrep with four workers | 1 | 2.064× |
