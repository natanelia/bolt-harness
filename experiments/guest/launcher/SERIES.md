# Combine the five lanes blocks

Use Python 3.11+ and run the reader on five complete blocks in **collection order**. Each block contains 20 pairs. Keep pilot data separate. This command reads local files and writes the summary to stdout. It cannot start a repair, guest or model.

```sh
python3 -ISB "$D/series.py" "$B1" "$B2" "$B3" "$B4" "$B5" > series.json
```

Keep `series.py` and `report.py` together in a trusted folder. Save the report outside the data directories. Run each collector’s ordinary audit as well. The combined reader replays each [single-study summary](README.md), then binds the streams to that block and checks all task and effect IDs together. It requires exactly 200 verified arms, 600 fresh guest starts and 100 retired launcher leases. Each arm deliberately includes one rejected edit. A missing arm, unmatched grade, duplicate, mixed host profile, ambiguous order or incomplete run withholds the entire summary. Preserve the failed attempt and original logs.

The captured architecture, CPU, kernel, affinity, quota, memory limit, fixture, scripted actions and drivers must match. The collection windows must be ordered, the controller launch must fall within each window and cumulative cgroup CPU, throttling and OOM counters must be consistent. These checks cannot prove physical host identity. The original collector has no host UUID or boot attestation. Environment timestamps order observations only. The actual latency measurements use the parent’s monotonic clock.

## What to archive

In each block retain the original `results.jsonl` and all 40 arm directories, from `0-per_check` through `19-per_task`. Within each arm retain `run.jsonl`, `explain.jsonl`, `recover.jsonl` and their corresponding empty `run.stderr`, `explain.stderr` and `recover.stderr` files. The compressed distribution retains even the empty stderr streams. Leave the private task state in its original storage. The public replay never retrieves a journal or requires a `state/` directory.

Verify the public-only shape using the original two-pair pilot. The tests use fresh temporary copies in the test folder. They leave the supplied pilot untouched.

```sh
python3 -ISB "$D/test_series.py" "$PILOT"
```

## Replay the public files

From the trusted repository root, use Python 3.11 or later. Each block stores the exact UTF-8 contents of 241 named streams in one compressed JSON object. The [reader](archive.py) checks the names and size, reconstructs only the expected files in temporary storage and invokes the same series audit as the uncompressed data. It never expands arbitrary archive paths.

```sh
D=experiments/guest/launcher
python3 -ISB "$D/test_archive.py"
python3 -ISB "$D/test_sensitivity.py"
python3 -ISB "$D/archive.py" | cmp - "$D/blocks/series.json"
python3 -ISB "$D/archive.py" --sensitivity | cmp - "$D/blocks/sensitivity.json"
```

For an independently collected block, use `python3 -ISB "$D/archive.py" --pack "$B1" NEW.json.gz`. The printed checksum covers the uncompressed JSON, so compression metadata cannot affect it. Review the release files for sensitive content before sharing. Keep [order and timing sensitivity](SENSITIVITY.md) separate from the original comparison.

## Read the summary

- `aggregate.metrics.wall_us` measures each repair through the parent observing completion, including both rejected and correct edits. `task_over_check` divides the retained time by its paired ordinary time. Ratios below one favor retention. `per_check_minus_per_task` is the paired difference in each metric’s original units. Positive wall-time differences mean the retained launch finished sooner.
- `p50` is the median. `p95` uses nearest rank. Ratios and differences are formed per pair before summarizing. The pooled values cover all 100 pairs. `first_arm` splits results into the 50 ordinary-first and 50 retained-first pairs. `blocks` preserves the initial creation and full-wall distributions for each group of 20.
- `initial_create_us` is the mandatory first container creation in both arms. `repeated_create_us` covers only subsequent creations. `management_us` includes launcher opening, engine checks, restart validation and cleanup. Final retirement is already counted in cleanup. `repeated_create_and_management_us` compares the avoided work with the measured management cost. Keep full wall time primary. Variation in mandatory creation, VM execution or other host activity may dominate.
- `totals` accumulates all observed work per arm. The metrics overlap. Never add VM elapsed time to attachment time or CPU time to wall time. Controller CPU covers instrumented spans. QEMU CPU covers its own threads. Peak worker RSS overlaps memory mapped by QEMU. Controller PSS is sampled. Ambient throttling and OOM counters refer to the shared cgroup. Hardware cost, paid inference, human acceptance time and whole-workload peaks cannot be inferred from these records.

This is a repeated experiment on one public repair. It does not establish transfer, a promotion decision or a change to the default launcher.
