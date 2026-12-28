# Interrupted ten-terminal trial

**The first 20-hour attempt failed.** On 28 December the alpha.10 Linux x86-64 executable completed 205 of 600 planned rounds. The [driver](../../../scripts/bench_churn.py) stopped on an unexpected page in round 206. It raised `ValueError: Wrong page or changed read semantics`. No summary or terminal success record followed. The [raw log](alpha10-incomplete.jsonl) is intentionally incomplete.

The driver expected one full page, the matching byte count, no omissions, a live comparison and a continuation. It did not retain which condition failed or the reply that triggered the error. The surrounding cgroup was near its memory limit in a sample taken just after the exit. No OOM kills were reported. Memory admission can withhold a page. There is insufficient evidence to attribute this failure to a specific cause.

Each 120-second round asked ten independent plain terminals to open one synthetic 4 MiB file and read two further pages. The last complete group ended about 6 h 50 min after warm-up. Those 6,150 complete pages show a maximum sampled PSS increase of 67 KiB per process, no increase in descriptors or threads, and an aggregate prompt peak of 5,629 KiB. They cannot establish stability for the planned duration. The sample excludes time spent waiting for the next scheduled round.

```sh
python3 -EsB scripts/check_churn.py evidence/development/retention/alpha10-incomplete.jsonl --progress
```

Expect exit 5. The [observer](../../../scripts/observe_churn.py) keeps the original driver and comparisons. On failure only it records the page number, failed predicates, reply digest and size, known admission and cancellation messages as flags, and cgroup counters after cleanup. [Tests](../../../scripts/test_observe_churn.py) distinguish an admission refusal, wrong length and duplicate data without saving the response. Later recordings are separate attempts. Durations from different processes cannot be added to qualify a continuous soak.
