# Filtering impossible marker checks

24 December 2026 · Linux x86-64 · Development trials

The control is the static release build from `63921cc`. Both executables run identical word and Unicode checks for the complete authorized input and two source passes. Every sensitive literal has one bit in a constant table. An absence of a required byte in the folded, overlapping block clears only the corresponding bits. A possible match still goes through the original exact matcher. The table is generated from the literals at compile time. The eleven chosen bytes are an experimental filter choice.

The driver checked identical source identities and results, output and absence of history writes. Each measurement includes command launch, file access, screening, validation, output and exit. Each case used a warmup and 100 paired trials on warm local files of about 4 MiB. Trial order was randomized. The repeat pinned both arms and the driver to CPU 2. The Python tools case repeats a selection of actual local Bolt scripts, and the dense case places every selected byte early in the block. Other examples use synthetic text. In each cell, values are original / updated wall milliseconds.

| Workload | Median | p95 | Repeat median | Repeat p95 | Pairs faster out of 200 |
| --- | ---: | ---: | ---: | ---: | ---: |
| python | 24.14 / 20.89 | 34.12 / 28.76 | 21.56 / 18.84 | 30.17 / 26.31 | 162 |
| typescript | 24.41 / 19.03 | 33.39 / 24.85 | 21.91 / 17.77 | 27.81 / 22.61 | 181 |
| mixed | 37.94 / 33.23 | 50.14 / 43.69 | 33.95 / 29.70 | 47.87 / 44.77 | 162 |
| identifier | 24.22 / 18.32 | 32.83 / 25.25 | 20.83 / 16.84 | 25.16 / 20.71 | 183 |
| python_tools | 24.89 / 25.22 | 31.14 / 32.32 | 22.04 / 22.32 | 29.83 / 31.73 | 92 |
| punctuation | 23.86 / 20.16 | 32.84 / 29.18 | 21.57 / 18.22 | 32.92 / 27.14 | 173 |
| dense | 24.78 / 24.53 | 29.97 / 34.57 | 22.21 / 21.53 | 28.81 / 29.38 | 105 |

The generated source, Unicode, long identifier and punctuation cases improved in both measurements. In the repeated real scripts the median rose by about 1.3% on both runs and the second p95 rose by 6.4%. The dense example's p95 also rose, especially in the first run. The fast cases are insufficient for a general promotion claim. Retain both stress cases in future experiments.

[First measurements](filter-full.jsonl) · [Pinned repeat](filter-repeat.jsonl)

```sh
python3 scripts/bench_bulk.py CONTROL CANDIDATE --mib 4 --cycles 100 --mixed-inputs --out full.jsonl
taskset -c 2 python3 scripts/bench_bulk.py CONTROL CANDIDATE --mib 4 --cycles 100 --mixed-inputs --out repeat.jsonl
```
