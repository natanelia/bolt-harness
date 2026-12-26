# Five coding CLIs on Linux

26 December 2026 · Linux 6.18.64 x86_64 · Intel Xeon Platinum 8573C · CPUs 0–3 · four-CPU quota · 16 GiB cgroup limit

In the [file read](#read-the-same-2204-bytes), the median time to the same source bytes was **10.25 ms for Bolt**, 446.23 ms for Codex, 272.57 ms for Claude Code and 1124.19 ms for Pi. Antigravity took part in the command and screen tests. We had no matched offline provider for its file tasks.

Every reported pair is **p50 / p95** over 100 launches after an excluded warm-up. Percentiles use nearest ranks. Each process starts inside a fresh Linux sandbox with a temporary home, synthetic project and no external network. The OS page cache can be warm. Test setup, profile creation and sandbox initiation precede the measured intervals. Tools run in balanced or randomized order. Retention tests in separate terminals and ordinary host activity can contribute noise. The raw records include identities, order and environment snapshots.

| CLI | Version | Operation to read | Operation to edit |
| --- | ---: | ---: | ---: |
| Bolt | bh 5.0.0-alpha.7 | inspect | inspect → change |
| Codex | codex-cli 0.172.0-alpha.2 | exec_command | exec_command → apply_patch via exec_command |
| Antigravity | 1.6.4 | — | — |
| Claude Code | 2.1.358 (Claude Code) | Read | Read → Edit |
| Pi | 1.12.0 · Node v24.22.3 | read | read → edit |

## Read the same 2,204 bytes

| CLI | First request · ms | Evidence · ms | Answer · ms | Exit · ms | RSS · MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Bolt | 7.074 / 18.620 | 10.245 / 21.946 | 11.569 / 24.041 | 12.523 / 24.862 | 6.035 / 6.035 |
| Codex | 327.350 / 499.956 | 446.231 / 657.315 | 449.931 / 662.614 | 5,502.074 / 5,735.253 | 64.883 / 65.496 |
| Antigravity | — | — | — | — | — |
| Claude Code | 238.851 / 457.769 | 272.574 / 517.624 | 279.341 / 526.347 | 293.019 / 538.900 | 132.418 / 133.047 |
| Pi | 1,070.818 / 1,610.043 | 1,124.186 / 1,680.394 | 1,129.228 / 1,686.552 | 1,169.195 / 1,735.164 | 105.172 / 107.016 |

A local test provider requests one complete 65-line Python file. **Evidence** ends when the second request carries the whole verified file. Answer ends at the final output line. Exit includes shutdown. All start at process launch. The driver checks the changing label, the linked tool result, every byte, final answer, successful exit and unchanged file. Bolt also has to cite the correct span. Each CLI made two scripted requests per round.

[Method and replay](../../../docs/BENCH_READ_TASK.md) · [Raw trials](read-task.jsonl)

## Change one occurrence and preserve the other

| CLI | Read evidence · ms | Result · ms | Artifact · ms | Exit · ms | RSS · MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Bolt | 13.157 / 20.248 | 16.345 / 28.053 | 27.718 / 41.436 | 18.214 / 30.454 | 6.031 / 6.102 |
| Codex | 473.181 / 676.322 | 579.172 / 775.729 | 5,636.754 / 5,854.703 | 5,634.902 / 5,851.287 | 65.727 / 66.289 |
| Antigravity | — | — | — | — | — |
| Claude Code | 260.013 / 487.981 | 296.034 / 545.410 | 308.293 / 580.139 | 307.578 / 579.289 | 134.199 / 135.121 |
| Pi | 1,089.408 / 1,574.660 | 1,126.676 / 1,623.694 | 1,298.889 / 1,734.648 | 1,298.093 / 1,733.936 | 111.148 / 123.027 |

The goal is to change `LABEL` from `Grey` to `Gray` and leave `FALLBACK` and every other byte intact. The driver compares the complete delivered file against an independent expected result. The file is never executed. **Result** ends at the first complete final message. **Artifact** includes shutdown and collection of the resulting bytes. An output line can reach the reader after the process exits. Each column is measured directly.

- Bolt uses two scripted decisions. It checks the base and private candidate against three text assertions. The evidence includes the unchanged source, a separately exported patch and its guarded inverse. The artifact interval includes that export.
- Codex, Claude Code and Pi use three scripted decisions and change a disposable file. The driver reads the file after exit. The timing of their tool acknowledgement differs from Bolt's change event. We keep both in the raw records.
- Codex used fallback metadata for the synthetic model in 100 of 100 reads and 100 of 100 edits. Claude Code can also emit an unknown-model notice. Provider protocols, tools, storage and output handling differ. These whole-process results cannot isolate the cost of a single feature.

[Method and replay](../../../docs/BENCH_EDIT_TASK.md) · [Raw trials](edit-task.jsonl)

## First screen from a fresh profile

| CLI | Observed | First byte · ms | Screen · ms | Warning · ms | RSS · MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Bolt | Editor | 0.943 / 2.388 | 0.959 / 2.477 | — | 1.629 / 1.629 |
| Codex | Sign-in | 30.691 / 54.829 | 3,768.965 / 4,711.109 | — | 328.148 / 328.285 |
| Antigravity | Sign-in | 493.652 / 903.500 | 506.970 / 908.566 | — | 266.152 / 269.652 |
| Claude Code | Offline warning | 166.772 / 445.884 | — | 188.655 / 471.188 | 112.891 / 113.793 |
| Pi | Editor | 860.214 / 1,319.158 | 928.812 / 1,396.773 | — | 105.875 / 108.211 |

The screen clock ends at a recognized editor or sign-in prompt on a pseudo-terminal. Claude Code displayed an offline warning, so we give the time to that diagnostic separately. Sign-in and an editor let the user do different things. The first byte may be a terminal control sequence. The 120 × 40 terminal responds to a fixed set of startup queries. It leaves palette queries unanswered, so each program’s fallback wait counts. The clock stops on receipt of the matching bytes, before display painting. No prompt was submitted.

| CLI | Observed | Samples | Processes in sample | PSS · MiB |
| --- | ---: | ---: | ---: | ---: |
| Bolt | Editor | 100/100 | 1 | 1.684 / 1.688 |
| Codex | Sign-in | 100/100 | 2 | 123.800 / 125.063 |
| Antigravity | Sign-in | 100/100 | 2 | 296.616 / 310.878 |
| Claude Code | Offline warning | 100/100 | 1 | 112.280 / 113.140 |
| Pi | Editor | 100/100 | 1 | 104.834 / 106.623 |

A **separate 100-launch series** samples proportional set size (PSS) after recognizing the screen or diagnostic. It includes the CLI and visible helpers in its private process namespace, sharing the cost of shared pages across processes. A missing or unstable process inventory withholds the corresponding arm’s percentiles. Short-lived helpers may escape sampling. A snapshot does not establish the peak or memory during coding. An [empty prompt in a different fixture](../terminal/README.md) has a different set of shared pages and startup options.

[Timing trials](terminal.jsonl) · [Memory samples](pss.jsonl) · [Driver](../../../scripts/bench_first_screen.py)

## Commands without a task

| CLI | Version · ms | Help · ms | Version · MiB | Help · MiB |
| --- | ---: | ---: | ---: | ---: |
| Bolt | 2.511 / 7.111 | 3.145 / 11.616 | 3.691 / 3.691 | 3.941 / 3.941 |
| Codex | 14.871 / 36.389 | 17.190 / 32.321 | 7.875 / 7.875 | 8.125 / 8.125 |
| Antigravity | 339.788 / 585.832 | 339.115 / 674.493 | 197.883 / 200.133 | 198.133 / 199.883 |
| Claude Code | 19.482 / 42.319 | 80.777 / 153.350 | 35.344 / 35.469 | 76.156 / 76.371 |
| Pi | 682.385 / 1,117.011 | 795.985 / 1,230.057 | 94.047 / 95.980 | 101.527 / 104.320 |

The version and help measurements cover launch through exit. Each command must produce its own expected bytes on the expected stream. Help text, output volume and startup work differ. In all tables **RSS** is the Linux `wait4` high-water mark in MiB for an individual process, which can include the largest reported child. It excludes sandbox setup and the scripted provider. It cannot measure simultaneous tree memory.

[Command trials](commands.jsonl) · [Driver](../../../scripts/bench_cli.py) · [MCP compatibility](../offline/README.md) · [Search and excerpts](../files/README.md)

## Replay

Run `./compare.sh --recorded` in an extracted Linux package or source tree with Python 3.11+. It checks each saved observation before printing the summary and never launches another CLI. To audit the separate PSS experiment, run `python3 -EsB scripts/bench_first_screen.py --pss --audit evidence/alpha7/cli/pss.jsonl`. Coverage below 100% returns status 5.

These runs measure local harness overhead on small controlled tasks. They establish no ranking of live models, human review effort, subscription access, billing or accepted fixes in real repositories.
