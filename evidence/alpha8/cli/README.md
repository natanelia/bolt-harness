# Five coding CLIs on Linux · Bolt 5.0.0-alpha.8

2026-12-26 UTC · Linux 6.18.64 x86_64 · INTEL(R) XEON(R) PLATINUM 8573C · CPUs 0, 1, 2, 3 · quota 4 CPUs · memory limit 16 GiB

**p50 / p95** by nearest rank over 100 fresh launches after one excluded warm-up per condition. OS caches may be warm. Each run has a temporary home and project with external networking disabled. Fixture creation and sandbox setup precede timing. A dash means unavailable.

## Launch to exit

| CLI | Version · ms | Help · ms | Version RSS · MiB | Help RSS · MiB |
| --- | --- | --- | --- | --- |
| Bolt | 2.045 / 5.745 | 2.720 / 5.836 | 3.789 / 3.789 | 4.039 / 4.039 |
| Codex | 14.125 / 33.764 | 14.890 / 25.682 | 7.875 / 7.875 | 8.125 / 8.125 |
| Antigravity | 319.368 / 517.383 | 313.997 / 488.942 | 198.195 / 199.863 | 198.258 / 199.801 |
| Claude Code | 18.739 / 33.758 | 77.581 / 154.890 | 35.328 / 35.469 | 76.059 / 76.371 |
| Pi | 681.072 / 825.753 | 811.725 / 1,030.886 | 94.246 / 95.828 | 101.398 / 103.238 |

[Command trials](commands.jsonl) validate each CLI’s own output. RSS in the timing tables is the Linux `wait4` individual high-water mark. It may include the largest child and cannot measure simultaneous tree memory.

## First screen from a fresh profile

| CLI | Observed | First byte · ms | Screen · ms | Warning · ms | RSS · MiB |
| --- | --- | --- | --- | --- | --- |
| Bolt | Editor | 0.976 / 4.615 | 1.017 / 4.615 | — | 1.664 / 1.664 |
| Codex | Sign-in | 32.539 / 68.826 | 3,971.318 / 5,289.490 | — | 328.145 / 328.305 |
| Antigravity | Sign-in | 556.692 / 960.581 | 577.754 / 960.581 | — | 266.465 / 270.215 |
| Claude Code | Offline warning | 174.301 / 468.795 | — | 194.536 / 489.115 | 112.891 / 113.578 |
| Pi | Editor | 938.102 / 1,455.322 | 1,020.037 / 1,550.576 | — | 105.898 / 107.883 |

[Screen timing](terminal.jsonl) ends on matching bytes in a 120 × 40 pseudo-terminal before painting. The first byte may be a control sequence. Only editor rows reach an input prompt for coding. No prompt was submitted.

| CLI | Observed | Samples | Processes | PSS · MiB |
| --- | --- | --- | --- | --- |
| Bolt | Editor | 100/100 | 1 / 1 | 0.977 / 0.980 |
| Codex | Sign-in | 100/100 | 2 / 2 | 122.688 / 124.113 |
| Antigravity | Sign-in | 100/100 | 2 / 2 | 298.510 / 305.000 |
| Claude Code | Offline warning | 100/100 | 1 / 1 | 112.221 / 113.088 |
| Pi | Editor | 100/100 | 1 / 1 | 104.952 / 107.382 |

[Separate memory trials](pss.jsonl) sample proportional set size for the CLI and visible helpers after recognition. These snapshots can miss short-lived processes and do not measure peak usage. We report percentiles only with all 100 samples.

### How page sharing affects the memory number

Each sweep used 100 fresh launches per CLI. During the [first sweep](pss-shared.jsonl), ten other Bolt terminals running the retention exercise used the same executable file. The [second sweep](pss.jsonl) used a separate file with the same SHA-256. We used the second sweep in the main comparison. A [file identity check](pss-files.json) during that sweep confirmed that the two launch paths pointed to distinct files with identical bytes. Neither the hash nor the file identity can establish how many pages were shared.

