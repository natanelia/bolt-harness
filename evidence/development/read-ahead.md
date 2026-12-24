# Measuring parallel reads before keeping them

Bolt keeps a single reader on this path. On both local trees the fastest multi-reader configuration took longer than a single reader in the same binary, including at p95. This is one Linux storage and scheduling environment. High-latency remote filesystems could behave differently.

| Code and raw samples | Bytes per file | Serial p50 / p95 ms | 2 helpers | 3 helpers | 4 helpers |
| --- | ---: | ---: | ---: | ---: | ---: |
| [bd1046b](readers-1024.jsonl) | 512 | 43.15 / 57.63 | 80.11 / 131.31 | 92.26 / 131.07 | 90.55 / 115.10 |
| [bd1046b](readers-8k.jsonl) | 8,192 | 88.14 / 143.50 | 234.33 / 357.48 | — | 407.19 / 554.54 |
| [37ac8d7](blocks-1024.jsonl) | 512 | 42.25 / 64.78 | 54.79 / 99.96 | — | 54.28 / 92.74 |
| [37ac8d7](blocks-8k.jsonl) | 8,192 | 82.10 / 97.09 | 96.45 / 130.03 | — | 90.96 / 111.00 |

Every condition had one warm-up and 100 timed trials in randomized order. Each trial used a fresh release process, the same 1,024 alternating Python and TypeScript files, seven exact matches and a miss. The harness checked the full set of locations, the revision and the final input fingerprint. Each trial covered the command from launch to exit, including both walks. Percentiles use nearest ranks. The separate `control` arm in each file used a serial build from `bb3495c`. Host counters and executable digests are in each header. See the [Codex comparison](tree-search.md) for a different experiment with that workload.

In the first version each helper returned individual short files for the controller to consume in order. On the 8 KiB fixture, the median minor page fault count rose from 400 to 7,997.5 and median voluntary switches from 5 to 1,409 with four helpers. The second version reused 128 KiB blocks and batched more files. Four helpers then saw 602 faults and 147 switches. Their median process peak was 4,360 KiB versus 3,720 KiB serial. Two helpers reduced CPU time on this fixture but still delayed the answer. The two builds ran at different times. The paired control within each run is a stronger basis for the decision than any comparison across runs.

To repeat, build each historical commit separately in release mode for Linux x86-64 musl with the `checkpoint` feature. Use the current measurement script with the corresponding binaries. Supply `--workers 3` only for the first build's 512-byte trial.

```sh
python3 scripts/bench_tree.py "$TRIAL" --control "$SERIAL" --files 1024 \
  --width 8192 --cycles 100 --counters --workers 2 --workers 4 --out trial.jsonl
```

The C++23 measurement helper uses Linux `wait4` and is compiled before timing. Bolt no longer accepts the experimental `--workers` option. The historical implementations, including their tests, remain available at the revisions above.
