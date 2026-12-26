# Search and large reads

26 December 2026 · Linux x86-64 · Intel Xeon Platinum 8573C · four-CPU quota · Rust release `53bdf00` · Codex CLI 0.172.0-alpha.2 · ripgrep 15.2.0 (rev e89fff89ac) · /usr/bin/sed (GNU sed) 4.9

**Choose by workload.** For four known literals in a single 32 MiB file, a grouped Bolt query took 54.014 / 69.984 ms at p50 / p95. With 8,192 small files, it took 180.820 / 257.202 ms. The same 4 MiB in one file took 7.875 / 13.697 ms. Directory traversal, scope checks and open costs matter even when the total byte count is smaller.

## Four literal searches

The numbers are **p50 / p95 in milliseconds**. Each condition has 100 randomized rounds after one excluded warm-up. All series use the same generated, fixed-width ASCII TypeScript within a workload. The small files sit in one directory with no unrelated inputs. `j1` and `j4` limit ripgrep to one and four threads. Codex uses its warm app server to run the same `rg` command as the direct control. The local tests call no inference service.

| Workload and raw samples | Bolt grouped | Bolt separate | Codex j1 | Codex j4 | Direct j1 | Direct j4 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [128 KiB](find-128-1.jsonl) | 0.999 / 3.553 | 4.049 / 9.425 | 50.288 / 91.378 | 50.387 / 114.230 | 3.708 / 8.085 | 3.928 / 8.746 |
| [8 MiB](find-8192-1.jsonl) | 13.890 / 20.531 | 37.532 / 53.840 | 61.251 / 139.913 | 61.084 / 158.099 | 10.423 / 22.641 | 10.176 / 19.101 |
| [32 MiB](find-32768-1.jsonl) | 54.014 / 69.984 | 139.873 / 184.017 | 80.087 / 134.215 | 79.038 / 140.677 | 30.456 / 48.557 | 30.753 / 54.031 |
| [4 MiB](find-4096-1.jsonl) | 7.875 / 13.697 | 22.115 / 33.095 | 56.892 / 122.709 | 59.220 / 155.799 | 7.328 / 12.838 | 7.584 / 15.480 |
| [4 MiB across 1,024 files](find-4096-1024.jsonl) | 35.024 / 57.152 | 86.196 / 124.777 | 68.366 / 142.563 | 64.817 / 101.327 | 16.611 / 26.433 | 13.551 / 21.042 |
| [4 MiB across 8,192 files](find-4096-8192.jsonl) | 180.820 / 257.202 | 459.543 / 593.634 | 148.910 / 246.015 | 108.883 / 188.682 | 90.317 / 149.470 | 49.842 / 64.779 |

Bolt’s grouped query beat the four-thread Codex command in 97 of 100 paired rounds on the 32 MiB file and 4 of 100 on the 8,192-file directory. Direct four-thread ripgrep had the lowest median of those three paths on both workloads. A file count or byte count alone cannot predict the result.

The first table includes one-thread and four-thread results for every shape. The web chart shows the fixed four-thread comparison. A ripgrep thread limit does not imply four-way parallelism inside a single file.

The next table reports **how often one Bolt group finished sooner** than the named path in the same round, out of 100. The memory column gives p50 / p95 PSS for the warm Bolt process immediately after the grouped query. It excludes the terminal emulator and benchmarking driver. These counters do not establish peak memory or retention on large projects.

| Workload | Grouped PSS · MiB | vs separate | vs Codex j1 | vs Codex j4 | vs direct j1 | vs direct j4 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 128 KiB | 4.582 / 4.582 | 96 | 100 | 100 | 94 | 99 |
| 8 MiB | 4.586 / 4.586 | 100 | 100 | 100 | 22 | 16 |
| 32 MiB | 4.590 / 4.590 | 100 | 98 | 97 | 3 | 5 |
| 4 MiB | 4.586 / 4.586 | 99 | 100 | 100 | 41 | 46 |
| 4 MiB across 1,024 files | 4.605 / 4.668 | 99 | 99 | 98 | 1 | 0 |
| 4 MiB across 8,192 files | 4.602 / 4.602 | 100 | 28 | 4 | 3 | 0 |

**Median paired time ratios.** Divide the grouped Bolt time by the corresponding time in each round, then take the median of those 100 ratios. Below 1 means the grouped query took less time. The paired ratio can differ from a ratio of the two medians. These observations come from a single host and workload family.

