# Bolt CLI measurements

Each row includes 100 trials per build except TypeScript, where we stopped at pair 40 of 100 to limit the runtime. TypeScript percentiles are exploratory. Each row excludes a separate warm-up pair. Select the row name to see the original attempts. Times show the median and 95th percentile of successful commands. Readiness and investigations require an answer. All repairs and patch checks require verification. The review command must reopen a verified receipt against current sources.

Linux 6.18.64 · x86_64 · INTEL(R) XEON(R) PLATINUM 8573C · CPU quota `400000 100000` · Python 3.12.14 benchmark driver

## Process elapsed time

| Workload | Unit | Alpha.3 p50 / p95 | Preview p50 / p95 | Median change | Completed old / new |
| --- | --- | ---: | ---: | ---: | ---: |
| [Local readiness](doctor.jsonl) | ms | 2.589 / 4.967 | 2.635 / 4.895 | +1.8% | 100 / 100 |
| [Search and cite · 61 files](ask.jsonl) | ms | 126.152 / 173.648 | 34.116 / 45.935 | -73.0% | 100 / 100 |
| [Cite nine 11 KB spans](reads.jsonl) | ms | 94.109 / 125.424 | 31.525 / 49.080 | -66.5% | 100 / 100 |
| [Check an external text diff](text.jsonl) | ms | 17.136 / 22.471 | 13.827 / 19.589 | -19.3% | 100 / 100 |
| [Repair · one file](small.jsonl) | ms | 23.532 / 33.936 | 20.502 / 28.133 | -12.9% | 100 / 100 |
| [Repair · 61 files](context.jsonl) | ms | 290.573 / 355.726 | 57.052 / 70.766 | -80.4% | 100 / 100 |
| [Reopen a 61-file repair](review.jsonl) | ms | 25.237 / 32.034 | 19.343 / 24.972 | -23.4% | 100 / 100 |
| [Codex app-server · start to exit](codex.jsonl) | ms | 487.937 / 628.772 | 481.155 / 628.421 | -1.4% | 100 / 100 |
| [Python · scripted fix](agent.jsonl) | s | 34.885 / 41.018 | 11.617 / 13.785 | -66.7% | 100 / 100 |
| [JavaScript · check](javascript.jsonl) | s | 34.310 / 40.315 | 21.453 / 26.030 | -37.5% | 100 / 100 |
| [TypeScript · check](typescript.jsonl) | s | 48.897 / 64.451 | 34.964 / 43.854 | -28.5% | 36 / 40 |

Lower elapsed time is better. Each percentage compares the two medians. A median change does not describe paired uncertainty or quality on unfamiliar tasks. The [method](../../docs/OPTIMIZATION.md) describes the client, fixtures, time limits and exclusions.

## Memory by process

Median and p95 of per-run peaks in MiB for completed runs. Controller PSS is sampled. QEMU peak RSS includes the guest. The worker is inside the guest. The Codex app-server high-water mark is approximate. These peaks occur at different times and must remain separate. A dash means unavailable or inapplicable.

