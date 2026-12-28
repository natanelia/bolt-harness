# Search and large-file excerpts

Bolt 5.0.0-alpha.11 · codex-cli 0.172.0-alpha.2 · Linux 6.18.64 x86-64 · INTEL(R) XEON(R) PLATINUM 8573C · 400000 100000 CPU quota and period in µs · 16 GiB cgroup limit

Each condition used a warm file cache and generated ASCII TypeScript. One warm-up preceded 100 randomized rounds. Times show p50 / p95 in ms by nearest rank. Paired cells show the number of rounds with a lower Bolt value and the median of the 100 Bolt-to-control ratios. No model ran.

## Four literal queries

A warm Bolt terminal runs `/find-all` or four separate `/find` commands, including rechecks. Times end at the next prompt. Selection and setup are excluded. Both direct and warm Codex commands run ripgrep 15.2.0 (rev e89fff89ac) with one or four workers. Each path must find the first, middle and final identifiers and confirm one absence. Bolt also checks excerpts and revision continuity. Grouped PSS samples one Bolt process at the prompt.

| Selection | Grouped | Separate | Codex j1 | Codex j4 | Direct j1 | Direct j4 | Grouped PSS in MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [128 KiB · 1 file](find-128-1.jsonl) | 0.878 / 2.710 | 2.512 / 5.972 | 39.646 / 77.799 | 38.974 / 70.586 | 2.978 / 5.189 | 2.919 / 5.880 | 3.871 / 3.871 |
| [8,192 KiB · 1 file](find-8192-1.jsonl) | 12.344 / 20.148 | 33.485 / 46.768 | 45.578 / 80.706 | 45.598 / 83.072 | 7.118 / 14.596 | 6.999 / 14.446 | 3.992 / 3.992 |
| [32,768 KiB · 1 file](find-32768-1.jsonl) | 46.049 / 58.367 | 120.473 / 162.723 | 65.282 / 93.633 | 65.872 / 96.712 | 22.540 / 35.107 | 22.973 / 35.497 | 3.992 / 3.996 |
| [4,096 KiB · 1 file](find-4096-1.jsonl) | 5.601 / 11.909 | 15.501 / 24.014 | 46.102 / 72.573 | 45.033 / 106.739 | 5.343 / 13.980 | 5.302 / 9.062 | 3.992 / 3.992 |
| [4,096 KiB · 1,024 files](find-4096-1024.jsonl) | 25.228 / 40.692 | 82.680 / 116.163 | 51.433 / 75.052 | 49.227 / 74.461 | 11.072 / 17.934 | 10.871 / 14.574 | 3.922 / 3.949 |
| [4,096 KiB · 8,192 files](find-4096-8192.jsonl) | 124.848 / 188.835 | 335.889 / 454.170 | 105.137 / 183.007 | 83.594 / 149.359 | 62.212 / 92.952 | 35.721 / 54.052 | 3.953 / 3.953 |

| Grouped vs | Separate | Codex j1 | Codex j4 | Direct j1 | Direct j4 |
| --- | ---: | ---: | ---: | ---: | ---: |
| [128 KiB · 1 file](find-128-1.jsonl) | 97 · 0.349× | 100 · 0.022× | 100 · 0.022× | 96 · 0.306× | 97 · 0.297× |
| [8,192 KiB · 1 file](find-8192-1.jsonl) | 100 · 0.371× | 100 · 0.258× | 100 · 0.269× | 6 · 1.695× | 6 · 1.695× |
| [32,768 KiB · 1 file](find-32768-1.jsonl) | 100 · 0.385× | 96 · 0.687× | 94 · 0.672× | 2 · 2.026× | 0 · 1.931× |
| [4,096 KiB · 1 file](find-4096-1.jsonl) | 98 · 0.367× | 100 · 0.128× | 100 · 0.124× | 44 · 1.048× | 33 · 1.113× |
| [4,096 KiB · 1,024 files](find-4096-1024.jsonl) | 100 · 0.316× | 97 · 0.491× | 97 · 0.511× | 2 · 2.338× | 0 · 2.372× |
| [4,096 KiB · 8,192 files](find-4096-8192.jsonl) | 100 · 0.370× | 24 · 1.194× | 8 · 1.584× | 0 · 2.231× | 0 · 3.492× |

One launch per condition, in ms, outside the measured rounds.

| Selection | Bolt prompt | Codex initialized |
| --- | ---: | ---: |
| [128 KiB · 1 file](find-128-1.jsonl) | 5.493 | 399.855 |
| [8,192 KiB · 1 file](find-8192-1.jsonl) | 1.860 | 185.776 |
| [32,768 KiB · 1 file](find-32768-1.jsonl) | 2.689 | 180.378 |
| [4,096 KiB · 1 file](find-4096-1.jsonl) | 5.854 | 398.616 |
| [4,096 KiB · 1,024 files](find-4096-1024.jsonl) | 3.557 | 184.564 |
| [4,096 KiB · 8,192 files](find-4096-8192.jsonl) | 3.210 | 220.827 |

## Eight excerpts from 32 MiB

The [read trial](excerpts.jsonl) checks 2,048 bytes across eight disjoint four-line excerpts. A fresh Bolt command includes source screening, recheck, JSON decoding and range validation. The same /usr/bin/sed (GNU sed) 4.9 command runs directly and through warm Codex. Codex initialization took 192.401 ms once outside these timings.

| Path | Elapsed ms | Bolt lower · ratio |
| --- | ---: | ---: |
| bolt | 44.646 / 63.239 | — |
| sed | 39.058 / 59.124 | 28 · 1.111× |
| codex | 81.727 / 131.825 | 98 · 0.537× |

Bolt observation used 26.930 / 37.206 ms and recheck used 13.628 / 24.233 ms, both included above.

## Separate child memory trial

A [second run](read-peak.jsonl) uses the same excerpts and two Bolt releases. Linux `wait4` records peak RSS and CPU time of each freshly launched child. It excludes the launcher and reports no memory measurements for Codex or sed. Peak RSS counts shared resident pages in full.

| Build | Child ms | CPU ms | Peak RSS in KiB |
| --- | ---: | ---: | ---: |
| 5.0.0-alpha.11 | 45.101 / 67.697 | 44.271 / 62.756 | 3576 / 3580 |
| 5.0.0-alpha.10 | 45.535 / 73.294 | 45.157 / 62.301 | 3500 / 3504 |

| 5.0.0-alpha.11 vs 5.0.0-alpha.10 | Child time | CPU time | Peak RSS |
| --- | ---: | ---: | ---: |
| Lower · ratio | 54 · 0.992× | 54 · 0.989× | 2 · 1.022× |

## Three concurrent readers on 8,192 files

The same randomized rounds include one additional command, `/find-all --parallel`. Each invocation reported all 8,192 files in both passes. The default grouped path above still uses one reader. This comparison counts elapsed time and prompt PSS. It does not measure the readers' combined CPU time, which can rise with parallelism.

Parallel elapsed p50 / p95 was 80.294 / 134.097 ms. PSS at the next prompt was 3.953 / 3.957 MiB.

| Compared with | Parallel lower out of 100 | Median paired ratio |
| --- | ---: | ---: |
| Default grouped | 93 | 0.641× |
| Codex with four workers | 60 | 0.963× |
| Direct ripgrep with four workers | 2 | 2.199× |
