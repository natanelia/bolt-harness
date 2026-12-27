# From Enter to a cited answer

A question can repeat a lot of filesystem work before the model sees it. This trial moved the already approved file selection into the task, stored smaller identity records and moved repeated freshness checks to the actual dispatch boundary. The 8,192-file median fell by 40% end to end and 52% before the model received its first request. The median sampled peak for the controller fell by 44%. Small projects saw less benefit. At 101 files the last step increased p95 by 0.5 ms and sampled memory was close across builds.

The answer in every trial identified the exact definition in a file outside the initial 24-path list. An authenticated, scripted local peer requested a literal search, then cited the returned span. The fixture rejected disclosure of a synthetic secret. A separate review of each receipt checked the citation, file inventory, read-only scope, decision count and terminal event. The checkout and all four executables matched their initial fingerprints after each series.

## Measurements

Each cell gives median / p95. The first two columns of times begin at the same Enter keypress. They overlap.

| Files | Build | First request received, ms | Answer and composer ready, ms | Sampled controller peak PSS, MiB |
| ---: | --- | ---: | ---: | ---: |
| 101 | preroute | 8.6 / 15.1 | 16.6 / 25.8 | 6.5 / 6.6 |
| 101 | route | 6.8 / 10.8 | 14.4 / 20.1 | 6.5 / 6.6 |
| 101 | compact | 6.9 / 10.4 | 15.1 / 20.6 | 6.5 / 6.7 |
| 101 | guard | 5.9 / 9.1 | 13.1 / 21.1 | 6.6 / 6.7 |
| 1,024 | preroute | 65.2 / 85.7 | 111.5 / 150.2 | 8.3 / 8.4 |
| 1,024 | route | 45.0 / 65.7 | 89.4 / 118.0 | 7.7 / 7.9 |
| 1,024 | compact | 41.8 / 56.3 | 89.4 / 115.4 | 7.1 / 7.3 |
| 1,024 | guard | 34.9 / 52.8 | 78.0 / 107.7 | 7.2 / 7.3 |
| 8,192 | preroute | 633.1 / 1,054.2 | 1,086.4 / 1,585.6 | 25.0 / 25.1 |
| 8,192 | route | 422.1 / 685.4 | 830.2 / 1,234.7 | 19.3 / 19.4 |
| 8,192 | compact | 397.3 / 585.0 | 794.4 / 1,116.2 | 13.8 / 14.0 |
| 8,192 | guard | 302.9 / 489.2 | 652.3 / 980.6 | 13.9 / 13.9 |

## Scope and replay

- Linux x86-64 6.18.64, Intel Xeon Platinum 8573C, Python 3.12.14, Rust 1.100.1. Warm generated checkout on tmpfs, 512-byte filler files. Each question starts a fresh pseudo-terminal and private store with Read only selected before timing. Startup, interactive approval and post-run review are outside the interval. Every round runs all builds in seeded random order. Each size has one warm-up and 100 recorded rounds per build.
- Builds in order are `2810a6f`, `9cfe196`, `112e88a` and `2737a3f`. All use the checkpoint feature, release with LTO off and 16 codegen units. Earlier development builds predate a correction to the build input inventory. Use the executable digests in each header to identify the artifacts.
- The samples measure hardware and scheduling on one host. The peer does no inference. There is no provider latency, guest or human evaluation here. PSS sampling can miss peaks and covers the controller alone. Process read counters include cached and non-source reads. The captures include the host load, cgroup counters, RSS high-water marks and CPU observations. Comparisons between revisions include all changes in between them.
- Recompute all twelve distributions and validate each raw series from the repository root.

```sh
for n in 101 1024 8192
do
  python3 -IB scripts/bench_project_chat.py --audit "evidence/development/project-turn/chat-r3-$n.jsonl"
done
```

For a fresh run pass one `--arm NAME EXECUTABLE` per distinct binary, `--files N --width 512 --cycles 100 --out NEW.jsonl` to the same script. The header records the script fingerprint. Preserve that version for archive replay.
