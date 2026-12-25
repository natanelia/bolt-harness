# Keeping terminal workers between commands

The earlier [repeat lookup comparison](terminal-lookups.md) found a small-file slowdown. On a 128 KiB file, keeping the same writer and cancellation monitor reduced the median for four commands from 13.20 to 5.73 ms in a fresh comparison. On an 8 MiB file the medians were similar. The tradeoff after the first command was two parked threads, one extra open descriptor and 92–108 KiB of extra median proportional memory at the prompt. These are incremental Linux process measurements.

Both builds read the same amount of source and rendered identical answers. Both ran a fresh first lookup followed by three rechecked lookups. Tree trials started with three pages of names. Each pair used the same project and command order. The driver randomized the order of the builds in each cycle. The change also removed one duplicate admission check on the path to a live scan. These trials measure the combination.

| Total input · files | First lookup | Next three | Later name pages | Whole p50 | Whole p95 | Faster of 100 | Median PSS KiB |
|---|---:|---:|---:|---:|---:|---:|---:|
| [64 KiB · 1](workers-64-1.jsonl) | 2.75 / 0.95 | 9.57 / 3.33 | — | 12.49 / 4.82 | 17.86 / 12.26 | 94 | 3824 / 3920 |
| [128 KiB · 1](workers-128-1.jsonl) | 2.85 / 1.04 | 9.55 / 4.40 | — | 13.20 / 5.73 | 19.56 / 9.36 | 97 | 3824 / 3920 |
| [128 KiB · 128](workers-128-128.jsonl) | 6.58 / 4.89 | 13.60 / 10.29 | 5.80 / 3.60 | 29.37 / 20.97 | 51.64 / 36.02 | 79 | 3784 / 3892 |
| [512 KiB · 1,024](workers-512-1024.jsonl) | 33.10 / 33.01 | 53.84 / 47.78 | 12.63 / 11.54 | 114.64 / 101.93 | 155.90 / 142.87 | 64 | 3812 / 3908 |
| [8,192 KiB · 1](workers-8192-1.jsonl) | 44.14 / 45.27 | 81.18 / 76.82 | — | 125.31 / 126.46 | 162.11 / 152.63 | 56 | 3828 / 3920 |

Each cell shows control `c36000d` followed by candidate `e96a0b8`. Times are milliseconds, with medians for individual portions. The environment and scope match the [earlier experiment](terminal-lookups.md#how-to-reproduce). Separate runs have different ambient load. Compare only within pairs. Prompt PSS excludes transient peak allocations. The samples showed one thread and three descriptors after each earlier command, three threads and four descriptors after each command with the change. Both workers start on demand. The writer can return only after an acknowledged terminal event with an empty queue. A failed flush retires the channel. Each new command has separate event state. The cancellation monitor blocks on a channel until the next command and pauses before the next editor prompt.

A separate [interactive check](workers-control.json) confirmed the same worker identities for 100 commands including failures. There were no voluntary context switches by those two threads in a 250 ms idle sample. Three cancellations of a 32 MiB lookup returned to the next prompt after 32.8, 6.6 and 21.8 ms. These three checks exercise dispatch and recovery. They cannot estimate tail latency. A separate export test under load exposed a rejected confirmation whose remaining characters could reach the editor. The input path was subsequently changed to discard the suffix. Use a current build for interactive export.

```sh
python3 -EsB scripts/bench_lookups.py CONTROL CANDIDATE --baseline-reuses --files 1 --kib 128 --cycles 100 --out trial.jsonl
python3 -EsB scripts/bench_lookups.py --audit evidence/development/workers-128-1.jsonl
python3 -EsB scripts/check_terminal_workers.py CANDIDATE
```
