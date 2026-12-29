# Bolt 5.0.0-alpha.12 on Linux x86-64

Unsigned preview · 29 December 2026 · controller `b0ab6b8` · [Reproduce the checks](../../docs/RELEASE12_CHECKS.md)

## What you can do in chat

[Find a file across folders](access/README.md), ask about it and review a private change without saving either checkout. In `/permissions` choose **s · Sandboxed** after connecting a model. The second Tab fills in the filename. Enter sends the message. Permitted source may go to your provider. Private edits carry forward while you stay in Sandboxed. Changing permissions in this chat preserves its context. [Reopening a chat](upgrade/README.md) starts with fresh permissions and model context.

The [execution checks](runtime/README.md) include cross-folder imports on a configured Linux guest, denied requests, edited files, changed permissions and lost output. Two repeats hit guest limits under contention. Both returned the expected reports after load fell. The [voucher example](pricing/README.md) needed extra cases to distinguish two plausible fixes. The [lane example](lanes/README.md) rejects a change that destroys a valid link even when all stale links disappear.

## What the terminal costs

Warm Linux x86-64, Intel Xeon Platinum 8573C, four-CPU quota. Each timing below uses 100 observations per condition. Median and p95 are in milliseconds. The studies used different CPU allocations, detailed in the linked records. They measure individual operations.

| Operation | Median | p95 | Memory observation |
| --- | ---: | ---: | --- |
| [First editable prompt](interactive/clocks.md) | 0.757 | 1.436 | 1,760 KiB median controller PSS |
| [First local result](interactive/clocks.md) | 1.162 | 2.694 | Separate launch |
| [Key echo under a 500 MiB flood](interactive/README.md) | 0.237 | 1.061 | 6,660 KiB median active PSS |
| [Open a saved local model profile](local/README.md) | 3.90 | 6.38 | 3,584 KiB median app and helper PSS |

The [paired launch](interactive/clocks.md) had a slightly faster median and slower p95 than alpha.11. Local profile creation took 8.88 seconds once. The first model request still has to start inference. The controller and helper samples exclude model weights and guest memory. The [cache experiment](prefix/README.md) reused some input after 12 of 12 permission changes, covering 9,325 of 12,980 total input tokens across the entire run. The test used local Qwen and scripted decisions.

## From a request to a result

[Recorded samples](cli/) · [Study design](cli/plan.json) · [Run receipt](cli/receipt.json) · [How to replay](../../docs/CLI_LAB12.md)

The table measures client work on Linux with a scripted provider, including process startup. Each participating client completed 100 reads and 100 edits. Antigravity had no matching offline adapter for these tasks. Timings exclude model computation, paid service latency and developer review. The two numbers in each cell are median and p95 in milliseconds.

| Endpoint | Bolt | Codex | Claude Code | Pi |
| --- | ---: | ---: | ---: | ---: |
| Source received | 6.60 / 15.81 | 250.34 / 392.75 | 186.60 / 392.37 | 869.04 / 1,225.28 |
| Answer received | 7.93 / 24.11 | 253.42 / 404.21 | 191.28 / 400.40 | 875.65 / 1,229.14 |
| Edit evidence | 7.55 / 16.00 | 254.19 / 452.40 | 178.08 / 271.57 | 846.72 / 1,109.90 |
| Edit response | 10.14 / 20.04 | 326.65 / 539.81 | 200.18 / 302.47 | 880.40 / 1,135.75 |
| Patch collected after exit | 18.77 / 33.40 | 5,390.89 / 5,596.07 | 207.94 / 314.56 | 1,001.38 / 1,334.36 |

The read protocol required the exact 2,204 source bytes. Bolt used two scripted decisions, checked the private patch and exported it separately. Peers used three decisions and wrote to disposable files. The collector waited for exit. Compare response times separately from artifact times, especially for Codex. The adapter used fallback metadata for 100 reads and 100 edits with Codex.

### Signed-out launch

Each client completed 100 version and 100 help commands. Screen timing stops at a client-specific event. Only the two editors are ready for typing. Proportional memory includes visible helpers and is sampled on separate launches. The [first attempt](STUDY.md) ended during command checks and was excluded.

| Client | Screen | Time, median / p95 ms | PSS, median / p95 MiB |
| --- | --- | ---: | ---: |
| Bolt | editor | 1.06 / 4.49 | 0.89 / 0.90 |
| Codex | sign-in | 3,745.54 / 7,248.47 | 122.40 / 123.80 |
| Claude Code | network-blocked | 182.45 / 557.10 | 113.05 / 114.01 |
| Pi | editor | 849.28 / 1,924.89 | 105.29 / 107.10 |
| Antigravity | sign-in | 448.36 / 1,013.90 | 309.67 / 323.66 |

The signed-out timing and memory measurements use separate launches. The editor’s 0.89 MiB median PSS here and the 1,760 KiB median in the paired launch trial reflect different processes and sharing conditions. PSS apportions shared pages across the processes using them. The sign-in and network warning rows describe different startup states.

Recompute these values on Linux with `./compare.sh --recorded`. The runs used CPUs 2–4 under a shared four-CPU quota, with concurrent work on the host. [Exact CLI versions and options](cli/commands.jsonl) identify the tested clients.

## Searching and reading

[Raw search and read trials](files/README.md) · [Method and exclusions](STUDY.md)

| Four queries over 8,192 files | Median ms | p95 ms | Faster than Codex in paired rounds |
| --- | ---: | ---: | ---: |
| Bolt default | 124.046 | 172.612 | 3 / 100 |
| Bolt `/find-all --parallel` | 70.458 | 134.246 | 50 / 100 |
| Codex and four ripgrep workers | 71.056 | 113.101 | — |
| Direct ripgrep, four workers | 31.750 | 57.576 | — |

Bolt checks source eligibility and consistency. On this generated tree the default loses to Codex. The parallel option split the pairs evenly, with a slower tail. For eight excerpts from a 32 MiB file the medians were 41.675 ms for Bolt, 77.751 ms for Codex and 37.997 ms for direct `sed`. Selection and initialization were excluded. [Searching another folder in Sandboxed](folders/README.md) has a separate workload.

## What still needs validation

Only [Linux x86-64](platforms/README.md) ran natively. The Linux ARM64 and Windows checks used emulation or compatibility software. The two macOS builds received binary inspection only. The [release gates](../../docs/STATUS.md) still require native coverage, signing, a full endurance run, representative live model work with actual costs, and independent review. These trials cannot establish the fastest harness or a production-ready release.
