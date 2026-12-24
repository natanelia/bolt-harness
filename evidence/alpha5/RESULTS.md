# Bolt alpha.5 file performance

**The direct Bolt tool returned the requested bytes faster at p50 and p95 on all three synthetic workloads.** When Codex itself calls Bolt over MCP, the client and protocol add work. The two experiments below isolate those costs. Neither times model inference, a user's review or an autonomous repair.

## Direct local file tools

Times are in milliseconds, shown as **p50 / p95**. Lower is better. Each cell covers 100 measured trials after one excluded warm-up. The ratio divides the native Codex tool's p50 by the Bolt tool's p50. Wins count individual paired trials with lower Bolt latency.

| Workload | Bolt alpha.5 | Codex app-server | Bolt alpha.4 | Median ratio | Bolt wins |
| --- | ---: | ---: | ---: | ---: | ---: |
| Find and return one matching line | 3.805 / 6.646 | 60.586 / 90.673 | 8.025 / 18.091 | 15.92× | 100/100 |
| Read nine files, 99,000 bytes | 1.800 / 4.825 | 4.166 / 8.285 | 14.900 / 24.982 | 2.31× | 88/100 |
| Read one 128 KiB file | 2.290 / 5.813 | 4.037 / 9.114 | 16.828 / 25.328 | 1.76× | 80/100 |

**Method.** A fresh Bolt process finished opening and validating its selected sources before each timed request. Timing runs from the first request prompt to a complete result and the next prompt. The harness must finish with the correct versioned citation or citations. An independent `bh review` then checks the stored receipt. Native Codex operations use an already running official CLI app-server in an empty temporary profile. Each trial sends a new request and checks the response. Codex makes no source snapshot, citation or receipt commitment in the native file calls.

- **Search.** A single, known literal occurs in one line across 61 selected files totaling 369,651 bytes. Bolt searches its already selected text in memory and can return a short unique line and span immediately. Alpha.4 requires a second inspection. The Codex control runs one read-only, network-disabled `command/exec` using `rg -nHF` with one worker. Its output already gives the exact line, path and number. This comparison includes sandbox and process setup for that command. It does not establish a speed advantage over the ripgrep search algorithm.
- **Nine reads.** Bolt issues one grouped inspection, reconstructs three pages in order and cites nine spans. All nine native `fs/readFile` requests are pipelined in one flush. Replies are decoded and matched by ID. Sequential Codex reads were 11.321 / 18.740 ms and are excluded from the headline comparison.
- **Large read.** One Bolt inspection reconstructs four UTF-8 pages and cites a single file. The previous Bolt build needed eleven requests and eleven spans. Codex returns the full file in one base64 response. Both clients reconstruct all 131,072 bytes.

The direct series took 36.21 s including the previous-version control, startup, warm-ups, validation and per-task review lookups. One client initialization took 397 ms. The [short command](../../docs/FILE_TOOLS.md) skips the old build and uses three cycles. One [diagnostic run](quick.log) took **1.69 s**, including the fresh client. Its [raw data](quick.jsonl) uses metadata and versions only.

## Fresh Bolt process and memory

Times include startup, selection, decision transport, final source rechecks, saving the receipt and exiting. The separate audit subprocess is outside this interval. No inference, guest, human review or network transfer is included. Each row uses 100 new processes. Phase medians cannot be summed to obtain the overall median.

| Workload | Open p50 / p95, ms | Full alpha.5 p50 / p95, ms | Full alpha.4 p50 / p95, ms | Alpha.5 controller PSS p50 / p95, KiB |
| --- | ---: | ---: | ---: | ---: |
| Search | 16.667 / 25.805 | 34.023 / 46.755 | 39.658 / 68.719 | 2,792 / 2,792 |
| Nine reads | 8.038 / 11.636 | 15.841 / 22.659 | 30.919 / 44.608 | 2,472 / 2,520 |
| 128 KiB | 7.267 / 13.120 | 14.567 / 25.317 | 30.991 / 43.126 | 2,516 / 2,568 |

PSS means proportional set size. These are percentiles of each controller's largest sample. A sample can miss short peaks. PSS excludes the external driver, client, guest and OS file cache. On this fixture, starting and validating a new task took longer than reading the requested bytes. The earlier [controller and guest study](../../docs/OPTIMIZATION.md) is a different release and workload.

## Inside one Codex client

Each measured pair shares a single fresh official Codex app-server and a synthetic ten-file selection. It performs two paired requests, first nine files and then one 128 KiB file. The order of the native and MCP arms is balanced separately for each request. The client receives all file bytes, ten matching citations, a terminal receipt and an identical saved review in every measured trial. These are local RPC timings. No model read the files.

| Within the official client, 100 pairs | Bolt over MCP p50 / p95, ms | Native Codex p50 / p95, ms | Bolt wins |
| --- | ---: | ---: | ---: |
| Nine files | 10.885 / 25.303 | 7.766 / 25.903 | 24/100 |
| One 128 KiB file | 11.858 / 21.448 | 3.969 / 10.364 | 3/100 |

