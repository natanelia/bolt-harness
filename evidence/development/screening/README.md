# Does a wider word classifier speed up complete commands?

**Keep the existing scanner.** Checking 64 bytes at a time won 1,635 of 3,000 pairs. For the Japanese fixture it improved the first median from 23.50 to 21.60 ms and also helped on the second run. The TypeScript search had nearly unchanged medians. The second run on Arabic text slowed down. The small and uneven benefit does not justify maintaining a third production word classifier.

The [experiment](../../../experiments/search/words64.patch) uses AVX-512BW when the CPU and OS support it and the input covers at least 512 bytes. It computes a bit mask of every possible start of a 20-byte word inside each 64-byte block, checks complete words exactly and carries the unfinished word. The [control](../replay/9b47a29.jsonl) and [trial](baebbdb.jsonl) used matching checkpoint and compiler settings. The Linux executable grew by 2,432 bytes to 7,009,064. The trial's 33 core tests include the original display and marker checks, all byte values in every lane, multiple internal starts, lengths and page splits. A change in the screening policy would require new equivalence work.

## Complete command time

Milliseconds from launch to exit, nearest-rank percentiles, control → trial. Each row has 100 pairs with [ordinary scheduling](wide64-a.jsonl) and another 100 with [both arms pinned to CPU 2](wide64-b.jsonl). Wins count pairs in which the trial finished sooner. A fresh process screened and rechecked the entire file for a 12 KiB page or literal search. Both executable digests match the build captures. The raw logs include all observations and counters.

| Approx. 4 MiB input | Normal p50 | Normal p95 | Pinned p50 | Pinned p95 | Wins of 200 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Python | 16.59 → 15.74 | 28.81 → 24.94 | 15.01 → 14.67 | 23.21 → 24.17 | 119 |
| TypeScript search | 16.52 → 16.60 | 31.71 → 25.86 | 15.15 → 15.01 | 24.90 → 21.32 | 108 |
| Mixed | 20.03 → 19.72 | 37.03 → 31.00 | 18.37 → 18.26 | 31.56 → 27.31 | 105 |
| Identifier | 16.61 → 15.78 | 33.03 → 33.35 | 14.48 → 14.73 | 24.60 → 21.55 | 102 |
| Japanese | 23.50 → 21.60 | 39.63 → 33.30 | 21.28 → 19.67 | 33.37 → 29.76 | 139 |
| Arabic | 21.83 → 21.75 | 40.29 → 40.65 | 18.72 → 19.70 | 30.03 → 32.72 | 95 |
| Symbols | 23.26 → 23.83 | 45.24 → 42.21 | 21.85 → 21.30 | 30.84 → 34.13 | 95 |
| Sparse | 18.12 → 17.66 | 27.98 → 26.52 | 17.02 → 16.45 | 25.08 → 28.81 | 104 |
| Fragments | 18.58 → 18.53 | 36.02 → 29.05 | 17.22 → 16.46 | 22.24 → 25.14 | 114 |
| Repeated | 16.56 → 16.16 | 27.84 → 26.45 | 15.16 → 15.30 | 25.65 → 24.80 | 98 |
| Lookalikes | 18.48 → 18.39 | 37.28 → 28.85 | 16.79 → 16.39 | 27.91 → 24.70 | 109 |
| Prefixes | 21.53 → 21.56 | 43.57 → 39.67 | 20.14 → 19.38 | 32.32 → 29.22 | 118 |
| Python tools | 16.67 → 16.51 | 29.83 → 26.59 | 15.36 → 15.17 | 20.76 → 22.28 | 113 |
| Punctuation | 16.02 → 16.15 | 30.85 → 24.02 | 14.58 → 14.60 | 23.26 → 24.62 | 104 |
| Dense | 16.61 → 15.72 | 32.79 → 31.09 | 14.80 → 14.44 | 26.00 → 25.86 | 112 |

Summing the 15 per-input CPU medians gives 271.56 → 265.05 ms with ordinary scheduling and 231.29 → 227.21 ms when pinned. Total child CPU time over all 1,500 observations per arm was 29.94 → 28.59 seconds and 25.65 → 25.07 seconds respectively. The median summary gives all inputs equal representation. The totals include outliers. Waited child counters exclude driver CPU. The driver does not measure per-process peak memory.

## Scope and replay

26 December 2026, shared Linux x86-64, Intel Xeon Platinum 8573C, four CPUs of quota, 16 GiB, Rust 1.100.1. Generated and repeated public bytes in the warm OS cache, one discarded warm-up pair per case, seeded random order. An ongoing terminal retention test wakes every five minutes. The driver compares page contents and search locations with independent expectations and checks output identities, file digests and lack of saved state. The offline audit validates pair order and durations and recomputes the summary. No provider, guest or user project was involved.

Set `BEFORE` to the executable built from `9b47a29` and `TRIAL` to the one from `baebbdb`. Use separate output paths. The second command requires CPU 2 to be available.

```sh
python3 -EsB scripts/bench_bulk.py "$BEFORE" "$TRIAL" --mib 4 --cycles 100 \
  --mixed-inputs --unicode-inputs --marker-inputs --out normal.jsonl
taskset -c 2 python3 -EsB scripts/bench_bulk.py "$BEFORE" "$TRIAL" --mib 4 --cycles 100 \
  --mixed-inputs --unicode-inputs --marker-inputs --out pinned.jsonl
python3 -EsB scripts/audit_reader.py normal.jsonl pinned.jsonl
```
