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

### Interrupted comparison

The first paired run stopped on the single-match lookup for the candidate in measured pair 29. The next Tab displayed “Lookup busy” while the previous worker was exiting. The [incomplete trace](interrupted.jsonl) contains the warm-up and 28 complete pairs. It has no final seal, fails the timing audit and contributes **zero** samples to the comparison below. The [file-open check](interrupted-boundary.json) had passed separately. Keep the original failure even if later timings improve.

[Reproduction](handoff.py) used separate disposable copies of `4c62d9b` and `6392dce`. Run `python3 -ISB handoff.py --prepare /outside/copy/src/chat/completion.rs` on each, build each with `cargo build --locked --profile quick --features checkpoint --bin bh`, then run the driver with `--before path/to/old/bh` or `--after path/to/fixed/bh`. Only the experiment adds a three-second hold after returning an answer. Select `Cart Library/` then request names inside it, well before thread exit. The [original](handoff-before.json) refused. The [fix](handoff-after.json) showed `fees.mjs`. Use these outcomes only to check the handoff. Both made zero model calls.

The picker now marks the directory read finished before handing the menu to the input loop. An unfinished read still occupies the slot after cancellation. Both arms of the next comparison include the fix.

## Look up metadata only while a name could reach the page

[Paired measurements](early.jsonl) on the machine above, same four operations per trial. Linux x86-64 musl release with `checkpoint`, `6392dce` vs `302e822`. The reader still walks the directory. After seeing nine eligible names it skips metadata for unexamined names that already sort later than the last retained row. A directory suffix can only move a row later. Excluded names never decide whether to show the “more” indicator.

| Response | Full reader p50 / p95 ms | Earlier filter p50 / p95 ms | Faster pairs | Median paired ratio |
| --- | ---: | ---: | ---: | ---: |
| All 8,192 match | 35.864 / 45.316 | 11.696 / 16.824 | 99 / 100 | 0.3326 |
| One out of 8,192 | 11.534 / 13.000 | 11.830 / 12.944 | 28 / 100 | 1.0262 |
| Small directory | 9.197 / 10.605 | 9.112 / 10.337 | 59 / 100 | 0.9926 |
| Key after Tab | 0.066 / 0.289 | 0.060 / 0.248 | 63 / 100 | 0.9589 |

The broad lookup became faster. The single match was 0.296 ms slower at the median. Process CPU across all measured operations fell from 3,570 ms to 1,000 ms at 10 ms accounting precision. No throttled periods. After the 30 ms settle interval both terminals had three descriptors, two threads and 5,108 KiB median PSS. The process high-water marks were both 5,172 KiB. PSS includes pages of the executable, which can be shared, and cannot predict a whole task's memory. Both [original](fixed-boundary.json) and [optimized](early-boundary.json) passed the separate file-open and permission checks at 40, 80 and 114 columns.

Run `taskset -c 3 python3 -ISB time_menu.py --first /path/to/earlier/bh --candidate /path/to/later/bh --capture new.jsonl --rounds 100` from this folder on Linux. Use `python3 -ISB time_menu.py --audit early.jsonl` to summarize the saved data and `python3 -ISB test_time_menu.py` to test the audit. Each pair uses two already open terminals and warm filesystem caches. Times start at input and end at a rendered response. There is no model, network, checkout indexing, process startup or content search in this timing.

## Signal a completed lookup

[Fresh paired measurements](wake.jsonl) on the same machine, `302e822` vs `e1cbe25` with the same early filter. The Unix worker drops a pipe writer when it returns its answer or stops. The editor polls for this notice alongside standard input. If both are ready, a keystroke gets priority. Two extra descriptors are available only during a pending lookup. There is no wake-up pipe when idle. Windows and Unix without spare descriptors retain the bounded 8 ms check.

| Response | Timer p50 / p95 ms | Notice p50 / p95 ms | Faster pairs | Median paired ratio |
| --- | ---: | ---: | ---: | ---: |
| Small directory | 9.054 / 10.254 | 0.985 / 2.069 | 100 / 100 | 0.1105 |
| All 8,192 match | 11.702 / 13.219 | 4.758 / 8.499 | 99 / 100 | 0.4254 |
| One out of 8,192 | 11.872 / 13.596 | 4.458 / 7.517 | 98 / 100 | 0.3710 |
| Key after Tab | 0.059 / 0.191 | 0.062 / 0.316 | 50 / 100 | 0.9996 |

