# Source screening in full commands

The guarded AVX2 word classifier finished first in 1,401 of 2,200 pairs. On this machine, the measured wall time across 1,100 commands fell from 35.50 to 33.40 seconds. The CPU-pinned repeat fell from 33.34 to 30.16 seconds. All cases returned the same source revision and exact answer as the control. Several tail latencies rose. The change is a development experiment, with release qualification and other platforms still open.

| About 4 MiB each | Median | p95 | Repeat median | Repeat p95 | Faster of 200 |
|---|---:|---:|---:|---:|---:|
| Python | 27.72 / 24.94 | 39.15 / 40.72 | 25.42 / 22.93 | 33.03 / 30.30 | 138 |
| TypeScript | 26.69 / 25.46 | 36.31 / 34.17 | 24.52 / 22.90 | 36.32 / 31.31 | 126 |
| Mixed text | 33.54 / 31.64 | 54.33 / 49.79 | 30.49 / 27.17 | 44.11 / 43.39 | 137 |
| Long identifiers | 25.44 / 24.34 | 34.59 / 35.50 | 22.09 / 22.84 | 30.53 / 34.14 | 114 |
| CJK | 35.74 / 34.05 | 50.84 / 47.89 | 31.38 / 31.04 | 39.37 / 41.29 | 114 |
| Arabic | 34.96 / 31.81 | 49.30 / 42.97 | 32.28 / 29.54 | 45.10 / 42.28 | 135 |
| Symbols | 37.56 / 35.46 | 50.95 / 51.39 | 34.64 / 31.42 | 47.56 / 41.00 | 139 |
| Sparse Unicode | 29.13 / 27.02 | 42.14 / 39.00 | 26.79 / 24.12 | 40.74 / 31.63 | 132 |
| Python tools | 31.83 / 28.91 | 47.26 / 44.00 | 28.04 / 26.06 | 37.72 / 39.72 | 124 |
| Punctuation | 27.62 / 26.00 | 40.76 / 37.65 | 25.20 / 23.56 | 34.52 / 32.71 | 127 |
| Dense punctuation | 29.28 / 28.33 | 39.13 / 41.41 | 27.66 / 25.90 | 39.90 / 35.49 | 115 |

Read each cell as control / candidate in milliseconds. [Ordinary scheduling](avx7-bulk.jsonl) and [pinned to CPU 2](avx7-repeat.jsonl) were separate trials. Each had one warm-up and 100 seeded randomized pairs per case. The total child CPU time across conditions fell from 33.52 to 31.38 seconds and from 30.16 to 27.38 seconds respectively. The driver used nearest ranks, included launch through exit and verified the reported file size, exact page or search hits, absence of state writes and unchanged input files. The TypeScript case searches for two literals. Other cases read the first page, including full-file screening and independent comparison. The Python tools case repeats selected Bolt scripts. The other files are synthetic.

In a [separate terminal trial](avx7-lookup.jsonl) on one 128 KiB file, four lookups had medians of 6.90 / 5.53 ms. P95 was 11.58 / 11.90 ms. The candidate finished first in 62 of 100 pairs. Both builds used 3,988 KiB of median proportional memory at the prompt. This single observation point excludes transient peaks.

The [next experiment](markers.md) checks a different part of source screening on 15 workloads. It keeps this classifier in both arms.

## Reproduce

25 December 2026, shared Linux x86-64 6.18.64, Intel Xeon Platinum 8573C, four CPU quota and 16 GiB cgroup. Release builds for Linux musl with the checkpoint feature. Warm filesystem cache. Same runner and provider build. No model or project code. Binaries at `8271136` and `883684c` differed in the source word classifier and corresponding build fingerprint. The latter added 2,272 bytes to the executable. The [earlier portable path](word-blocks.md) still handles short input and CPUs without AVX2. [Language comparison](language-avx2.md) covers the classifier separately.

```sh
python3 -EsB scripts/bench_bulk.py CONTROL CANDIDATE --mixed-inputs --unicode-inputs --out free.jsonl
taskset -c 2 python3 -EsB scripts/bench_bulk.py CONTROL CANDIDATE --mixed-inputs --unicode-inputs --out pinned.jsonl
python3 -EsB scripts/audit_reader.py evidence/development/avx7-{bulk,repeat}.jsonl
python3 -EsB scripts/bench_lookups.py --audit evidence/development/avx7-lookup.jsonl
```
