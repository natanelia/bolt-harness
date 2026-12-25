# Searching a live tree through Bolt and Codex

One generated project held 1,024 Python and TypeScript files in 16 directories. Each file was 512 bytes. Each request searched the same eight literal strings. Seven occurred once on the second line, and one was absent. All 505 invocations, including warm-ups, returned the required paths, line numbers and byte offsets. The project fingerprint was unchanged and all Bolt results carried one revision. [Raw trials](tree-codex-1024.jsonl) include randomized order, host counters, versions, digests and expected answers.

| Command path | p50 ms | p95 ms |
| --- | ---: | ---: |
| Bolt `f51b3ab`, new process | 46.47 | 58.71 |
| Codex `command/exec` running ripgrep, one thread | 94.04 | 165.68 |
| Codex `command/exec` running ripgrep, four threads | 93.22 | 149.75 |
| Direct ripgrep, one thread | 20.28 | 44.86 |
| Direct ripgrep, four threads | 19.56 | 29.78 |

The Bolt process finished ahead of the one-thread Codex request on 100 of 100 paired cycles and ahead of the four-thread request on 99. Four-thread ripgrep alone finished ahead of Bolt on all 100. That timing helps distinguish file access from harness overhead. Bolt checks file types, links, modes, resource limits, encoding and disclosure eligibility, produces short excerpts, and repeats the entire walk and content digest before releasing matches. The other commands return locations. Bolt's median to the first complete observation was 21.77 ms. Revalidation and summary setup took 17.72 ms. The remaining process and presentation time was 6.42 ms at the median. Quantiles of separate phases need not add up to the total.

This measures local file work. Inference, verification, human review, billing and agent success are outside the test. Codex used one running app-server with an empty profile and its read-only sandbox, with network access disabled for the worker. The server took 630 ms to start, excluded from all comparisons. The client reported a PATH alias warning under its disposable profile. The script checked that Codex ran the same ripgrep path as the raw process. There was no sign-in.

## Reproduction

Use Linux x86-64, an Intel Xeon Platinum 8573C, kernel 6.18.64, four CPUs of cgroup quota, a 16 GiB cgroup limit, ripgrep 15.2.0 and Codex CLI 0.172.0-alpha.2. Bolt used the release Linux musl build with the checkpoint feature. The script at `1b517d2` uses one unmeasured warm-up and 100 measured observations per command below. The machine was shared. No caches were flushed. Run the benchmark in an empty output location.

```sh
python3 scripts/bench_tree.py /absolute/path/bh --codex /absolute/path/codex \
  --files 1024 --width 512 --cycles 100 --out tree-codex-1024.jsonl
```

## Narrowing the tree by name

Bolt `189173b`, direct ripgrep and the same running Codex app-server configuration searched for eight literals with `--glob 'focus_*'`. The two selected files per directory included both Python and TypeScript. The first seven literals occurred once each in the permitted files. The eighth was present only in a file outside the filter. The scripts checked the paths, line numbers and exact byte offsets on every request, including the negative case. Bolt also had to report exactly 32 or 256 files, their bytes, the omitted count, the requested filter and one stable revision per run. Each run passed all 505 comparisons including warm-ups.

| Command path | [1,024 files, 32 selected](filtered-1024.jsonl) p50 / p95 ms | [8,192 files, 256 selected](filtered-8192.jsonl) p50 / p95 ms |
| --- | ---: | ---: |
| Bolt, new process | 13.22 / 24.33 | 61.73 / 139.86 |
| Codex command, one ripgrep thread | 89.75 / 129.26 | 134.12 / 228.97 |
| Codex command, four ripgrep threads | 96.20 / 149.10 | 137.30 / 226.06 |
| Direct ripgrep, one thread | 8.97 / 16.54 | 28.32 / 53.98 |
| Direct ripgrep, four threads | 15.11 / 28.53 | 31.78 / 50.41 |

