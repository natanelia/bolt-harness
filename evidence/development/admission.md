# Rechecking memory before a scan

**Decision** · Keep both checks. The experiment saved one memory sample per local command. It also removed the second chance to catch rising memory pressure after argument validation. It finished earlier in 289 of 600 pairs. The median rose in all three ordinary scheduling trials. Two medians improved with the whole driver pinned to CPU 2. A reliable time saving remains unproven.

| Input · files | First lookup | Next three | Later name pages | Whole p50 | Whole p95 | Faster of 100 | Median PSS KiB |
|---|---:|---:|---:|---:|---:|---:|---:|
| [64 KiB · 1](admission-64-1.jsonl) | 1.07 / 0.81 | 3.61 / 4.53 | — | 5.11 / 5.56 | 9.39 / 10.38 | 53 | 3988 / 3988 |
| [128 KiB · 1](admission-128-1.jsonl) | 1.24 / 1.40 | 5.40 / 6.08 | — | 6.83 / 7.80 | 16.69 / 17.15 | 42 | 3988 / 3988 |
| [128 KiB · 128](admission-128-128.jsonl) | 4.25 / 5.40 | 9.75 / 10.60 | 3.25 / 3.97 | 20.10 / 22.13 | 31.81 / 37.12 | 40 | 3952 / 3956 |
| [64 KiB · 1 · pinned](admit-repeat-64-1.jsonl) | 0.59 / 0.73 | 1.86 / 1.88 | — | 2.91 / 2.79 | 4.96 / 5.24 | 45 | 3992 / 3992 |
| [128 KiB · 1 · pinned](admit-repeat-128-1.jsonl) | 0.91 / 0.76 | 2.59 / 2.27 | — | 3.74 / 3.39 | 6.92 / 6.00 | 63 | 3988 / 3988 |
| [128 KiB · 128 · pinned](admit-repeat-128-128.jsonl) | 3.96 / 3.60 | 6.69 / 6.85 | 1.55 / 1.75 | 13.45 / 13.86 | 19.79 / 20.63 | 46 | 3952 / 3952 |

Read time cells as control / experiment in milliseconds. Component timings are medians. The whole sequence includes name pages in tree trials. The control `8271136` and experiment `e94642f` both reuse [terminal workers](terminal-workers.md). See that trial for the Linux release profile and workload. One warm-up and 100 seeded randomized pairs on a shared host per condition, on 25 December 2026. The processes could be placed on different cores in the first three trials. The repeat constrained all three processes to share a core. Process placement and background work may influence timing.

```sh
python3 -EsB scripts/bench_lookups.py CONTROL EXPERIMENT --baseline-reuses --files 1 --kib 128 --cycles 100 --out free.jsonl
taskset -c 2 python3 -EsB scripts/bench_lookups.py CONTROL EXPERIMENT --baseline-reuses --files 1 --kib 128 --cycles 100 --out pinned.jsonl
```
