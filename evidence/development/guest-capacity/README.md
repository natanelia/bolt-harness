# How do two independent checks share this host?

Each investigation here uses copies of a bundled project. Two `bh check` processes share a private state directory, with a 768 MiB task limit and a 1,408 MiB admission pool. Each reserves 640 MiB. The other 128 MiB is the shared margin. Each complete check starts two fresh offline VMs, replays the result and leaves the project unchanged. A pair qualifies for comparison only if all four tasks verify the same contract, before and after evidence, source, and patch for each copy. The [driver](../../../scripts/bench_guest_capacity.py) measures the whole interval until the last controller exits. It excludes the separate readback.

This tests two independent tasks. Within a single task the baseline and candidate stay sequential. The memory pool accounts for enrolled processes. These reservations cannot predict filesystem space or performance under contention.

## Incomplete attempts on 26 December 2026

Linux x86-64, Intel Xeon Platinum 8573C, four CPUs of quota and 16 GiB. The local engine reported rootless Docker with VFS and a 281,198,088-byte checkpoint image. The engine's own storage directory was outside the controller's filesystem view. Workspace free space cannot establish available engine space.

1. On [`9b47a29`](../replay/9b47a29.jsonl), both [serial Python checks](initial-python.jsonl) verified in 24.832 s combined. During concurrent submission, [one task](initial-complete.jsonl) verified and [one task](initial-unresolved.jsonl) lost its creation acknowledgement. The latter spent 2.513 s in create, received no observations, and stopped at exit 6 before attachment. It had seen the other task's 640 MiB reservation. The controller never retried. The two concurrent records are from `explain` after the driver stopped. There is no complete paired timing.
2. Local reconciliation reported no matching guest and preserved the unresolved status. A separate [engine event](initial-removal.txt) recorded destruction with the same effect, derived container name and image. A subsequent listing by both full ID and effect found no such container. Workspace free space fell to about 239 MiB around this attempt. The failure cause is unknown. No new dispatch used the unresolved journal.
3. After freeing over 1 GiB of private build storage, a [debug build](diagnostic-only-build.jsonl) from `fd97358` tried two JavaScript submissions. One [completed](diagnostic-only.jsonl). The other produced no usable receipt and left no journal in that trial directory. The original driver did not record the reason for the early refusal. A separate model-free [pool test](../../../scripts/bench_pool.py) found that simultaneous startups could collide even with sufficient capacity. It cannot determine the cause of this particular refusal.

The current diagnostic records receipt-free refusals and stops on an incomplete arm. It requires 2 GiB of free temporary filesystem space as a precaution for this experiment. Confirm separate engine storage capacity before testing. Each use of the driver can take minutes. To inspect the recorded attempts with no VM execution, run `cd scripts && python3 -EsB -m unittest test_bench_guest_capacity`. The controls bind the original unresolved effect to the engine event and reject partial pairs, false overlap, duplicate effects, wrong evidence and inconsistent budget accounting.

## Completed pairs on 26 December 2026

With the [bounded admission wait](../admission/README.md), both checks completed in both orders for JavaScript and TypeScript. Starting together reduced time until both results were available. It also delayed each individual answer and used more CPU. We kept serial checks within a task.

| Project | Order tested first | Time for both, serial → together | Time per task when started together | Total QEMU CPU seconds, serial → together | Highest single QEMU RSS, serial → together |
| --- | --- | --- | --- | --- | --- |
| [JavaScript](8e4f1aa-js.jsonl) | Together | 37.339 → 31.117 s | 31.116 and 28.410 s | 31.728 → 50.584 | 223,900 → 224,476 KiB |
| [TypeScript](8e4f1aa-ts.jsonl) | Serial | 73.444 → 44.903 s | 44.902 and 41.926 s | 64.493 → 78.397 | 234,524 → 234,016 KiB |

This is one pair per language, eight invocations and sixteen VM launches on the same Linux host. All eight receipts verified, with zero model calls. Each language used a different test suite. The [Linux x86-64 build](../admission/8e4f1aa.jsonl) and checkpoint image stayed fixed. The two-task run reserved 1,280 MiB instead of 640 MiB, plus the shared margin in either case. QEMU peaks are individual high-water marks. There was no dedicated aggregate memory counter. CPU seconds sum the per-VM measurements. Wall time runs from submitting both jobs until the later process exit. Other host work and storage contention can affect it.

To replay the comparisons without launching any guests, run `python3 -EsB scripts/bench_guest_capacity.py --audit evidence/development/guest-capacity/8e4f1aa-js.jsonl` and repeat with `8e4f1aa-ts.jsonl`. Neither pair establishes a default scheduling policy, a measured benefit for a single repair, or a cause for the earlier incomplete trials.
