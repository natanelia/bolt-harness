# Parallel search outside the project

**Question.** Can the existing three readers shorten the first local search in a different folder under Sandboxed access? The [earlier experiment](../folder/README.md) reduced repeated walks when the folder remains unchanged. A first search still needs both walks. The [concurrent reader](../../../docs/SEARCH8192.md) currently only applies to a live project root.

## Plan before data collection

Use one Rust release binary, Linux x86-64, with the checkpoint feature. Assign both readers the same four logical CPUs. Launch two fresh terminal sessions with different state directories, select Sandboxed in each and search the **same** 8,192 files at 512 bytes each in a separate temporary folder. Run an offline listener to catch stray requests. Check all input bytes before and after. Compare only the explicit option and the ordinary behavior. Keep the model tool and private draft reads serial.

Use the [two-query case](../folder/paired.py), two unique hits and a miss for each command. Change the search strings on every trial. Use one excluded warm-up pair followed by 100 measured pairs. Balance order with seed 612711. Clear earlier comparisons with `/status` between trials. Time each query from submitting the command to the next editor prompt. Check the echo, hit excerpts, source names, line numbers, counts and omissions for every query. Invalidate a run if a worker falls back or a repeated search loses its comparison. Preserve the full sorted digest, exact membership, source screening, directory exclusions, checks before and after reading, activity detection and grant checks.

The primary measure is the first search’s paired wall-time ratio. Also report second search and total time, p50 and p95, wins, controller CPU time including exited workers (process clock ticks, coarse), high-water RSS, settled PSS, persistent threads, open descriptors and throttling. Measure a small unsupported folder, a partially eligible group, stale originals and denied access separately. A reader with an incorrect result, stale answer or relaxed boundary is ineligible. Keep extra CPU use opt-in. A single generated fixture cannot promote a default or predict the latency of a whole agent task.

## Results on 28 December 2026

[100 measured pairs](results.jsonl) · [18 boundary checks](checks.json) · [resource follow-up](settle.json)

The first search took **149.839 ms with the standard reader and 90.708 ms with three readers** at the median. The median of the paired ratios was 0.607. The extra CPU cost leaves this an explicit option, `/find-all --parallel @../billing ["fee","tax"]`. Both searches together used 230 / 390 ms of process CPU at p50 / p95 with the standard reader and 300 / 420 ms with workers. The tick interval was 10 ms.

| End-to-end p50 / p95 in ms | Standard | Three readers | Worker wins | Median paired ratio |
| --- | ---: | ---: | ---: | ---: |
| First search | 149.839 / 258.035 | 90.708 / 137.012 | 97/100 | 0.607 |
| Next search | 85.939 / 136.156 | 48.799 / 83.458 | 96/100 | 0.583 |
| Both commands | 238.622 / 394.542 | 143.212 / 216.603 | 97/100 | 0.604 |

A warm Xeon Platinum 8573C container ran Linux 6.18.64, four logical CPUs (0–3), a four-CPU quota and no throttled periods in this interval. Both clients used the same Linux x86-64 musl binary, release profile with the checkpoint feature, source at `3ce2d28`, SHA-256 `d8e4759c75c8a19a4047826096bb1d861dd40518e6eb8c3333ddfa72deb38208`. An excluded one-pair dry run checked the measurement driver. Longer churn trials shared the machine. There was no live model, checkout execution, cold-cache test or other harness in this comparison.

Median PSS sampled at the editor was 2,662 KiB for both processes. The two clients shared executable pages. Maximum reported VmHWM was 5,348 and 5,660 KiB respectively. VmHWM is approximate. Each sample showed four file descriptors. Trial 23 reported six threads immediately after a worker search, all other samples three. The next sample returned to three. This snapshot cannot explain when the thread count changed.

### Checking for lingering readers

A separate process repeated 100 first searches after one warm-up and sampled immediately at the prompt and after a 50 ms quiet interval. The [follow-up](settle.py) saw three threads at every sample with four descriptors after each quiet interval. Settled PSS changed from 5,016 to 5,080 KiB, peaking at 5,120 KiB. A single client pays a different share of executable pages. This short check cannot exclude rare delays or replace a soak.

The [boundary exercise](checks.py) used a fresh source tree. A same-size change with restored mtime in a nonmatching file forced a full new comparison. The new text was visible on the next search. A large leaf after the first complete group switched the remainder to serial, and an invalid source withheld the entire answer. Downgrading access blocked the same query. No model requests or unexpected changes to the generated files occurred.

### Reproduce from the repository root

Use a trusted checkpoint build of `bh` and fresh destinations outside the source tree. The timing driver requires CPU indices 0–3 and a writable local `/tmp`. The fixture accepts only a local synthetic peer. The last three commands are offline checks of the committed data.

```sh
D=experiments/search/folder-workers
taskset -c 0-3 python3 -ISB "$D/checks.py" "$BH"
taskset -c 0-3 python3 -ISB "$D/measure.py" --binary "$BH" --capture "$OUT" --rounds 100
taskset -c 0-3 python3 -ISB "$D/settle.py" --binary "$BH"
python3 -ISB "$D/measure.py" --audit "$D/results.jsonl"
python3 -ISB "$D/settle.py" --audit "$D/settle.json"
python3 -ISB "$D/test_measure.py"
```
