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

## Follow-up on dense source

The next trial compares the previous candidate (`94d799a`) against the build with fragment filtering. The latter includes the inert inverse workflow, which these commands do not invoke. The exact matcher, ASCII folding, overlap and preimage checks still run on every eligible input. The character filter uses ten bytes. Seven shared fragments can each exclude two or more remaining literals. Each group is computed from the actual list of literals. An absent fragment removes only members containing it. A positive result still requires an exact complete match.

The [first](prune-full.jsonl) and [CPU 2 repeat](prune-repeat.jsonl) use the same driver and settings as above. Each column gives previous / new milliseconds. A win means lower elapsed time in one randomized pair.

| Workload | Median | p95 | Repeat median | Repeat p95 | Wins / 200 |
|---|---:|---:|---:|---:|---:|
| python | 22.25 / 20.08 | 28.40 / 28.92 | 20.38 / 19.52 | 29.38 / 27.01 | 133 |
| typescript | 20.63 / 20.32 | 33.82 / 31.44 | 18.88 / 18.71 | 29.42 / 27.74 | 102 |
| mixed | 35.06 / 34.25 | 52.10 / 43.72 | 32.04 / 32.50 | 44.53 / 44.60 | 109 |
| identifier | 19.82 / 19.06 | 30.90 / 27.57 | 18.39 / 18.57 | 30.79 / 25.82 | 106 |
| python_tools | 25.92 / 23.65 | 37.13 / 34.37 | 24.48 / 21.52 | 31.03 / 28.91 | 150 |
| punctuation | 21.93 / 20.80 | 29.76 / 31.60 | 19.76 / 19.30 | 28.15 / 26.56 | 105 |
| dense | 25.38 / 22.96 | 32.92 / 36.82 | 23.76 / 21.19 | 31.30 / 33.00 | 150 |

In both trials the dense p95 rose. The observation p95 decreased (19.69 to 19.59 and 19.50 to 18.14 ms), but several slow launches also had long rechecks or time outside those spans. The wall p95 cannot be apportioned by adding or subtracting component percentiles.

### Focused rerun

To examine the apparent regression, the driver gained repeatable case selectors and child resource deltas. Sampling surrounds each timed interval without putting counter reads inside it. There is one child at a time. The new [500 pairs per condition](prune-focus.jsonl) used the same binaries pinned to CPU 2, after the initial results were known. All times are milliseconds, previous / new. CPU includes the whole waited-for process. The observation includes the first complete scan. The independent source recheck still runs.

| Workload | Median | p95 | Median observation | Median CPU | CPU p95 | Wins / 500 |
|---|---:|---:|---:|---:|---:|---:|
| dense | 22.53 / 19.87 | 28.77 / 26.05 | 13.21 / 10.71 | 20.75 / 18.18 | 26.62 / 23.66 | 407 |
| python_tools | 22.94 / 20.18 | 29.31 / 25.14 | 13.49 / 11.01 | 21.32 / 18.48 | 27.42 / 23.38 | 412 |

Every measured process experienced at least one involuntary context switch. No major faults were observed. The dense recheck p95 rose from 6.86 to 7.71 ms even in the larger run. Keep the dense case in the release trial. Results support a reduction in scanning CPU on these inputs. The size and direction of the wall-time tail need further independent measurement. No whole-agent or other-platform performance claim follows.

```sh
taskset -c 2 python3 scripts/bench_bulk.py CONTROL CANDIDATE --mib 4 --cycles 500 --case dense --case python_tools --out focus.jsonl
```
