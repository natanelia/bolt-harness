# What is one less directory walk worth?

For the same 4 MiB split over 8,192 small files, four separate search questions took **366 ms** live versus **170 ms** on one immutable revision. When the terms were all known in advance, asking for them together took **150 ms**. These are medians in a test binary. The production CLI has grouped and live searches. It has no new mode or background index.

A captured revision answers a different question. Imagine that the first result was “no caller in this selection” and another developer just added one. A historical search can still answer for the recorded revision. The live search must see the new file or detect a changing view. An old answer cannot authorize an edit, establish current coverage or open a permission.

## Three ways to return four sets of hits

All numbers below include launch, the Rust test harness, the observations, temporary storage work, result construction and process exit. They exclude fixture generation, model, terminal drawing and human time. Wall times are p50 / p95 milliseconds. Each row contains 100 randomized triples, excluding one warm-up triple.

| Source files × size | Live | Frozen | Grouped live | Frozen faster than live | Frozen faster than grouped |
| --- | ---: | ---: | ---: | ---: | ---: |
| [64 × 64 KiB](block-64.jsonl) | 36.98 / 66.25 | 31.53 / 69.72 | 15.82 / 27.97 | 80/100 | 0/100 |
| [1,024 × 4 KiB](block-1024.jsonl) | 68.31 / 90.34 | 42.66 / 51.10 | 29.35 / 36.86 | 98/100 | 2/100 |
| [8,192 × 512 B](block-8192.jsonl) | 366.46 / 536.65 | 169.54 / 250.31 | 150.04 / 221.89 | 100/100 | 19/100 |

For a single group of known terms, the frozen arm never wins at the median. It pays for a copy and a full readback while doing the same two walks. For several sequential questions the advantage grew with the [cost of reopening files](../directory/README.md). This experiment simulates separate arrivals using four predetermined terms. It cannot tell how often a developer needs a second question, accepts a historical view or requires a new live check before using the result.

## Cost of the first answer

The following are cumulative medians inside the process, measured from before opening the job. Each time includes all prior queries in that arm. Independent startup, test framework, final teardown and delivery time are included only in the first table.

| Files | Path | First ms | Second ms | Third ms | Fourth ms |
| ---: | --- | ---: | ---: | ---: | ---: |
| 64 | Live | 13.31 | 19.96 | 27.48 | 34.61 |
| 64 | Frozen | 20.87 | 23.78 | 26.49 | 28.68 |
| 1,024 | Live | 25.72 | 39.38 | 53.05 | 65.88 |
| 1,024 | Frozen | 33.19 | 35.66 | 38.01 | 40.00 |
| 8,192 | Live | 141.52 | 217.20 | 289.53 | 364.06 |
| 8,192 | Frozen | 154.64 | 159.01 | 161.89 | 165.24 |

Each capture writes a bounded, anonymous temporary file. We measure this separately from the process. The storage can occupy page cache even when absent from process RSS.

| Files | Live and grouped VmHWM p50 KiB | Frozen VmHWM p50 KiB | Temporary bytes |
| ---: | ---: | ---: | ---: |
| 64 | 2,676 | 2,804 | 4,195,456 |
| 1,024 | 2,676 | 2,804 | 4,212,736 |
| 8,192 | 2,932 | 3,120 | 4,341,760 |

VmHWM is an approximate process peak. The lab samples procfs before the final output. It does not measure total page-cache pressure or reserve a machine-wide budget.

## Decision

Keep ordinary grouped search as the first choice for independent terms. Continuing on an immutable selection is worth investigating only if repeated demand and explicit retention permission justify the extra time, private storage and new evidence boundary. The first answer slowed down for all three file counts. A follow-up study would need a representative mix of live handoffs, setup failures, storage pressure, consent, cold state and changes, plus independent tasks and review. No speed or quality benefit has been established for a coding session.

Linux x86-64 · Intel Xeon Platinum 8573C · logical CPU 2 on a shared four-CPU allocation · 16 GiB cgroup · warm generated files · 26 December 2026. Two longer terminal retention studies also ran on the host. Relative times can move with load. The driver's sign intervals describe repeated samples on this machine under an independence assumption. They do not account for clustering or transfer to other projects.

See the [Rust experiment and commands](../../../experiments/search/frozen/README.md), [bounded TLA+ model](../../../experiments/search/frozen/model/README.md) and [release comparisons](../../alpha7/files/README.md). The latter measure different operations in real CLIs.