| Workload | Process and measure | Alpha.3 p50 / p95 | Preview p50 / p95 |
| --- | --- | ---: | ---: |
| [Search and cite · 61 files](ask.jsonl) | Controller PSS | 3.645 / 3.652 | 3.016 / 3.016 |
| [Cite nine 11 KB spans](reads.jsonl) | Controller PSS | 2.996 / 3.000 | 2.656 / 2.656 |
| [Check an external text diff](text.jsonl) | Controller PSS | 2.648 / 2.648 | 2.492 / 2.496 |
| [Repair · one file](small.jsonl) | Controller PSS | 2.688 / 2.688 | 2.520 / 2.523 |
| [Repair · 61 files](context.jsonl) | Controller PSS | 3.668 / 3.668 | 3.035 / 3.035 |
| [Codex app-server · start to exit](codex.jsonl) | Controller PSS | 2.723 / 2.723 | 2.570 / 2.570 |
| [Codex app-server · start to exit](codex.jsonl) | Codex VmHWM | 51.988 / 52.520 | 52.066 / 52.754 |
| [Python · scripted fix](agent.jsonl) | Controller PSS | 2.703 / 2.703 | 2.543 / 2.543 |
| [Python · scripted fix](agent.jsonl) | QEMU RSS | 217.203 / 219.211 | 174.176 / 174.500 |
| [Python · scripted fix](agent.jsonl) | Guest worker RSS | 17.988 / 18.121 | 11.531 / 11.586 |
| [JavaScript · check](javascript.jsonl) | Controller PSS | 2.660 / 2.660 | 2.504 / 2.504 |
| [JavaScript · check](javascript.jsonl) | QEMU RSS | 299.328 / 300.309 | 218.609 / 219.176 |
| [JavaScript · check](javascript.jsonl) | Guest worker RSS | 50.480 / 50.582 | 50.488 / 50.578 |
| [TypeScript · check](typescript.jsonl) | Controller PSS | 2.668 / 2.672 | 2.508 / 2.512 |
| [TypeScript · check](typescript.jsonl) | QEMU RSS | 299.355 / 299.691 | 228.578 / 229.035 |
| [TypeScript · check](typescript.jsonl) | Guest worker RSS | 64.578 / 64.656 | 64.570 / 64.641 |

## Client intervals

The official local Codex app-server uses an empty profile and an ephemeral thread. The four tool calls cover startup, inspection, one rejected edit and the correction. No credentials or inference are used. Components overlap the whole-run timer. Do not sum percentiles.

| Interval | Alpha.3 p50 / p95 in ms | Preview p50 / p95 in ms |
| --- | ---: | ---: |
| Launch through tool discovery | 327.945 / 443.784 | 322.698 / 434.705 |
| Open thread | 60.511 / 101.393 | 61.618 / 87.866 |
| All four tool calls | 54.206 / 81.947 | 51.584 / 69.865 |
| Launch to terminal response | 449.008 / 592.895 | 446.278 / 594.820 |
| Shutdown and final checks | 33.251 / 66.518 | 33.366 / 66.747 |
| Tool · Start task and baseline | 20.077 / 37.124 | 17.702 / 29.179 |
| Tool · Inspect source | 8.424 / 12.150 | 8.306 / 11.325 |
| Tool · Reject first change | 11.682 / 20.725 | 10.810 / 17.893 |
| Tool · Verify correction | 14.144 / 21.859 | 13.588 / 20.581 |

## Checks that execute project code

Whole-run time includes the creation and teardown of two private guests on completed tasks. The exploration of a reported failure uses three prewritten client decisions. The check commands use zero decisions. The VM column shows the sum of two serial QEMU host intervals per completed run. The controller clock starts within the process and records the first eligible private patch.

| Workload | Build | Eligibility p50 / p95 in s | VM p50 / p95 in s | Observed durations p50 / p95 in s | Mean with deadline penalty in s |
| --- | --- | ---: | ---: | ---: | ---: |
| [Python · scripted fix](agent.jsonl) | Alpha.3 | 34.875 / 41.010 | 31.629 / 37.788 | 34.885 / 41.018 | 35.185 |
| [Python · scripted fix](agent.jsonl) | Preview | 11.609 / 13.776 | 7.233 / 9.010 | 11.617 / 13.785 | 11.863 |
| [JavaScript · check](javascript.jsonl) | Alpha.3 | 34.304 / 40.299 | 31.217 / 37.017 | 34.310 / 40.315 | 34.936 |
| [JavaScript · check](javascript.jsonl) | Preview | 21.441 / 26.025 | 16.504 / 20.228 | 21.453 / 26.030 | 21.593 |
| [TypeScript · check](typescript.jsonl) | Alpha.3 | 48.885 / 64.442 | 46.149 / 59.503 | 48.897 / 64.451 | 63.582 |
| [TypeScript · check](typescript.jsonl) | Preview | 34.958 / 43.840 | 29.837 / 35.976 | 34.964 / 43.854 | 35.580 |

An unsuccessful guest task contributes its full 180-second task deadline to the penalty mean. Observed durations include all known times, including failures. Successful-only timings can hide unreliable completion.

