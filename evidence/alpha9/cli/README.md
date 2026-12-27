# Five coding CLIs on Linux · Bolt 5.0.0-alpha.9

**Five CLIs** ran startup and memory trials. **Four** also read and edited the same small files using scripted local providers. Antigravity had no matching tested offline provider for these tasks. The [MCP check](#mcp-compatibility) covers all five builds separately.

[Read](#read-the-same-2204-bytes) · [Edit](#change-one-occurrence-and-preserve-the-other) · [Matched rounds](#same-round-comparisons) · [First screen](#first-screen-from-a-fresh-profile) · [Memory](#memory-at-recognition) · [Startup](#launch-to-exit) · [Builds](#measured-builds)

Each pair of measurements gives **p50 / p95** by nearest rank. Each condition used 100 fresh launches per CLI after one excluded warm-up. A dash marks an unavailable measurement. The OS could reuse cached pages. These trials leave model quality, network latency, billing and human review unmeasured.

From the package root on Linux, replay these saved results with `./compare.sh --recorded`. Use `./compare.sh --recorded-alpha8` or `./compare.sh --recorded-alpha7` for earlier releases. [Replay notes](../../../docs/FILE_TOOLS.md#replay-the-packaged-five-cli-comparison) explain the scope.

## Read the same 2,204 bytes

Each CLI retrieved a new 65-line, 2,204-byte Python file. **Evidence** measures from launch until the local provider received the entire file in the second request. **Answer** ends when the reader saw the exact final line. **Exit** includes shutdown. The [read checks](../../../docs/BENCH_READ_TASK.md) require the expected bytes, correct label, clean exit and unchanged source. [Raw reads](read-task.jsonl)

| CLI | First request · ms | Evidence · ms | Answer · ms | Exit · ms | RSS · MiB |
| --- | --- | --- | --- | --- | --- |
| Bolt | 8.331 / 16.417 | 11.489 / 23.475 | 13.280 / 27.347 | 14.234 / 28.848 | 5.852 / 5.902 |
| Codex | 346.570 / 570.191 | 510.017 / 769.158 | 515.862 / 771.189 | 5,578.796 / 5,857.590 | 64.855 / 65.578 |
| Claude Code | 250.147 / 432.067 | 299.437 / 525.722 | 308.104 / 538.520 | 316.060 / 548.387 | 132.297 / 132.887 |
| Pi | 1,209.164 / 1,839.435 | 1,287.632 / 1,907.285 | 1,294.260 / 1,915.508 | 1,340.667 / 1,970.792 | 104.750 / 106.812 |

## Change one occurrence and preserve the other

Change `LABEL` from `Grey` to `Gray`. Keep `FALLBACK` as `Grey`. The [edit checks](../../../docs/BENCH_EDIT_TASK.md) compare every output byte without running the file. **Result** ends at the final message. **Artifact** includes shutdown and collection of the delivered bytes. It excludes the final independent audit. [Raw edits](edit-task.jsonl)

| CLI | Evidence · ms | Result · ms | Exit · ms | Artifact · ms | RSS · MiB |
| --- | --- | --- | --- | --- | --- |
| Bolt | 15.142 / 26.691 | 19.929 / 34.566 | 21.599 / 36.464 | 33.273 / 56.183 | 5.973 / 5.977 |
| Codex | 544.388 / 942.117 | 652.591 / 1,069.127 | 5,710.337 / 6,116.807 | 5,713.847 / 6,117.873 | 65.695 / 66.379 |
| Claude Code | 318.289 / 591.868 | 367.060 / 643.311 | 375.621 / 659.197 | 376.573 / 660.706 | 134.215 / 134.969 |
| Pi | 1,289.226 / 1,759.514 | 1,320.490 / 1,808.294 | 1,520.922 / 2,058.683 | 1,522.616 / 2,059.431 | 110.141 / 119.895 |

Bolt used two scripted decisions, checked three assertions on the original and candidate, and kept the original file intact. Its artifact time includes a separate export of the patch and a guarded inverse. The other CLIs used three decisions and edited disposable files directly.

| CLI | Read tool | Edit sequence |
| --- | --- | --- |
| Bolt | inspect | inspect → change |
| Codex | exec_command | exec_command → apply_patch via exec_command |
| Claude Code | Read | Read → Edit |
| Pi | read | read → edit |

The CLIs differ in available tools, prompts, session persistence and transport. Bolt used a local Unix socket. The peers used local HTTP. Codex reported fallback model metadata on 100/100 reads and 100/100 edits. Claude Code can also warn about the synthetic model name. Both behaviors may affect timings.

## Same-round comparisons

Each cell counts the rounds in which **Bolt reached the named endpoint earlier** than the other CLI. Ties do not count as earlier. Each task uses one fixture with a different label or marker per round.

| Compared with | Read evidence | Read answer | Edit result | Edit artifact |
| --- | --- | --- | --- | --- |
| Codex | 100/100 | 100/100 | 100/100 | 100/100 |
| Claude Code | 100/100 | 100/100 | 100/100 | 100/100 |
| Pi | 100/100 | 100/100 | 100/100 | 100/100 |

## How long after the answer did the CLI exit?

Subtract the observed final line time from the exit time **inside each round**. A positive gap means the reader received the result before exit. A negative gap is possible because the launcher can observe exit before the reader wakes. All observations count.

| CLI | Exit minus read answer · ms | Exit minus edit result · ms | Negative gaps · read / edit counts |
| --- | --- | --- | --- |
| Bolt | 0.760 / 3.173 | 1.113 / 4.680 | 4 / 2 |
| Codex | 5,051.335 / 5,106.607 | 5,054.069 / 5,093.951 | 0 / 0 |
| Claude Code | 11.691 / 27.121 | 12.475 / 20.802 | 0 / 0 |
| Pi | 46.100 / 93.102 | 201.517 / 370.047 | 0 / 0 |

Bolt’s first decoded request accounted for a median 62.88% of time to the read answer and 55.30% of time to the edit result. Each percentage uses one round before taking the median. Process launch, task setup and transport all contribute. Replay the [phase breakdown](../../../scripts/compare_phases.py) with `python3 -EsB scripts/compare_phases.py`. Add `--alpha8` or `--alpha7` for earlier releases.

## First screen from a fresh profile

The [terminal trials](terminal.jsonl) stop the screen clock at matching bytes in a 120 × 40 pseudo-terminal. The first byte can be a control sequence. Only editor rows reached a coding prompt. The warning has its own column. Screen painting was outside the measurement. No prompt was submitted.

| CLI | Observed | First byte · ms | Screen · ms | Warning · ms | RSS · MiB |
| --- | --- | --- | --- | --- | --- |
| Bolt | Editor | 1.512 / 4.181 | 1.563 / 5.091 | — | 1.496 / 1.496 |
| Codex | Sign-in | 41.183 / 81.660 | 4,838.951 / 7,811.567 | — | 328.141 / 328.320 |
| Antigravity | Sign-in | 779.226 / 1,372.107 | 833.978 / 1,383.623 | — | 266.527 / 270.277 |
| Claude Code | Offline warning | 251.191 / 569.146 | — | 272.040 / 647.857 | 112.828 / 113.828 |
| Pi | Editor | 1,344.709 / 1,975.416 | 1,428.198 / 2,377.002 | — | 105.582 / 108.141 |

### Memory at recognition

[Separate memory runs](pss.jsonl) sampled proportional set size (PSS) for the CLI and visible helpers just after recognition. PSS apportions shared resident pages across processes. The table withholds percentiles for a CLI if even one snapshot is missing. Snapshots can miss short-lived processes and peaks.

| CLI | Observed | Samples | Processes | PSS · MiB |
| --- | --- | --- | --- | --- |
| Bolt | Editor | 100/100 | 1 / 1 | 1.047 / 1.051 |
| Codex | Sign-in | 100/100 | 2 / 2 | 122.406 / 123.891 |
| Antigravity | Sign-in | 100/100 | 2 / 2 | 297.533 / 306.602 |
| Claude Code | Offline warning | 100/100 | 1 / 1 | 112.322 / 112.940 |
| Pi | Editor | 100/100 | 1 / 1 | 104.019 / 106.722 |

For this memory series the launcher used a separate Bolt executable with the same SHA-256, so the ten concurrent retention terminals used a different copy. Recording identical bytes alone cannot establish which pages were shared. The [earlier sharing experiment](../../alpha8/cli/README.md#how-page-sharing-affects-the-memory-number) shows why the distinction matters.

## Launch to exit

[Command trials](commands.jsonl) validate each CLI’s own version and help text. RSS in the timing tables is the individual Linux `wait4` high-water mark. It may reflect the largest reaped child. It excludes the separate Bolt export and cannot establish simultaneous tree usage.

| CLI | `--version` · ms | `--help` · ms | Version RSS · MiB | Help RSS · MiB |
| --- | --- | --- | --- | --- |
| Bolt | 2.678 / 6.381 | 3.021 / 6.411 | 3.250 / 3.250 | 3.250 / 3.250 |
| Codex | 17.098 / 45.089 | 17.682 / 34.090 | 7.875 / 7.875 | 8.125 / 8.125 |
| Antigravity | 386.586 / 678.116 | 382.419 / 662.099 | 198.113 / 200.113 | 198.320 / 200.320 |
| Claude Code | 22.298 / 49.099 | 84.505 / 154.301 | 35.328 / 35.469 | 76.184 / 76.371 |
| Pi | 766.448 / 1,076.556 | 871.494 / 1,319.126 | 94.148 / 95.844 | 101.609 / 103.535 |

## MCP compatibility

The [untimed MCP exercise](mcp.jsonl) checked the same five builds. Bolt’s stdio fixture, Codex’s app server and the scripted Claude Code and Pi clients all cited `shop/pricing.py:7` and matched the stored receipt. Antigravity registered, listed and removed the service. Its tool calls remain untested. [Client setup and checks](../../../docs/MCP_QUICKSTART.md#what-we-checked)

## Measured builds

Trial starts on 2026-12-26 UTC · Linux 6.18.64 x86_64 · INTEL(R) XEON(R) PLATINUM 8573C · CPUs 0, 1, 2, 3 · quota 4 CPUs · memory limit 16 GiB · Python 3.12.14

Fresh profiles and temporary projects ran with external networking disabled. Sandbox setup, fixture creation and provider startup preceded timing. Each raw timing file records the host, tool versions, collector identities and ambient counters. A checksum detects changes but cannot prove authorship.

Bolt revision `f0a380a82617eeab424891ad8f1c5b3bd48b0e97` · checker `07656482818242bd006ab1c93bd34329b90e5e791b634c5cb93cb4897bedd815`. Pi’s first digest covers its launcher. Its runtime and installed modules have separate identities.

| Component | Version or scope | SHA-256 |
| --- | --- | --- |
| Bolt | bh 5.0.0-alpha.9 | `32743f7a5543e86037a1ee50c8d85c852771524986ae86a5d9d402ec4fc8451c` |
| Codex | codex-cli 0.172.0-alpha.2 | `b8c20a7af7f4608bd02dea61981fa42de10e49101ae19bfa9bff1ed6bc400ec0` |
| Antigravity | 1.6.4 | `043f28fec0cb2dcf11e48e3789bef1c3588ed820a852bb0f02ddcd666132c9b9` |
| Claude Code | 2.1.358 (Claude Code) | `b4867406bbf4053e627d466a46dde08b509962e4f0cd240deefc08ed440617d5` |
| Pi | 1.12.0 | `e79626f2dd6f94aa45d30f3fa63cd84319a6eefcd150b353cfaf274366926774` |
| Pi runtime | v24.22.3 | `acbe4b8d9153b841ed0697cbfc4f93e767386620edb745ab9358306c0a6f31aa` |
| Pi modules | 17,784 entries | `9558eccd76b8e0c3350106fe133a0b0e73afb88aefa8201490165d25ec90a9db` |