Bolt finished first against the one-thread Codex command on 100 and 96 of the paired trials respectively. Against the four-thread command those counts were 100 and 98. Direct one-thread ripgrep had the lowest median in both sizes. The gap to Codex narrowed on the larger tree. At 8,192 files, Bolt took 29.50 ms to make the initial observation and another 24.22 ms to recheck it at the median. Revalidation still matters when the result includes a claim about missing matches.

Use the reproduction environment above, with the version of `scripts/bench_tree.py` that added `--filtered`. Invoke it twice with `--filtered --width 512 --cycles 100` and `--files 1024` or `--files 8192`. Server initialization took 425 and 613 ms respectively and is excluded. The unfiltered table above used another build and fixture. These trials measure the specified command paths on generated projects and provide no end-to-end comparison of agents.

[Four terminal sessions](filtered-tty-release.json) with the same Bolt executable checked equivalent startup and interactive selections, including expiry of a previous result and page cursor. Repeat with `python3 scripts/check_path_filters.py /absolute/path/bh --out terminal.json`.

## Reusing the directory buffer

On Linux, tracing showed that a directory of 64 ordinary files could take four listing calls and three different buffer sizes per pass. Build `48a1fea` reuses one 16 KiB buffer and opens the listing relative to the directory already in hand. It copies only selected names and checks metadata when the filesystem cannot identify a type. The file-open and post-read checks, the second traversal, ordering and scope digest remain in place. The portable reader is the control for entry classification on Linux and remains the implementation elsewhere.

Each row below compares `189173b` with `48a1fea` using the same Linux x86-64 checkpoint release profile. The script ran one warm-up and 100 pairs per row in randomized order. Both commands ran to completion each time. The driver checked both against the expected answers and required one matching revision throughout. These are separate runs from the Codex measurements. The C++23 helper times a fresh process and uses Linux `wait4` counters, including the child's peak RSS. That measure includes mapped code and excludes other processes.

| Tree and raw samples | Wall p50 / p95 ms, prior → revised | CPU p50 ms, prior → revised | Peak RSS p50 KiB, prior → revised | Revised finished first |
| --- | ---: | ---: | ---: | ---: |
| [8,192 files, 256 selected](listing-large.jsonl) | 49.53 / 65.95 → 36.48 / 54.26 | 48.28 → 35.07 | 3,512 → 3,576 | 87 / 100 |
| [1,024 files, 32 selected](listing-small.jsonl) | 11.86 / 20.13 → 9.78 / 16.44 | 9.77 → 8.54 | 3,512 → 3,576 | 69 / 100 |
| [1,024 files, all selected](listing-all.jsonl) | 42.08 / 55.06 → 40.98 / 51.48 | 40.84 → 39.74 | 3,520 → 3,584 | 65 / 100 |

For the larger filtered tree the median paired wall-time ratio was 0.728. Median minor faults fell from 544 to 303. The RSS medians rose by 64 KiB on all three conditions. The buffer itself accounts for at most 16 KiB of requested capacity. Mapping, allocator and image layout contributions have not been separated. Keeping this Linux change favors the filtered workload, with a small measured memory cost. These local observations do not meet the multi-project promotion gate in the PRD.

`python3 scripts/bench_tree.py NEW --control PRIOR --files 8192 --width 512 --filtered --counters --cycles 100 --out fresh.jsonl` reproduces the first row with the two named binaries. Repeat at 1,024 files with and without `--filtered` for the others.

## Reuse directory prefixes

The next paired comparison used `28d5611` and `acc40e8`. For each directory Bolt now resolves the shared part of every glob once, compares excluded names without a lowercase copy and builds full paths only for directories and surviving files. The two live walks still independently check path membership, content and identity. The private scope selector uses the same matching rule.