| Bolt file at the editor | Valid snapshots | PSS, KiB · p50 / p95 | Snapshot RSS, KiB · p50 / p95 |
| --- | ---: | ---: | ---: |
| Shared with retention terminals | 100/100 | 214 / 218 | 1,764 / 1,768 |
| Separate executable copy | 100/100 | 1,000 / 1,004 | 1,004 / 1,008 |

Between sweeps, median PSS rose by 786 KiB and median RSS fell by 760 KiB. These sweeps ran at different times. The differences cannot isolate one cause or quantify a change in heap allocation.

Linux apportions shared resident pages among the processes mapping them, even across PID namespaces. RSS counts resident pages in full for each process. These snapshots include visible helpers after screen recognition. Screen timing and the individual wait4 high-water mark come from the [separate timing sweep](terminal.jsonl).

The [independent prompt study](../terminal/README.md) recorded 1,000 / 1,004 KiB PSS and 1,004 / 1,008 KiB RSS at p50 / p95. It rotated eight copies, used a 90 × 24 terminal and checked the final cursor move. The five-CLI study used a 120 × 40 terminal, a separate sandbox and visible screen markers. Each result applies to its own launch setup.

## Read the same 2,204 bytes

| CLI | First request · ms | Evidence · ms | Answer · ms | Exit · ms | RSS · MiB |
| --- | --- | --- | --- | --- | --- |
| Bolt | 6.426 / 11.677 | 9.324 / 15.239 | 10.830 / 17.950 | 11.804 / 19.665 | 6.086 / 6.133 |
| Codex | 276.606 / 503.393 | 396.217 / 653.959 | 399.528 / 656.817 | 5,456.593 / 5,702.949 | 64.883 / 65.488 |
| Antigravity | — | — | — | — | — |
| Claude Code | 203.537 / 398.198 | 242.032 / 480.825 | 249.359 / 490.851 | 259.367 / 510.279 | 132.426 / 133.230 |
| Pi | 990.183 / 1,213.937 | 1,042.294 / 1,302.569 | 1,048.053 / 1,313.353 | 1,087.130 / 1,346.924 | 105.090 / 108.781 |

[Read trials](read-task.jsonl) start at launch. Evidence ends when the second scripted provider request contains the complete 65-line Python file. Answer ends at the final output line. Exit includes shutdown. The [driver](../../../docs/BENCH_READ_TASK.md) checks the bytes, answer, exit and unchanged original.

## Change one occurrence and preserve the other

| CLI | Read evidence · ms | Result · ms | Artifact · ms | Exit · ms | RSS · MiB |
| --- | --- | --- | --- | --- | --- |
| Bolt | 11.014 / 22.212 | 14.579 / 29.404 | 25.884 / 54.814 | 15.565 / 29.808 | 6.141 / 6.145 |
| Codex | 429.928 / 655.782 | 519.693 / 758.071 | 5,574.438 / 5,833.760 | 5,570.163 / 5,832.105 | 65.777 / 66.398 |
| Antigravity | — | — | — | — | — |
| Claude Code | 244.230 / 418.450 | 281.444 / 465.623 | 293.161 / 484.414 | 291.922 / 480.700 | 134.375 / 134.941 |
| Pi | 1,055.376 / 1,381.672 | 1,084.945 / 1,418.199 | 1,243.203 / 1,570.230 | 1,242.514 / 1,569.564 | 110.801 / 123.441 |

[Edit trials](edit-task.jsonl) change `LABEL` from `Grey` to `Gray` while preserving `FALLBACK` and every other byte. Result ends at the final message. Artifact includes shutdown and collecting the delivered bytes. The [driver](../../../docs/BENCH_EDIT_TASK.md) checks the complete result without running the file.

Bolt takes two scripted decisions, checks three text assertions and exports a private patch with a guarded inverse. Its original file stays unchanged. Peers take three decisions and change a disposable file. Codex used fallback model metadata on 100/100 reads and 100/100 edits.

