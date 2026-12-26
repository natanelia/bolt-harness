# How sensitive is this launcher timing?

This optional diagnostic uses the same five complete blocks, in collection order. It reruns [the offline series audit](SERIES.md) before calculating anything, checks each manifest against the reviewed block and binds the summary to the canonical JSON digest of the series. It launches no controller, guest or provider. Save the output outside the input directories.

```sh
D=experiments/guest/launcher
python3 -ISB "$D/test_sensitivity.py"
python3 -ISB "$D/archive.py" --sensitivity
# For uncompressed captures supplied separately
python3 -ISB "$D/sensitivity.py" "$B1" "$B2" "$B3" "$B4" "$B5" > sensitivity.json
```

## Keep the original measure

The primary comparison remains the median of all 100 paired wall ratios. Each numerator is a repair with the retained launcher. Each denominator is its paired ordinary repair. A ratio below one favors retention. Use the [original report](SERIES.md) for absolute times, order strata, resource counters, complete attempts and the scope of verification.

| Secondary view | What it can reveal |
| --- | --- |
| `paired_receipt` | Differences between the controller interval and parent-observed exit. Setup, scheduling, shutdown and parent completion detection can all affect that gap. |
| `balanced_quartets` | Compare summed times for each adjacent check–task–task–check sequence. Each of 50 groups puts one arm first and last and the other in the middle. Equal spacing would balance a linear time trend. Unequal spacing or periodic load can still distort it. |
| `omit_one_block_wall_p50` | Entry 1 holds out the first consecutive block, entry 2 the second and so on. The range of five 80-pair medians describes sensitivity to any one block. All 100 pairs remain in the primary measure. |
| `task_first_create_no_faster` | Count pairs in which the retained launcher's first mandatory creation took at least as long as the ordinary launcher's. How many still finished sooner? This is a descriptive split by observed timing. Never drop the first creation, remove pairs or attribute its difference solely to noise. |
| `totals` | Divide total retained wall by total ordinary wall. Slower ordinary tasks get more weight here. The difference in microseconds equals the sum of the five signed components, each ordinary minus retained. Positive values favor retention. |

Repeated creation and management together show the measured balance of avoiding two creations against launcher opening, engine checks, restart validation and cleanup. The latter already includes retirement. VM execution lies inside attachment. The remainder includes packing, unassigned guest work, non-guest work and parent time outside the receipt. These are totals across observations. Adding median stage durations would give a misleading decomposition.

## Limits

Each block starts with the same order. Five sequential captures share one machine profile, workload and engine history. A long pause or a cache effect at the start of a block could favor one route. Alternation balances positions but does not make 100 independent projects. Ambient cgroup observations bracket additional verification commands outside the repair timer. They include unrelated host activity. Program identity, settlement and trace agreement cannot attest physical host identity or prove whole-machine isolation.

These secondary summaries are sensitivity checks. They provide no population confidence interval, significance test, or release recommendation. The fixture deliberately submits one bad edit before a good one. A different number of guest starts, a different storage backend, a long model pause or a cancellation can change the tradeoff. Human review, live inference and other projects are outside this measurement.