| Tree and raw samples | Wall p50 / p95 ms, prior → revised | CPU p50 ms, prior → revised | Peak RSS p50 KiB, prior → revised | Revised finished first |
| --- | ---: | ---: | ---: | ---: |
| [8,192 files, 256 selected](names-large.jsonl) | 34.91 / 57.26 → 26.17 / 39.13 | 33.97 → 24.64 | 3,644 → 3,644 | 84 / 100 |
| [1,024 files, 32 selected](names-small.jsonl) | 9.02 / 16.73 → 7.62 / 15.06 | 7.59 → 6.47 | 3,644 → 3,644 | 65 / 100 |
| [1,024 files, all selected](names-all.jsonl) | 42.20 / 71.08 → 39.86 / 59.38 | 41.12 → 38.16 | 3,508 → 3,508 | 66 / 100 |

The same Linux protocol, 512-byte generated files and one warm-up per arm apply. All 606 runs agreed on their respective scopes and results. The 8,192-file median paired ratio was 0.748. A preliminary build before visibility and test changes also improved the larger filtered workload, with wall p50 33.63 → 26.83 ms. Its smaller workloads had higher p95 times, 16.28 → 19.09 ms filtered and 68.25 → 70.80 ms unfiltered. See the preliminary [large](names-probe-large.jsonl), [small](names-probe-small.jsonl) and [unfiltered](names-probe-all.jsonl) samples. Small-tree tail latency needs more trials on a quiet host. These are local tool measurements. They say nothing about provider speed or cost.

## Whole repair with private directory grants

The live search experiments measure one two-pass search. Private changes also recheck the directory inventory and source bytes at action and delivery boundaries. On Linux, `239078c` uses the borrowed directory reader on these walks. It keeps one 16 KiB scratch buffer per active level for reuse across siblings. Depth is bounded by the 16-component path limit. The prior release-profile build `9d76ce8` uses the portable directory iterator throughout. Directory identity, entry limits, path membership, approval and byte checks apply in both arms.

Each fresh process opens the task, checks the baseline, inspects one approved file via `--focus`, accepts a scripted private replacement, checks the new revision, records its outcome and exits. These synthetic repairs use a four-example host text contract and an attached client. The controller supplies no model call, guest execution or human review. Each condition had one warm-up pair and 100 pairs with random order, warm files and independent journals. The driver checks the exact approved paths, the expected unified patch and both observation digests every time. It checks the full project fingerprint before and after the comparison.

| Fixture and raw samples | Wall p50 / p95 ms, prior → revised | First eligible p50 ms | CPU p50 ms | Peak RSS p50 KiB | Revised finished first |
| --- | ---: | ---: | ---: | ---: | ---: |
| [One edit and 32 of 8,192 neighbors](private-filtered.jsonl) | 155.29 / 216.39 → 106.33 / 166.21 | 117.76 → 79.24 | 139.85 → 90.70 | 4,624 → 4,624 | 95 / 100 |
| [One edit and 60 of 60 neighbors](private-all.jsonl) | 44.49 / 67.17 → 44.14 / 64.85 | 29.67 → 28.60 | 29.45 → 28.01 | 4,604 → 4,604 | 54 / 100 |

The filtered workload had a median paired wall-time ratio of 0.692 and CPU ratio of 0.658. Median sampled controller PSS was 4,380 → 4,360 KiB filtered and 4,388 KiB on both unfiltered runs. This supports using the shared reader for a large filtered tree. There is little evidence of a benefit on the 61-file fixture. These two projects do not establish a general advantage for real agent sessions.

```sh
python3 -EsB scripts/bench_seal.py NEW --control PRIOR --cycles 100 --out filtered.jsonl
python3 -EsB scripts/bench_seal.py NEW --control PRIOR --cycles 100 --unfiltered --out small.jsonl
```

Omit `--cycles` for five quick diagnostic pairs. Run on Linux with a C++23 compiler for the child counter helper. The raw captures include the executable and script digests, host, environment samples, order, individual measurements and summaries.