**The native file APIs had lower medians inside Codex.** The app-server connected in 505.4 / 943.3 ms. Total process lifetime including all four read calls, finish and shutdown was 637.7 / 1,119.4 ms. The Codex process sampled 47,206 / 48,260 KiB PSS after opening and 50,226 / 50,836 KiB after the receipt. Bolt reported 2,804 / 2,808 KiB peak sampled controller PSS in those tasks. These are per-process measurements at different instants.

To examine where time goes, the [direct transport series](transports.jsonl) performed the same two reads and supplied the same ten citations per fresh task without launching Codex. The same code, scope and bytes were used in both direct arms. Each arm ran 100 times in shuffled order. These trials took place separately from the client comparison. Differences between medians do not isolate an exact client cost.

| Direct Bolt transport | Nine files p50 / p95, ms | 128 KiB p50 / p95, ms | Full process p50 / p95, ms |
| --- | ---: | ---: | ---: |
| JSON Lines session | 2.914 / 6.417 | 3.083 / 6.530 | 27.696 / 42.803 |
| MCP over stdio | 4.939 / 9.517 | 5.626 / 10.331 | 35.272 / 56.142 |

The direct session has a larger selection in this experiment than in the first table. All 200 measured direct processes exited cleanly.

### Shutdown incidents

The [first client series](interrupted/attached-pairs.jsonl) stopped after 30 measured pairs and one warm-up. A child process exited abnormally and the original driver did not retain its identity. It has no final record and contributes no timing samples to the tables. The revised lab records the names and exit codes of adopted children, completes the measurement and returns a nonzero exit if an incident occurred.

- With [pipe close only](shutdown/attached-pairs.jsonl), the lab observed two adopted `bh` children terminated by SIGKILL, on trials 16 and 60. Median MCP and native times were 12.316 and 7.966 ms for nine files, then 11.570 and 4.530 ms for 128 KiB.
- With [acknowledged thread unsubscribe](attached-pairs.jsonl) before pipe close, trial 1 also had a `bh` SIGKILL. Acknowledgement took 1.250 ms at p50. The same-client table above includes all 100 measured pairs from this run.

In both complete series the main client returned zero and each durable receipt matched the answer. The lab saw these child statuses during cleanup. It cannot attribute the sender, establish whether the killed process was used for discovery or for the task, or observe the exit status of helpers already reaped by the client. Neither series passed the clean-shutdown check. An unsubscribe acknowledgement alone does not guarantee a clean process exit.

## Reproduction and scope

The [direct records](files.jsonl) and [same-client records](attached-pairs.jsonl) retain every warm-up, trial and environment boundary. The standalone [MCP exercise](attached.json) and [two-edit correction](codex.json) check actual client interoperability. Both use temporary profiles with no provider credentials. No `turn/start` request, billing comparison or subscription test was made.

- Linux x86-64 kernel 6.18.64, Intel Xeon Platinum 8573C, four CPU equivalents, cgroup memory limit 16 GiB, Python 3.12.14. A shared machine can vary between runs. System pressure files were unavailable. The input files were generated locally and OS caches were warm. No cold-cache or sustained pressure claim follows.
- Official Codex CLI 0.172.0-alpha.2 and ripgrep 15.2.0. Bolt 5.0.0-alpha.5 used the checkpoint release build from `6cba32bf83ee3559b74315ce4c5630b7b20229b6`. The file tests need no guest. [Build records](platforms/builds.jsonl) bind each binary to the [verified IR manifests](ir/).
- Nearest-rank percentiles, one warm-up per arm, seeded order within workloads. Controls run on the same generated bytes. This revision adds grouped reads, a literal finder, bounded output pipelining and source scan changes together. Individual contributions require separate ablations. The synthetic tasks do not establish an overall speedup over Codex on real repositories.
- Run `python3 scripts/check_alpha5.py` from the source tree for offline consistency checks. The [protocol and benchmark guide](../../docs/FILE_TOOLS.md) explains how to collect a fresh series.

## Repair checks

The [stale-link fixture](lanes/) includes six examples. Clearing every link and mutating the old snapshot each satisfied only two examples. The scripted correction and the independent external patch both passed all six on the same revision. The stale revision stopped before executing a guest. The first eligible correction arrived after 22.15 s with one deliberately wrong edit. The independent diff check took 16.42 s. These single observations ran during compilation and are functional checks only.

Both [default](test-default.txt) and [checkpoint](test-checkpoint.txt) test suites passed 83 tests. Each excludes the optional live guest fixture. A [separate attempt](guest-interrupted.txt) lost the guest creation acknowledgement as the filesystem filled. Two exact-name lookups found no resulting container. After reclaiming generated scratch space, a [fresh fixture](guest-imports.txt) passed both examples in each of Python, JavaScript and TypeScript. The first attempt supplied no behavioral evidence.

The [formal checks](formal.json) exercised six finite designs and twenty recorded replays with both tla-ts and TLC. The new model reached 118 states. It rejected all eight deliberate guard mutations. This checks the specification within its bounds. It does not prove the Rust implementation, operating system or external client correct.
