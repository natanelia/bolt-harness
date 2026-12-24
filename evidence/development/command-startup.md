# Deferring command setup

Bolt asks clap to construct detailed parsing rules when a command is selected. Descriptions, command names and aliases still exist at startup. This cuts work even when the user runs a single local command. The CLI unit test explicitly constructs all subcommands to check the complete argument graph.

Two independent runs paired `152228a` (eager) with `bb3495c` (deferred). Per run and arm there was one warm-up and 100 measured launches per operation. In each pair the order was randomized and balanced. The driver checked all 39 help texts, including nested commands and aliases, for byte equality. It verified the exact text returned, hit offsets, a miss, cited answer, fresh live revision, success status and lack of working or state writes as applicable. [CPU 2](cmd-deferred-cpu2.jsonl) and [CPU 3](cmd-deferred-cpu3.jsonl) contain all samples.

| Operation | CPU 2 eager p50 / p95 ms | CPU 2 deferred | CPU 3 eager | CPU 3 deferred |
| --- | ---: | ---: | ---: | ---: |
| Version | 2.70 / 6.40 | 1.31 / 4.40 | 3.10 / 4.95 | 1.66 / 3.47 |
| Read one small file | 3.70 / 8.30 | 3.05 / 5.67 | 3.92 / 5.85 | 3.09 / 4.72 |
| Search for two literals | 3.63 / 7.64 | 3.34 / 6.79 | 4.10 / 6.59 | 3.44 / 5.94 |
| Answer one focused question | 4.79 / 11.91 | 4.38 / 8.45 | 5.10 / 8.97 | 4.81 / 7.15 |

Both versions ran as fresh musl release processes with the checkpoint feature. The file was a 27-byte Python snippet. The attached session sent a scripted answer and used no history. Timings include fork, launch, command evaluation and exit. A small C++23 parent recorded `wait4` counters. The median per-process peak RSS on CPU 2 dropped from 2,932 to 2,484 KiB for version, 3,700 to 3,652 KiB for read, 3,832 to 3,776 KiB for search and 4,312 to 4,296 KiB for ask. The medians on CPU 3 were the same except for the original ask at 4,304 KiB. Peak RSS is a process estimate, distinct from PSS, private capacity and guest memory.

Across the two runs, elapsed time improved in 148 of 200 read pairs, 129 of 200 search pairs and 113 of 200 ask pairs. The ask difference is small and noisy. There was no remote request, project execution or human wait. The machine was a shared Linux x86-64 host with an Intel Xeon Platinum 8573C and kernel 6.18.64. Do not extrapolate these startup differences to a full repair.

```sh
python3 scripts/bench_commands.py /absolute/path/trial --control /absolute/path/control \
  --cpu 2 --cycles 100 --out run.jsonl
```