| Workload | vs separate | vs Codex j1 | vs Codex j4 | vs direct j1 | vs direct j4 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 128 KiB | 0.280 | 0.019 | 0.020 | 0.287 | 0.277 |
| 8 MiB | 0.373 | 0.216 | 0.222 | 1.336 | 1.416 |
| 32 MiB | 0.385 | 0.668 | 0.664 | 1.757 | 1.739 |
| 4 MiB | 0.356 | 0.136 | 0.129 | 1.064 | 1.040 |
| 4 MiB across 1,024 files | 0.396 | 0.511 | 0.528 | 2.105 | 2.551 |
| 4 MiB across 8,192 files | 0.393 | 1.171 | 1.500 | 1.963 | 3.482 |

- The queries ask for the first, last and middle identifiers and one absent identifier. The [driver](../../../scripts/bench_find_all.py) requires the same three locations and matching identifiers plus the same absence. Ripgrep also returns exact byte offsets. Bolt reports excerpts, result counts and a stable 12-character revision prefix. Bolt rechecks the selected source before disclosing results. The driver rehashes the input and executables when the series ends.
- Bolt runs `/find-all` once or `/find` four times on one open terminal. In each arm `/clear` and the initial `/read` or `/context` selection occur before the query clock. Timing starts at command submission and ends on the next complete prompt. Both paths pay for the first query’s independent recheck. The additional separate queries reuse the selection. The four-command figure sums four nonoverlapping intervals.
- Each direct control starts a fresh `rg` process. Codex sends `command/exec` with an absolute binary path, a read-only sandbox policy and tool networking disabled. The command uses `-nHFbo` with four fixed strings, no ignore rules or config, and includes hidden files. The command runs system ripgrep. It measures Codex as a local command executor. There is no model decision, native filesystem request or project plugin.
- The machine stays warm between rounds. Each workload starts its terminal and server once. The following observations are **single setup times** in milliseconds, excluded from all query percentiles. They cannot establish a typical startup cost.

| Workload | Bolt prompt | Codex initialized |
| --- | ---: | ---: |
| 128 KiB | 4.548 | 316.221 |
| 8 MiB | 2.126 | 297.840 |
| 32 MiB | 3.267 | 265.193 |
| 4 MiB | 4.515 | 264.090 |
| 4 MiB across 1,024 files | 2.627 | 265.662 |
| 4 MiB across 8,192 files | 1.769 | 326.077 |

## Eight excerpts in a 32 MiB file

Read eight disjoint groups of four 64-byte lines, spread from the beginning to the end of one TypeScript file. The [driver](../../../scripts/bench_ranges.py) checks every one of the 2,048 returned bytes. This measures targeted reads. Sending 32 MiB to a user or model would be a different workload.

| Path | p50 / p95 · ms | Faster Bolt rounds |
| --- | ---: | ---: |
| Fresh `bh --json read` | 56.190 / 80.667 | — |
| Warm Codex with one `sed` | 99.457 / 130.323 | 97/100 |
| Direct `sed` | 51.472 / 66.193 | 29/100 |

Bolt starts a fresh process, screens and observes the source, rechecks identity and returns the cited ranges in one result. Its interval includes Python JSON decoding and checking the offsets. Its internal counters for observation and recheck were 34.617 / 47.939 ms and 18.411 / 24.546 ms respectively. These counters are part of total time. Percentiles of components need not add up.

The median paired time ratio was 0.571 against Codex and 1.099 against direct `sed`. Both `sed` arms request the same eight line intervals in one invocation. Codex initialization took 388.416 ms once, outside the repeated command timings. The direct program does less work than Bolt. These figures do not compare a live model’s choice of tools, the cost of locating unknown lines, cold disk behavior or repository-wide correctness.

## Reproduce

On Linux with Python 3.11+ from a full Bolt package, audit the saved results without launching any CLI.

```sh
for log in evidence/alpha7/files/find-*.jsonl
do
  python3 -EsB scripts/bench_find_all.py --audit "$log"
done
python3 -EsB scripts/bench_ranges.py --audit evidence/alpha7/files/excerpts.jsonl
```

The following optional live comparison starts Codex with an empty profile. It requires the Linux sandbox, installed Codex CLI, system ripgrep and GNU sed. Use fresh output paths. For the other search shapes set `--kib` and `--files` to the pair in each log name. These 100-round experiments take longer than [Bolt’s short diagnostic](../../../docs/FILE_TOOLS.md#run-the-short-diagnostic-without-a-client).

```sh
python3 -EsB scripts/bench_find_all.py ./bh --codex "$(command -v codex)" --kib 32768 --files 1 --cycles 100 --out new-search.jsonl
python3 -EsB scripts/bench_ranges.py ./bh --codex "$(command -v codex)" --kib 32768 --no-serial --cycles 100 --out new-read.jsonl
```

[Raw excerpts](excerpts.jsonl) · [Five-CLI comparison](../cli/README.md)
