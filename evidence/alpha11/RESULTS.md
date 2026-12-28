# Bolt 5.0.0-alpha.11 measurements

28 December 2026 · [Controller](platforms/README.md) `364f5ec` · [Study plan](STUDY.md) · [Replay](../../docs/RELEASE11_CHECKS.md)

**How long does a developer wait for Bolt?** On one Linux x86-64 host, the first editable prompt took 0.73 ms at the median. The default search across 8,192 files still took longer than Codex. A separate trial with a small CPU model shows why startup time alone says little about how quickly someone gets a correct answer.

## From launch to a result

[Raw series](cli/) · [Registration](cli/plan.json) · [Receipt](cli/receipt.json) · [Protocol](../../docs/CLI_LAB11.md)

These figures measure client work around **scripted decisions**, including startup. All four participating clients completed 100 exact reads and 100 independently checked edits. Each cell gives p50 / p95 milliseconds. The provider waited for the actual file contents before issuing its response.

| Endpoint | Bolt | Codex | Claude Code | Pi |
| --- | ---: | ---: | ---: | ---: |
| Read evidence | 8.47 / 18.69 | 318.96 / 546.50 | 229.68 / 491.25 | 986.24 / 1,731.49 |
| Read answer | 10.15 / 23.07 | 322.70 / 553.29 | 235.79 / 505.63 | 990.98 / 1,737.16 |
| Edit evidence | 8.57 / 18.11 | 292.14 / 438.10 | 201.25 / 307.83 | 904.37 / 1,189.26 |
| Edit response | 11.37 / 24.86 | 369.20 / 540.93 | 227.85 / 337.71 | 932.74 / 1,216.56 |
| Collected artifact, including exit | 20.61 / 39.17 | 5,447.79 / 5,614.78 | 239.44 / 365.03 | 1,077.11 / 1,348.85 |

Bolt used two decisions, checked a private patch and exported it. Peers used three decisions and saved a disposable file. Collection includes shutdown and a different delivery mechanism in each client. Compare the evidence and response rows as well as the time to collect the artifact. No live model, usage bill or human review was measured.

## Signed-out startup and memory

All five clients completed 100 help commands and 100 version commands. These terminal launches used no account. Only Bolt and Pi reached an editor. Memory is proportional set size (PSS) sampled on separate launches at the observed screen, including visible helpers. A dash means that no editor timing was available.

| Client | Observed screen | Editor, p50 / p95 ms | PSS at screen, p50 / p95 MiB |
| --- | --- | ---: | ---: |
| Bolt 5.0.0-alpha.11 | Editor | 1.00 / 1.71 | 1.79 / 1.80 |
| Pi 1.12.0 | Editor | 743.96 / 1,053.08 | 104.99 / 107.14 |
| Codex 0.172.0-alpha.2 | Sign-in | — | 122.71 / 124.13 |
| Claude Code 2.1.358 | Offline warning | — | 120.52 / 121.43 |
| Antigravity 1.6.4 | Sign-in | — | 346.26 / 358.70 |

Antigravity had no comparable offline task route. The study could not identify a single registered FX executable. Missing comparisons say nothing about the performance of those products. The Pi install was restaged and differs from the alpha.9 archive.

## Test conditions

Linux 6.18.64 on INTEL(R) XEON(R) PLATINUM 8573C, logical CPU set `[0, 1, 2, 3]` with a four-CPU quota. Each CLI condition had one warm-up and 100 measured launches. The machine was shared, caches were warm and the terminal was observed through a pseudo-terminal. The results exclude display paint and network service. Timings do not establish leadership on real projects or other hosts.

## Working in the terminal

The [separate launch and recovery study](interactive/README.md) measured the default composer at **0.728 / 2.614 ms** and 1,836 KiB PSS at the median. It uses a different prompt boundary from the CLI comparison. The increase over the preceding controller was 56 KiB, all in file-backed pages. Median anonymous PSS stayed at 68 KiB. A new process reached its first checked file excerpt in **1.635 / 2.404 ms**.

During 100 competing 500 MiB terminal floods, key-to-echo took **0.263 / 0.959 ms**. With output paused, `/stop` disconnected a scripted peer in **13.841 / 16.884 ms**. Restoring the editor with a 5,000-turn checkpoint took **3.160 / 4.730 ms**. Showing the first ten of 10,000 sessions took **31.322 / 44.746 ms**.

## Search and reading

Across [six warm file workloads](files/README.md), the default grouped search had a lower median than Codex with four ripgrep workers in five. The exception was **8,192 files**. Bolt took 124.85 ms, Codex 83.59 ms and direct four-worker ripgrep 35.72 ms at p50. The optional three concurrent readers took 80.29 ms with a median paired ratio of 0.963 to Codex. The result is close. A [separate trial of a second search](../../experiments/search/folder/README.md#follow-up-with-activity-checks) reduced the median from 129.60 to 76.68 ms with a live activity check and previous complete identity.

Eight excerpts from one 32 MiB file took 44.65 ms with Bolt, 81.73 ms through Codex and 39.06 ms with direct `sed`. Bolt also checks source identity and re-reads the file. Median child peak RSS for that command was 3,576 KiB.

## Local model startup

Opening a [saved model profile](local/README.md) took **3.62 / 6.09 ms** to reach the prompt. Median combined PSS was 1,299 KiB across the terminal and its waiting helper. Opening the Python bridge directly took 1,416.29 / 1,709.73 ms and 12,792 KiB. All 100 pairs reached the same screen with weights unloaded. The saved route moves model verification to the first question. Profile creation took 1.776 seconds once.

## Reuse across permissions

A [CPU replay](prefix/README.md) reused tokens on 34 of 34 eligible calls, including every one of 12 permission changes. It reused all 9,355 eligible matching tokens. Those tokens represent **71.57% of all 13,072 input tokens**. The first question and first request after `/forget` started cold. A scripted peer chose each action. The local model evaluated the prompts and its one-token outputs were discarded. Hosted cache performance remains unknown.

## What these checks establish

- [Sandboxed access](runtime/README.md) lets a developer inspect code across folders, draft changes privately, run supported scripts on copied inputs and export a reviewed diff. [Upgrade and rollback](upgrade/README.md) exercise saved history and stale drafts on disposable copies.
- The [stale-link fixture](lanes/README.md) rejected two plausible wrong patches and a stale review. The same checker passed all six cases on a scripted repair and an external diff. Starting guests, running the programs and receiving their output together occupied 22.46 of 30.88 seconds in the scripted run, including its failed attempt.
- The [voucher exercise](pricing/README.md) distinguished two patches that both passed the four original checks. They scored 18/18 and 16/18 on additional billing cases. All examples were visible.
- In a [separate CPU model experiment](../../experiments/local/direct-reading/README.md#what-happened-on-the-18-untouched-pairs), a shortcut returned 7 correct cited answers on 14 answerable questions, with 7 incorrect or unsupported answers. The standard route returned 3 correct, 2 incorrect and 9 incomplete. The shortcut stays experimental.

## Reproduce the summary

From the Linux source folder with Python 3.11 or later, run `./compare.sh --recorded` for the CLI results and `python3 -EsB scripts/report_files10.py --alpha11` for file operations. The [full review](../../docs/RELEASE11_CHECKS.md) covers controller identity, paired IR, observations and download checks. See [what remains open](../../docs/STATUS.md) before adopting the preview.
