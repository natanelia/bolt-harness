# Four queries from one prompt

Grouping four literals reduced latency in 593 of 600 comparisons with four separate Bolt searches. Bolt had a lower median than the warm Codex command on the first four workloads. Codex led for a single 32 MiB file and for 8,192 small files. Direct ripgrep had a lower median than both paths in five of the six conditions.

| Input · files | Bolt grouped | Bolt serial | Codex 4 | Codex 1 | Direct 4 | Direct 1 | Wins vs Codex 4 / 1 |
|---|---:|---:|---:|---:|---:|---:|---:|
| [128 KiB · 1](find-all-128-1.jsonl) | 1.58 / 5.05 | 6.85 / 12.81 | 89.32 / 147.94 | 89.23 / 148.52 | 5.34 / 10.74 | 5.95 / 11.36 | 100 / 100 |
| [512 KiB · 1,024](find-all-512-1024.jsonl) | 34.20 / 59.78 | 83.56 / 105.52 | 97.23 / 160.38 | 98.62 / 147.18 | 17.57 / 25.67 | 20.48 / 29.39 | 99 / 99 |
| [8 MiB · 1](find-all-8192-1.jsonl) | 49.39 / 65.99 | 130.77 / 218.69 | 109.24 / 212.14 | 109.94 / 177.87 | 16.78 / 32.93 | 17.39 / 38.74 | 99 / 100 |
| [8 MiB · 1,024](find-all-8192-1024.jsonl) | 89.24 / 130.06 | 221.82 / 323.48 | 123.20 / 213.80 | 138.61 / 204.42 | 24.94 / 46.44 | 35.06 / 62.41 | 89 / 97 |
| [32 MiB · 1](find-all-32768-1.jsonl) | 182.85 / 294.64 | 511.18 / 720.58 | 149.70 / 267.45 | 152.66 / 251.18 | 53.99 / 77.18 | 53.80 / 89.99 | 22 / 22 |
| [4 MiB · 8,192](find-all-4096-8192.jsonl) | 259.59 / 392.46 | 646.45 / 861.09 | 163.02 / 268.26 | 216.04 / 306.36 | 70.54 / 105.39 | 124.31 / 194.83 | 7 / 29 |

Each cell gives p50 / p95 in milliseconds. Wins count the cycles where the grouped Bolt search finished sooner than the indicated Codex command, out of 100 in each column.

## What is timed

- One Bolt `chat -p` process per condition, attached to a pseudo-terminal. A fresh selection preceded each arm. Timings start when submitting the command and stop at the next prompt. The serial path sums four `/find` calls with the [live comparison rule](terminal-lookups.md). The grouped path uses `/find-all`. Both include echo, location, count, excerpt, policy and disclosure checks. The first search observes every selected byte twice. Each subsequent lookup observes every byte again. Input volume for the group was twice the fixture size versus five times for serial, excluding control I/O.
- One warm Codex app server per condition with an empty profile and a read-only `command/exec` request with networking disabled. Each request starts ripgrep once, using four fixed strings in a single command. Direct trials run the same command with no app server. The number after each route is the requested thread count. The command includes process launch and returns locations and byte offsets. For a single file, requesting four threads need not use all four.
- No model request, sign-in, user project or external grading. Startup, path selection and human typing time are outside the timed intervals. Binary startup samples, environment data and digests are in the linked logs. The Codex executable emitted a path alias warning during identification. The trial checked that both routes selected the same ripgrep executable. The Codex command is one reproducible tool path. A different built-in search tool, model strategy or shell configuration could change these results.

## Checks and limitations

On 25 December 2026, Linux x86-64 6.18.64, Intel Xeon Platinum 8573C, four CPU quota, 16 GiB cgroup limit. Bolt release build at `8271136` with checkpoint support, Codex CLI 0.172.0-alpha.2 and ripgrep 15.2.0. One warm-up followed by 100 cycles per condition, seeded random order of all six arms within each cycle. The host was shared. Two longer-running memory checks could occasionally overlap.

Generated TypeScript has fixed-width ASCII lines with one match near the start, one at the end, an absent term and one in the middle. Each arm had to agree with independently computed locations. The driver compared the full Bolt answer bodies, checked ripgrep offsets and multiplicities, checked read volume and rehashed the fixture and binaries. Raw trials retain every interval including outliers. This design tests sparse exact literals and warm files. It cannot establish typical latency on a developer project, performance on cold storage or overall coding speed.

Across the six conditions, median Bolt proportional set size after the grouped command ranged from 3,924 to 4,012 KiB. The largest reported process high-water mark was 4,244 KiB. These counters describe the Bolt process. They exclude the driver and other processes. Linux high-water estimates can miss short spikes.

```sh
python3 -EsB scripts/bench_find_all.py BH --codex CODEX --kib 8192 --files 1024 --cycles 100 --out trial.jsonl
python3 -EsB scripts/bench_find_all.py --audit evidence/development/find-all-8192-1024.jsonl
```
