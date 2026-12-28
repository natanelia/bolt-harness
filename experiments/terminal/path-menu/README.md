# Tab to pick a file

How long does a developer wait for a name? Can they keep typing while Bolt looks it up?

## Plan

Start with the first picker at `6b139b0`. Measure Tab to a usable menu in a real Linux x86-64 terminal, once for a small directory, once for a prefix matching all 8,192 generated names, and once for a prefix naming a single file out of 8,192. Include grant verification and editor rendering. Separately press another key immediately after Tab for the broad query, measure key to echo, and reject a stale list or an unintended submission. Check the exact rows and ordering, permission boundary, unchanged files and lack of model requests. Report PSS, descriptors and live threads after the editor settles. Track CPU time for the whole process, including any worker that has exited.

Use isolated offline sessions with identical grants and the same test data. Hold both UI and worker to CPU 3. Use one recorded warm-up before each set of 100 measured trials. Use a preliminary single-build run to identify costs. If the measurements justify a change, compare both versions in fresh terminals, randomize the order with seed 120290, balance first position, report p50, p95, wins and median paired ratios. The primary measure is time to the broad 8,192-name result. Preserve the prefix limit, filtering, fresh authority, keyboard behavior and no file body reads as separate requirements.

The first target is one terminal frame at 60 Hz (16.7 ms) for a small menu and p95 below 50 ms for a key during a lookup. Dense results may take longer. A single generated directory cannot establish a general improvement. Unusual results need a separate repeat before drawing conclusions.

## First build

[Single-build observations](first.jsonl) and [file-open check](first-boundary.json) on Linux 6.18.64 x86-64, Intel Xeon Platinum 8573C, CPU 3, 100 trials after warm-up. Optimized musl build from `6b139b0` with the checkpoint feature. There were no throttled periods in the interval. Both the editor and its worker shared the same CPU. The machine also ran two longer churn tests.

| Response | p50 / p95 ms |
| --- | ---: |
| Tab in the small directory | 9.261 / 11.593 |
| Tab matching all 8,192 files | 36.056 / 54.403 |
| Tab matching one out of 8,192 | 11.525 / 12.958 |
| Key immediately after the broad Tab | 0.086 / 0.298 |

The reader considered metadata for every matching entry, although it displayed five rows and retained eight. First try avoiding metadata for a name that provably cannot reach the first eight rows. Require a ninth eligible name before skipping for this reason so the truncation indicator stays exact. Compare with a complete directory listing and repeat the [file observation](../../../scripts/check_sandbox_tab.py), including revocation.

**Separate follow-up.** The input loop waits up to 8 ms before checking a pending result. After the directory comparison, test waking the Unix editor on completion. Use the same workload and fresh sessions with the preceding version as control. Use the small menu time as the primary measure for this change. Include the explicit cost in file descriptors while a lookup is in flight. Reject a change that causes stale input, lost cancellation or retained descriptors.
