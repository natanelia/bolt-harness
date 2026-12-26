# Directory name storage

Bolt stores the UTF-8 bytes of one directory's names together and sorts ranges into those bytes. Directory traversal reuses the validated parent and checks each child and the combined path length. Full paths still determine the source revision. Changes to the root, selected names, contents, permissions or metadata trigger the same checks as before.

The primary question was peak memory on a directory with many siblings. On 8,192 files in one directory the median process high-water estimate fell by 208 KiB, from 4,944 to 4,736 KiB. That trial won only 49 of 100 time comparisons and had a worse p95. Keep this as a memory change. The results do not establish a general speed improvement.

## Paired observations

[Control 77b59e8](../terminal-start/77b59e8.jsonl) and [packed 5d7a208](5d7a208.jsonl) use the same Linux x86-64 musl release settings and LLVM 23. The executable grew from 7,121,552 to 7,125,744 bytes. All rows have 100 measured pairs, one excluded warm-up and the same eight search terms. Each process returned the same seven exact locations and the same revision for its workload. Time columns show p50 / p95 in milliseconds. RSS is the Linux child peak estimate from wait4. All memory entries are medians in KiB.

| Directory layout | Files × bytes | Control ms | Packed ms | Faster | RSS before → after |
| --- | ---: | ---: | ---: | ---: | ---: |
| [64 siblings](names-1024-512.jsonl) | 1,024 × 512 | 37.084 / 74.162 | 35.222 / 80.457 | 63 | 4,440 → 4,352 |
| [64 siblings](names-1024-8192.jsonl) | 1,024 × 8,192 | 80.377 / 135.476 | 76.331 / 120.770 | 63 | 4,440 → 4,352 |
| [64 siblings](names-8192-512.jsonl) | 8,192 × 512 | 282.333 / 410.813 | 233.828 / 420.983 | 57 | 4,440 → 4,352 |
| [Single directory](siblings-1024-512.jsonl) | 1,024 × 512 | 31.792 / 62.086 | 30.575 / 60.033 | 54 | 4,440 → 4,356 |
| [Single directory](siblings-8192-512.jsonl) | 8,192 × 512 | 272.830 / 464.841 | 269.170 / 520.937 | 49 | 4,944 → 4,736 |

26 December 2026. Intel Xeon Platinum 8573C, warm synthetic Python and TypeScript sources, Linux 6.18.64, CPUs 2 and 3 in a shared container with a four-CPU quota. Other work included the retention exercise and a render on another CPU. The first three recordings predate the optional flat layout. Their driver is the version at 77b59e8. The last two use the driver at 973942b. The current reader reconstructs both layouts, the result locations, the random order and all reported wall-time percentiles. Run from the repository root.

```sh
python3 -EsB scripts/audit_reader.py evidence/development/siblings/siblings-8192-512.jsonl
taskset -c 2,3 python3 -EsB scripts/bench_tree.py "$PACKED" --control "$CONTROL" --counters --cycles 100 --files 8192 --width 512 --flat --out wide.jsonl
```
