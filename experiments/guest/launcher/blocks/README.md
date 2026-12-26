# Reusing the outer launcher on a repair that takes two attempts

**On this repair, keeping the stopped launcher between checks saved a median 3.01 seconds per pair.** The retained launcher finished first in 97 of 100 pairs. Three pairs took longer, with the largest observed increase about 9.7%. Use [`--task-launcher`](../../../../docs/RUNNER.md#experimental-per-task-launcher) to opt in on the supported host. The default still creates a separate container per check.

## What changed

Both arms used the [alpha.8 Linux controller](../../../../evidence/alpha8/platforms/builds.jsonl), the same immutable checkpoint image and the same scripted decisions. Both reproduced a stale link, rejected a wrong patch and verified the next patch. Only the lifetime of the stopped outer container varied. Each of the 200 repairs used three fresh guest starts. The [series replay](series.json) accounts for all 600 starts and 100 retired launcher leases. There were no failed arms or replacements. The earlier [pilot](../pilots/PILOTS.md) is separate.

Each cell below shows p50 / p95 for 100 repairs in that column. Wall time ends when the parent observes the process exit. Time to first eligible patch uses the controller clock. The interval for a rejected candidate covers its recorded dependent work. Rows overlap.

| Measure | New launcher per check | One launcher per task |
| --- | ---: | ---: |
| Repair through process exit, seconds | 14.35 / 17.94 | 11.40 / 14.24 |
| Time to first eligible patch, seconds | 14.32 / 17.89 | 11.36 / 14.20 |
| Rejected candidate, seconds | 4.62 / 6.08 | 3.08 / 4.27 |
| First container creation, seconds | 1.42 / 2.27 | 1.30 / 2.15 |
| Additional container creation, seconds | 2.54 / 3.62 | 0 / 0 |
| Launcher management, seconds | 0.62 / 0.86 | 0.85 / 1.13 |
| Sampled controller PSS, KiB | 1,862 / 1,866 | 1,874 / 1,878 |
| Peak QEMU RSS, KiB | 176,396 / 176,688 | 176,350 / 176,720 |

The **paired** median wall ratio was 0.784 and the paired p95 ratio was 0.932. Each ratio divides retained time by ordinary time for the same pair. They differ from ratios of column percentiles. Across all 100 pairs the ordinary arm took 1,449.59 seconds and the retained arm 1,159.88 seconds. Eliminating 200 repeated creations accounts for 256.87 seconds of the 289.71-second difference. Mandatory creation was also 6.21 seconds lower and attachment was 48.87 seconds lower in aggregate. Management cost rose 21.19 seconds and remaining time rose 1.06 seconds. Attachment includes guest execution. These are observed differences and cannot isolate every cause.

## How stable was the observation?

The [collection plan](../README.md#collection-plan) specified five consecutive blocks of 20 pairs. Each block alternated which arm ran first. The median paired ratios for ordinary-first and retained-first pairs were 0.777 and 0.808. The first creation took at least as long for the retained launcher in 49 pairs. That launcher still finished sooner in 46 of those pairs. Leaving out any single block gave median ratios from 0.782 to 0.785. The [supplementary summary](sensitivity.json) also pairs adjacent orders to help inspect drift. See [how to interpret it](../SENSITIVITY.md).

This was a warm, repeated, public fixture on Linux 6.18.64 x86-64 with an Intel Xeon Platinum 8573C, a four-CPU quota and a shared 16 GiB memory limit. Paced terminal retention runs and development work were active. The shared counters recorded no OOM events or kills across the collection. Controller PSS and guest RSS have different scopes. Neither measures the whole workload.

The study had no external inference. Setup outside the repair command, later inspection and recovery, human review and service costs are outside the comparison. The fixed order and repeated workload cannot establish how a different project, runtime, failed teardown or long model wait would behave. Keep the existing defaults pending broader testing.

## Reproduce the analysis

Follow the [public archive instructions](../SERIES.md#replay-the-public-files). Each of the five `batch-*.json.gz` files preserves the original public event streams and empty diagnostics without private journals. Replaying them requires no guest or account.