| CLI | Read tool | Edit sequence |
| --- | --- | --- |
| Bolt | inspect | inspect → change |
| Codex | exec_command | exec_command → apply_patch via exec_command |
| Antigravity | — | — |
| Claude Code | Read | Read → Edit |
| Pi | read | read → edit |

Antigravity lacked a matched offline provider for these file tasks. The results measure whole CLI paths with scripted decisions. They do not compare live model quality, billing or acceptance in real repositories.

## When did the answer arrive?

On both scripted tasks, Bolt delivered the intended output line ahead of each measured peer in all 100 matched rounds. On edits it also delivered the expected file contents earlier in all 100 comparisons with each peer. Its artifact included a separate export and an inverse patch. The alternative clients changed disposable files directly. This is one fixture per task with the same limited set of input changes.

Compute the difference between process exit and observed output within each round. For example, in the Codex read task, the answer was already available a median of 5.05 seconds before exit. Counting that time as a wait for the answer would overstate the difference. We did not establish why shutdown took that long.

| CLI | Exit minus answer for reads · ms | Exit minus result for edits · ms |
| --- | ---: | ---: |
| Bolt | 0.58 / 3.22 | 0.86 / 2.95 |
| Codex | 5,045.54 / 5,072.57 | 5,045.42 / 5,074.03 |
| Claude Code | 9.72 / 15.72 | 9.90 / 16.86 |
| Pi | 39.00 / 57.06 | 163.87 / 239.04 |

Exit is the launcher's `wait4` observation. The output reader and launcher can wake in either order. In two reads and two edits Bolt's line reached the reader after the exit observation. The signed gaps above include these events.

The first decoded request took a median of 61.35% of Bolt's time to answer the read and 53.82% of its time to report the edit. Each percentage is computed on the same trial before taking the median. Launch, initial task setup and transport all fall in that interval. Bolt used a local Unix connection. The other three CLIs used local HTTP. These runs cannot isolate individual functions or predict performance with a live model.

Run `python3 -EsB scripts/compare_phases.py` from the package root to [replay each comparison](../../../scripts/compare_phases.py) using the audited cycles. The output includes signed gaps, counts and paired differences in nanoseconds. Append `--alpha7` to select the earlier study.

See the [separate MCP trial](../../../docs/MCP_QUICKSTART.md#what-we-checked) for the same five builds. Antigravity could register Bolt's service in its local configuration. We tested tool calls through the other clients.

## Measured builds

Bolt build revision `0fe0e4bb0a255ea404045e65f1c5cfbbcdad477c` · checker `c4c8101f5ebcf447e1e9b69cf3e5161a5d20c1bd5d29902d360e9b0755074add`. Pi’s main digest identifies the launcher. Runtime and modules are listed separately.

| Component | Version or scope | SHA-256 |
| --- | --- | --- |
| Bolt | bh 5.0.0-alpha.8 | `ebd4969983dbe97f950e5fa88b96e35671a4c417b6f7290eb1f7d41b236260f8` |
| Codex | codex-cli 0.172.0-alpha.2 | `b8c20a7af7f4608bd02dea61981fa42de10e49101ae19bfa9bff1ed6bc400ec0` |
| Antigravity | 1.6.4 | `043f28fec0cb2dcf11e48e3789bef1c3588ed820a852bb0f02ddcd666132c9b9` |
| Claude Code | 2.1.358 (Claude Code) | `b4867406bbf4053e627d466a46dde08b509962e4f0cd240deefc08ed440617d5` |
| Pi | 1.12.0 | `e79626f2dd6f94aa45d30f3fa63cd84319a6eefcd150b353cfaf274366926774` |
| Pi runtime | v24.22.3 | `acbe4b8d9153b841ed0697cbfc4f93e767386620edb745ab9358306c0a6f31aa` |
| Pi modules | 17,784 entries | `9558eccd76b8e0c3350106fe133a0b0e73afb88aefa8201490165d25ec90a9db` |

Replay the saved trials from the repository root with `./compare.sh --recorded`.