- [TypeScript · check](typescript.jsonl) · Alpha.3 · 3 blocked, 1 interrupted

The [interruption record](interruption/) covers pair 11 of the TypeScript run. The preview finished first. The alpha.3 controller stopped before recording a result. Local events confirm guest destruction. The pending task has no verdict or elapsed time. That attempt counts toward the penalty mean and has no entry in the duration percentiles. The run continued with pair 12, without retrying the missing result.

In [TypeScript control 20](blocked/typescript-control-20.jsonl) the baseline reproduced the assertion. The supervisor blocked the candidate run. The receipt reports no candidate grade. The supervisor also blocked the baseline for controls [26](blocked/typescript-control-26.jsonl) and [36](blocked/typescript-control-36.jsonl). The detailed causes are unknown. These measured durations are in the observed column. Each incurs the full deadline penalty.

A [separate pass](examples/) used the exact measured revisions and new guests. Both builds passed five function examples each for Python and JavaScript. The preview also passed all seven TypeScript examples. The [additional alpha.3 TypeScript check](examples/typescript-control.trace.jsonl) reproduced all seven baseline observations, then ran out of time checking the patch. There is no independent after-result for that control. The audit recomputes the expected outputs and argument values from the example contracts. These public fixtures overlap the test suites. The additional checks were outside all performance samples.

## Where project check time changed

Mean seconds per completed pair, preview minus alpha.3. Negative values indicate a reduction. For each command, subtract both serial host QEMU intervals from process time. The remainder includes carrier setup, transport, cleanup, controller work and scheduling. The changes inside and outside QEMU add up to the total wall-time change before rounding. The CPU column measures emulator work separately. Guest clocks do not enter these differences.

| Workload | Pairs | Total wall time | In QEMU | Outside QEMU | QEMU CPU time |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Python · scripted fix](agent.jsonl) | 100 | -23.322 | -24.797 | +1.475 | -25.986 |
| [JavaScript · check](javascript.jsonl) | 100 | -13.343 | -15.043 | +1.700 | -15.513 |
| [TypeScript · check](typescript.jsonl) | 36 | -15.526 | -16.964 | +1.439 | -17.618 |

## Paired comparisons

An entry counts only pairs where both commands completed with the required result. A negative difference means the preview took less time. Every pair uses the same selected bytes and requires the same output. The original schedules put each build first 50 times. Stopping early or losing an outcome can unbalance completed pairs.

| Workload | Completed pairs | Preview faster | Median paired difference in ms |
| --- | ---: | ---: | ---: |
| [Local readiness](doctor.jsonl) | 100 | 52 | -0.062 |
| [Search and cite · 61 files](ask.jsonl) | 100 | 100 | -91.512 |
| [Cite nine 11 KB spans](reads.jsonl) | 100 | 99 | -61.195 |
| [Check an external text diff](text.jsonl) | 100 | 72 | -2.656 |
| [Repair · one file](small.jsonl) | 100 | 67 | -3.804 |
| [Repair · 61 files](context.jsonl) | 100 | 100 | -230.378 |
| [Reopen a 61-file repair](review.jsonl) | 100 | 92 | -5.239 |
| [Codex app-server · start to exit](codex.jsonl) | 100 | 59 | -15.336 |
| [Python · scripted fix](agent.jsonl) | 100 | 100 | -22,816.773 |
| [JavaScript · check](javascript.jsonl) | 100 | 100 | -13,117.175 |
| [TypeScript · check](typescript.jsonl) | 36 | 36 | -13,439.361 |

## Build identity

- Alpha.3 Linux SHA-256 `d050323385746872b1e98c09cbd5f2961fd33ba56b6954817fe0577074fc5161`
- Preview Linux SHA-256 `e262848fc3facb4d00f9e929d59550ec6da7bb39c6e56604fe10f4c8cada75ba`
- Local protocol client `codex-cli 0.172.0-alpha.2`

Recompute with `python3 scripts/report_performance.py`. No human review, live model response, token savings or production reliability is measured here.