[Boundary checks](wake-boundary.json) passed on the notice build. Both settled with two threads and three descriptors. The timer and notice medians were 5,104 and 5,100 KiB PSS, high-water marks 5,168 and 5,164 KiB, with no throttled periods. The keyboard p95 was higher by 0.125 ms. The timer used 810 ms process CPU and the notice used 1,030 ms by the 10 ms counters, a difference large enough to warrant a repeat. The timer alone ranged from 810 to 1,000 ms over the two comparisons.

### Repeat plan

Compare the timer with the notice including the pending input and tiny resize fixes in two more independent sessions with 100 measured pairs each. Use the Linux process CPU clock to count the entire thread group around each trial. Include the settle interval. Also retain the original tick measurements. Report both sessions separately. Compare the total CPU in milliseconds across the measured trials, and the primary small-directory response. Keep descriptor, typing and file-open checks. These development measurements do not establish a production default on another platform.

### Input before selection

The editor in `fdd4308` now holds even a synchronous result until it can paint a frame. It discards names if the terminal drops below 22 columns or six rows, while still consuming the pending selection key. Unit tests cover immediate completion, a waiting reader, both visibility thresholds and each key. The optimized measurement binary was built before a test-only byte string lint edit. Its production code is unchanged. In the [real PTY exercise](resize.py), an Enter after shrinking previously [submitted the unfinished local command](resize-before.json) at both sizes. The [corrected build](resize-after.json) retained the text and made zero submissions in all four trials. All [file-open and permission checks](queued-boundary.json) also passed. Reproduce with `python3 -ISB resize.py /path/to/bh` or add `--earlier` for the affected build. This fixture uses `/view`. It makes no inference request.

### Repeat result

Two new runs with the same paired order on CPU 3, the 8 ms timer vs the Unix notification and input fix. A compiler job on other CPUs and two longer terminal workloads were present. There were no throttled periods. The high-resolution clock is the Linux process CPU clock returned by `clock_getcpuclockid` for the terminal's PID. Its deltas include all controller threads, including exited readers. They surround the trial and its 30 ms settle interval. The 10 ms tick totals below remain a separate cross-check. Each cell shows timer → notice.

| Response | [A](clock-a.jsonl) p50 / p95 ms | [B](clock-b.jsonl) p50 / p95 ms |
| --- | ---: | ---: |
| Small directory | 8.519 / 10.435 → 1.077 / 4.417 | 8.557 / 19.204 → 1.135 / 5.187 |
| All 8,192 match | 8.516 / 16.667 → 5.079 / 15.027 | 8.596 / 21.333 → 5.730 / 20.383 |
| One out of 8,192 | 8.453 / 16.506 → 4.649 / 11.080 | 8.507 / 25.519 → 4.799 / 22.045 |
| Key after Tab | 0.058 / 0.548 → 0.059 / 0.224 | 0.059 / 0.510 → 0.065 / 1.111 |
| [CPU A](clock-a.json) and [CPU B](clock-b.json), total ms | 1,245.114 → 1,319.193 | 1,950.014 → 1,659.859 |
| Tick totals, ms | 1,240 → 1,320 | 1,940 → 1,650 |

The primary small menu improved in 100 and 97 of 100 pairs (median paired ratios 0.1238 and 0.1241). The broad lookup won 88 and 80 pairs. Both runs settled with three descriptors and two threads per terminal. Process PSS medians were 5,108 → 5,104 KiB and high-water marks were 5,172 → 5,168 KiB in both. CPU direction was inconsistent (+5.9% and −14.9%). Key echo also varied. Keep the notification for latency without attributing CPU or memory savings to it. No conclusions about reading, editing, or searching file contents follow from a name lookup.

Run `taskset -c 3 python3 -ISB cpu_groups.py --first /earlier/bh --candidate /later/bh --capture new.json`. The accompanying `.jsonl` uses the original driver. Use `python3 -ISB cpu_groups.py --audit clock-a.json` to audit both files and `python3 -ISB test_cpu_groups.py` to check that the two recordings cannot be mixed or reordered.
