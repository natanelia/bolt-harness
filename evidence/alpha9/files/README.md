# Search and large-file excerpts

Bolt 5.0.0-alpha.9 · codex-cli 0.172.0-alpha.2 · Linux 6.18.64 x86-64 · INTEL(R) XEON(R) PLATINUM 8573C · 400000 100000 CPU quota and period in µs · 16 GiB cgroup limit

Each condition used a warm file cache and generated ASCII TypeScript. One warm-up preceded 100 randomized rounds. Times show p50 / p95 in ms by nearest rank. Paired cells show the number of rounds with a lower Bolt value and the median of the 100 Bolt-to-control ratios. No model ran.

## Four literal queries

A warm Bolt terminal runs `/find-all` or four separate `/find` commands, including rechecks. Times end at the next prompt. Selection and setup are excluded. Both direct and warm Codex commands run ripgrep 15.2.0 (rev e89fff89ac) with one or four workers. Each path must find the first, middle and final identifiers and confirm one absence. Bolt also checks excerpts and revision continuity. Grouped PSS samples one Bolt process at the prompt.

| Selection | Grouped | Separate | Codex j1 | Codex j4 | Direct j1 | Direct j4 | Grouped PSS in MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [128 KiB · 1 file](find-128-1.jsonl) | 1.602 / 4.760 | 5.073 / 11.071 | 67.934 / 113.483 | 68.185 / 120.049 | 4.682 / 9.646 | 4.519 / 8.837 | 3.262 / 3.262 |
| [8,192 KiB · 1 file](find-8192-1.jsonl) | 17.080 / 26.756 | 46.650 / 75.155 | 77.337 / 136.015 | 76.606 / 142.933 | 12.286 / 22.323 | 12.536 / 23.039 | 3.387 / 3.387 |
| [32,768 KiB · 1 file](find-32768-1.jsonl) | 74.937 / 141.152 | 211.116 / 345.214 | 128.867 / 261.189 | 127.869 / 235.999 | 42.680 / 85.418 | 42.094 / 113.056 | 3.387 / 3.387 |
| [4,096 KiB · 1 file](find-4096-1.jsonl) | 11.202 / 24.690 | 33.544 / 66.373 | 111.419 / 214.253 | 112.162 / 198.488 | 11.451 / 22.038 | 11.763 / 25.852 | 3.383 / 3.383 |
| [4,096 KiB · 1,024 files](find-4096-1024.jsonl) | 42.601 / 87.018 | 110.189 / 260.902 | 101.273 / 197.888 | 98.834 / 194.389 | 22.392 / 45.843 | 17.718 / 29.046 | 3.285 / 3.344 |
| [4,096 KiB · 8,192 files](find-4096-8192.jsonl) | 223.153 / 498.065 | 550.950 / 1014.193 | 200.594 / 338.886 | 151.907 / 291.661 | 107.211 / 222.415 | 62.817 / 140.788 | 3.281 / 3.281 |

| Grouped vs | Separate | Codex j1 | Codex j4 | Direct j1 | Direct j4 |
| --- | ---: | ---: | ---: | ---: | ---: |
| [128 KiB · 1 file](find-128-1.jsonl) | 96 · 0.326× | 100 · 0.024× | 100 · 0.024× | 94 · 0.337× | 93 · 0.360× |
| [8,192 KiB · 1 file](find-8192-1.jsonl) | 99 · 0.350× | 100 · 0.222× | 100 · 0.217× | 12 · 1.365× | 24 · 1.331× |
| [32,768 KiB · 1 file](find-32768-1.jsonl) | 99 · 0.369× | 94 · 0.605× | 89 · 0.633× | 10 · 1.793× | 10 · 1.822× |
| [4,096 KiB · 1 file](find-4096-1.jsonl) | 100 · 0.365× | 100 · 0.102× | 100 · 0.102× | 48 · 1.011× | 46 · 1.068× |
| [4,096 KiB · 1,024 files](find-4096-1024.jsonl) | 98 · 0.388× | 99 · 0.438× | 97 · 0.433× | 8 · 1.887× | 4 · 2.434× |
| [4,096 KiB · 8,192 files](find-4096-8192.jsonl) | 100 · 0.415× | 34 · 1.173× | 14 · 1.519× | 3 · 2.077× | 1 · 3.651× |

One launch per condition, in ms, outside the measured rounds.

| Selection | Bolt prompt | Codex initialized |
| --- | ---: | ---: |
| [128 KiB · 1 file](find-128-1.jsonl) | 8.746 | 631.751 |
| [8,192 KiB · 1 file](find-8192-1.jsonl) | 2.737 | 426.580 |
| [32,768 KiB · 1 file](find-32768-1.jsonl) | 2.322 | 504.533 |
| [4,096 KiB · 1 file](find-4096-1.jsonl) | 5.524 | 731.405 |
| [4,096 KiB · 1,024 files](find-4096-1024.jsonl) | 5.758 | 526.050 |
| [4,096 KiB · 8,192 files](find-4096-8192.jsonl) | 5.950 | 376.936 |

## Eight excerpts from 32 MiB

The [read trial](excerpts.jsonl) checks 2,048 bytes across eight disjoint four-line excerpts. A fresh Bolt command includes source screening, recheck, JSON decoding and range validation. The same /usr/bin/sed (GNU sed) 4.9 command runs directly and through warm Codex. Codex initialization took 431.337 ms once outside these timings.

| Path | Elapsed ms | Bolt lower · ratio |
| --- | ---: | ---: |
| bolt | 75.949 / 130.118 | — |
| sed | 63.808 / 137.328 | 26 · 1.121× |
| codex | 136.778 / 273.999 | 98 · 0.559× |

Bolt observation used 44.652 / 66.011 ms and recheck used 22.286 / 55.391 ms, both included above.

## Separate child memory trial

A [second run](read-peak.jsonl) uses the same excerpts and two Bolt releases. Linux `wait4` records peak RSS and CPU time of each freshly launched child. It excludes the launcher and reports no memory measurements for Codex or sed. Peak RSS counts shared resident pages in full.

| Build | Child ms | CPU ms | Peak RSS in KiB |
| --- | ---: | ---: | ---: |
| 5.0.0-alpha.9 | 65.279 / 111.712 | 63.351 / 102.364 | 3020 / 3144 |
| 5.0.0-alpha.8 | 64.063 / 111.387 | 62.680 / 107.656 | 3192 / 3196 |

| 5.0.0-alpha.9 vs 5.0.0-alpha.8 | Child time | CPU time | Peak RSS |
| --- | ---: | ---: | ---: |
| Lower · ratio | 47 · 1.019× | 50 · 0.997× | 99 · 0.946× |
