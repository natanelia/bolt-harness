# Typing, memory and output pressure

Linux x86-64, kernel 6.18.64, Xeon Platinum 8573C, shared machine with a four-CPU quota. The terminal tests ran on CPUs 0 and 1 while other workloads ran on the host. Each number below is from this build. The [paired prompt and history clocks](clocks.md) use separate launches. In those paired launches the median first-prompt PSS fell from 1,836 KiB to 1,760 KiB. Median startup improved slightly and p95 startup rose.

## What a developer feels

| Operation | Median | p95 | Notes |
| --- | ---: | ---: | --- |
| Echo the first key | 0.101 ms | 0.266 ms | 100 warm launches |
| Read the last 192 lines of a 4 MiB file | 3.294 ms | 4.526 ms | 100 reads after five warm-ups |
| Echo a key after reading | 0.070 ms | 0.190 ms | 100 observations |
| Echo while a second process writes 500 MiB | 0.237 ms | 1.061 ms | 100 separate floods |
| Stop to peer disconnect | 14.53 ms | 32.98 ms | Scripted local peer |
| Restore the draft | 0.485 ms | 2.468 ms | From resuming, after cancellation |

The [residency trial](residency.jsonl) checked that an equal-size change to the final line appeared on the next read. The open terminal retained 72 KiB of extra proportional set size after 100 reads, with zero extra descriptors. The [typing comparison](typing.json) separately exercises 40 × 12, 80 × 24 and 120 × 30 terminals. Its old editor control differs from the paired startup control.

The [100-cycle churn trial](churn.jsonl) requested three pages per process on each round. One process went from 3,448 to 3,544 KiB PSS. Ten simultaneous processes went from 4,906 to 5,872 KiB combined. The largest individual increase was 103 KiB. Neither series retained additional file descriptors. These short runs leave the 48-hour soak open.

## What the pressure tests establish

- In the [shared terminal trial](flood.jsonl) every measured key overlapped output. The longest echo was 3.345 ms. Median active controller PSS was 6,660 KiB. After all 100 trials, PSS grew by 28 KiB with no extra descriptors or threads. The checks cover the PTY and a scripted answer. Display paint and live model delays remain unmeasured.
- In the [two-pipe trial](duplex.json) one 500 MiB diagnostic line ended with a restricted marker. Bolt withheld the diagnostic and returned the complete answer. The 100 cooked-echo observations within this one task had a 32 µs median and 229 µs p95. Sampled controller PSS peaked at 3,012 KiB.
- A separate concurrent stream deliberately lost required answer bytes. Bolt returned **unresolved** despite the process exiting successfully. That controller's sampled PSS peaked at 2,868 KiB. This behavior protects the verdict when required evidence is missing.

These are controller memory samples. Other processes, the writer, guest and model have separate costs. Warm file-backed pages can be shared. No whole-machine memory claim follows.

Recheck the [timings, counters and verdicts](../../../docs/RELEASE12_CHECKS.md) with `python3 -EsB scripts/check_release12.py --interactive evidence/alpha12/interactive --stress evidence/alpha12/interactive --require interactive --require stress`.
