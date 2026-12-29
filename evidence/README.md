# What was exercised

All example projects and case definitions in this folder are development fixtures. The attached Codex conversation supplied coding decisions through the same local tools exposed to another client. The examples are visible. They are not a blind evaluation, an external code review or evidence of a production success rate.

## Current Linux preview · alpha.12

[Results and limitations](alpha12/RESULTS.md) · [Study notes](alpha12/STUDY.md) · [Offline release checks](../docs/RELEASE12_CHECKS.md)

- [Terminal walkthrough](alpha12/access/README.md) shows the file picker in two widths. [Local Qwen](alpha12/prefix/README.md) measures prompt reuse after access changes.
- [Private work across folders](alpha12/runtime/README.md) covers file selection, search, draft edits, guest runs and changes in permissions. [Upgrade and rollback](alpha12/upgrade/README.md) uses disposable copies of saved histories.
- [Checkout repair](alpha12/pricing/README.md) shows why two green patches can differ at the shipping threshold. The independent checker runs on the original and the delivered revision.
- [Warm launches, typing, pressure and recovery](alpha12/interactive/README.md) are measured separately from [file tools](alpha12/files/README.md) and [CLI comparisons](../docs/CLI_LAB12.md). Use `./compare.sh --recorded` on Linux to check the current results without making a provider request.
- The [six build targets](alpha12/platforms/README.md) have [paired LLVM IR](../docs/LLVM.md). Only Linux x86-64 ran on native hardware.

## Earlier preview · alpha.11

[Results and limitations](alpha11/RESULTS.md) · [Study plan](alpha11/STUDY.md) · [Offline release checks](../docs/RELEASE11_CHECKS.md)

- [Private work across folders](alpha11/runtime/README.md) covers file selection, search, draft edits, guest runs and changes in permissions. [Upgrade and rollback](alpha11/upgrade/README.md) uses disposable copies of saved histories.
- [Checkout repair](alpha11/pricing/README.md) shows why two green patches can differ at the shipping threshold. The independent checker runs on the original and the delivered revision.
- [Warm launches, typing, pressure and recovery](alpha11/interactive/README.md) are measured separately from [file tools](alpha11/files/README.md) and [CLI comparisons](../docs/CLI_LAB11.md). Use `./compare.sh --recorded-alpha11` on Linux to check the alpha.11 results without making a provider request.
- The [six build targets](alpha11/platforms/README.md) have [paired LLVM IR](../docs/LLVM.md). Only Linux x86-64 ran on native hardware.

## Earlier preview · alpha.10

[Measurements](alpha10/RESULTS.md) · [Linux installation proof](alpha10/downloads/README.md) · [Local prefix replay](alpha10/prefix/README.md) · [Four-client local trial](alpha10/transfer/README.md). Use `./compare.sh --recorded-alpha10` from the current source tree for that CLI study.

## Linux benchmarks and platform checks · alpha.9

[Results and limitations](alpha9/RESULTS.md) · [Terminal and recovery](alpha9/terminal/README.md) · [Offline audit](alpha9/RESULTS.md#offline-audit)

The [build records](alpha9/platforms/README.md) identify six targets from [the same sources](alpha9/INPUTS.md). The [offline checks](alpha9/offline/README.md) include a [checkout repair](alpha9/pricing/README.md) with four passing tests and 18 known additional cases. The [lane example](alpha9/lanes/README.md) includes two incorrect patches and a stale revision.

- The [CLI study](alpha9/cli/README.md) measured startup and memory for five clients. Four ran the scripted read and edit tasks. Replay the saved comparison on Linux with `./compare.sh --recorded-alpha9`.
- [Prompt timing and PSS](alpha9/terminal/prompt.md) pair alpha.9 with alpha.8. The [search and read trials](alpha9/files/README.md) compare Bolt with warm Codex and direct tools. The [Code Mode experiment](alpha9/tools/README.md) measures grouping within a scripted agent task.

## Earlier measurements · alpha.8

[Release findings](alpha8/RESULTS.md) · [Five CLIs](alpha8/cli/README.md) · [Search and reads](alpha8/files/README.md) · [Terminal memory](alpha8/terminal/README.md) · [Code Mode and extensions](alpha8/terminal/CALLS.md)

## Terminal tools and CLI comparisons · alpha.7

[Start with the release findings](alpha7/RESULTS.md). Follow the same [checkout task](alpha7/offline/README.md) through a skill, a named extension, Code Mode and one local MCP lookup. Inspect the [private patch](alpha7/offline/checkout.patch), the [wrong lane repairs](alpha7/lanes/README.md) and [both guest workloads](alpha7/guest/README.md).

[Terminal memory](alpha7/terminal/README.md), [five CLI profiles](alpha7/cli/README.md) and [search and large-file excerpts](alpha7/files/README.md) use the same Linux build. Run `python3 -EsB scripts/check_alpha7.py` from a full source or CLI distribution on Linux to audit the saved records offline.

[File count and CPU time](development/directory/README.md) vary the number of source files while holding the content fixed. The Linux-only follow-up includes counts of the filesystem calls made by each search. [Fixed-revision search](development/frozen/README.md) measures the trade-off between a slower first lookup and reusing a captured selection. [One hundred independent output floods](development/terminal/flood.md) separate terminal echo during a task from editor echo afterward.

## ChatGPT sign-in, grouped search and first decisions · alpha.6

The [measurements](alpha6/RESULTS.md) separate [complete local tasks](alpha6/paired.jsonl), [native client tools](alpha6/files.jsonl), [multi-pattern search](alpha6/queries.jsonl) and [repairs inside Codex](alpha6/client-focus.jsonl). [Single-error injections](alpha6/barriers.json) test whether review can accept a receipt after a reported storage failure. See the [TLA+ results](alpha6/formal.json), [build records](alpha6/platforms/builds.jsonl) and [LLVM manifests](alpha6/ir/).

The [local account checks](alpha6/login.json) use pseudo-terminals, an empty executable search path, a temporary vault, locally signed identity tokens and a synthetic model stream. No real sign-in or inference is part of this run. [Local status samples](alpha6/login-timing.jsonl) include the previous and current ordering on a synthetic signed-out repair. An [attached investigation](alpha6/self.jsonl) cites four definitions in Bolt. The [focused repair](alpha6/witness.jsonl) has a [review](alpha6/witness.review.jsonl), [trace](alpha6/witness.trace.jsonl) and [inert export](alpha6/witness-export/). Its six outcomes must match the independent [external patch check](alpha6/lanes/correct.jsonl).

In [signed-out Linux traces](alpha6/standalone.json), each command launched only Bolt. The [direct provider repair](alpha6/direct/fix.jsonl) combines a synthetic sign-in and two scripted Responses with a real isolated checker. The [fixture report](alpha6/direct/report.json) records the exact paths requested on the local peer. Compare the three grades with the [scripted client](alpha6/lanes/scripted.jsonl) and the final patch with the external check. Usage counts on the local peer are test values.

The [two direct read comparisons](alpha6/decisions/report.json) count complete serialized model request bodies. Compare [four separate searches](alpha6/decisions/single.jsonl) with [one grouped request](alpha6/decisions/group.jsonl) and [an initial read](alpha6/decisions/read.jsonl) with [an opening excerpt](alpha6/decisions/focus.jsonl).

Run `python3 scripts/check_alpha6.py` for the consistency audit. Add `--json` to obtain the distributions. Use `python3 -m unittest discover -s scripts` for the negative controls.

The [charts](alpha6/report.html) are generated from those distributions. Switch between median and p95 locally. The separate [process memory breakdown](alpha6/residency.jsonl) and [connection comparison](alpha6/connection.jsonl) preserve both warm-ups and all measured pairs. The first [fresh-client series](alpha6/attached-pairs.log) and the [connection experiment](alpha6/connection.log) retained abnormal exits. User-facing test transcripts omit trailing empty lines.

## File tools and compiler output · alpha.5

[Read the results](alpha5/RESULTS.md) alongside the [file protocol](../docs/FILE_TOOLS.md) and [LLVM build guide](../docs/LLVM.md).

- [The file trial](alpha5/files.jsonl) used fresh Bolt controllers and one open official Codex app-server. [Paired client trials](alpha5/attached-pairs.jsonl) used a different process boundary. Each pair called both MCP and native file tools inside the same new client. The [Codex correction](alpha5/codex.json) checks a failed patch followed by a successful one.
- [Platform records](alpha5/platforms/builds.jsonl) and [LLVM manifests](alpha5/ir/) identify six Rust targets. Native Linux ran the CLI, the [stale-link checks](alpha5/lanes/) and [project imports](alpha5/guest-imports.txt). Other runtime reports cover compatibility under emulation or Wine. The Mac builds have structural checks only.
- [Default tests](alpha5/test-default.txt) and [checkpoint tests](alpha5/test-checkpoint.txt) include 83 passes per configuration. The extra guest test was invoked separately. The [first interrupted guest creation](alpha5/guest-interrupted.txt) is retained separately from the fresh fixture run.
- [TLA+ results](alpha5/formal.json) cover six bounded designs and twenty recorded replays with both tla-ts and TLC. The group model checks selection, byte allowances, progress, source validity and completion.
- Run `python3 scripts/check_alpha5.py` for a consistency audit. This verifies recorded manifests, not the contents of a separate download. The [IR packager](../scripts/package_ir.py) checks actual module digests. To run the negative controls use `python3 -m unittest discover -s scripts`.

## Performance preview · alpha.4

Read the [measurements](optimization/RESULTS.md) alongside the [methods and limitations](../docs/OPTIMIZATION.md). Separate [pilot records](optimization/pilot/) show the intermediate changes and unsuccessful attempts. The [preview platform records](optimization/platforms/builds.jsonl) are for the compiled inputs in revision `38e38eb2bb5ca0f1533c2595ea1add780e27e1a2`.

- [Default](optimization/rust-default.txt) and [checkpoint](optimization/rust-checkpoint.txt) configurations each passed 62 offline Rust tests. The [multi-module guest test](optimization/guest-imports.txt) and [isolation probes](optimization/guest-probes.json) ran separately.
- The [Codex protocol test](optimization/codex-client.json) and [native host test](optimization/platforms/native-linux.json) refer to the current preview executable. [Current source references](optimization/harness-ask.jsonl) and both [sync count trials](optimization/syncs/report.json) are included in the bounded TLA+ replay.
- The [lane fixture](../tests/fixtures/lanes/) captures the PRD's example of an incoming link that survives removal. The [private export](optimization/lanes/patch/change.patch) preserves the adjacent link. The negative controls challenge the same checker with a missing valid link, an input mutation and an old revision.
- [Search and read timings](optimization/SEARCH.md) compare the preview and an optional pilot against the official Codex app-server. The [method and quick command](../docs/SEARCH.md) describe the coverage, process boundaries and memory trials.
- The [interrupted TypeScript control](optimization/interruption/) retained a pending guest intent without a final receipt. The recorded guest was destroyed. We kept the unknown result and its deadline charge. No repeat replaced it.
- Use `python3 scripts/check_performance.py` for offline consistency checks on the preview. `python3 scripts/test_performance.py` checks that damaged evidence is rejected.

## Historical release build · alpha.3

[Six target records](platforms/builds.jsonl) identify the build inputs, compiler, flags implied by each target, image format checks and executable digests for Rust revision `9e518a648ca96c5874dd8f06c24062dbbf4131e1`. The later source commits add documentation, packaging, model checks, tests and evidence. The packaging tool compares every tracked Rust, Cargo, guest and example input to the frozen build.

- [55 Rust tests](release/rust-tests.txt) ran offline. The separate [guest integration test](release/guest-imports.txt) exercised three real multi-module profiles. Source formatting and Clippy with warnings denied also passed. The Cargo target path in the test log is shortened.
- The [native Linux report](platforms/native-linux.json) and the four portable transcripts cover [native x86-64 Linux](platforms/linux-x86_64.txt), [emulated ARM64 Linux](platforms/linux-arm64.txt), [Windows x64 via Wine](platforms/windows-x86_64.txt) and [Windows ARM64 via Wine in QEMU](platforms/windows-arm64.txt). Wine initialization diagnostics are retained. These are compatibility checks on synthetic files. Neither Windows build ran on native Windows.
- Both Mac slices were cross-compiled without the Apple SDK. The metadata check validated the minimum OS, loader, imports and all 601 ARM64 ad-hoc code pages. No macOS program was launched.
- The official [Codex app-server interoperability test](release/codex-client.json) found all six MCP tools. An ephemeral client submitted a scripted wrong edit and a correction. The first failed the named assertion. The second passed all three literal checks. No sign-in or inference was requested.
- The release checker also imported the previously exported [JavaScript](release/js-check.jsonl) and [TypeScript](release/ts-check.jsonl) diffs. Each reproduced the original assertion and passed all three existing tests on the candidate with zero skips and zero model decisions.
- On the release executable, with the other heavy workloads stopped, the [new Python coding task](release/python-fix.jsonl) used the same source selection, limits and test file as the timed-out baseline. This Codex conversation inspected two modules, then edited one exact expression. The same four tests passed with zero skips, including the delivery charge assertion that previously observed 0 instead of 550 cents. The [export](release/python-patch/change.patch) passed [five separate examples](release/python-recheck.jsonl) with zero model decisions.
- The [Python trace](release/python-trace.jsonl) reports 77.276 seconds to the coding receipt, including 24.485 seconds for the baseline, 22.451 for the candidate, and 29.932 waiting for client decisions. Session waits include client orchestration and model time. The independent check took 23.149 seconds. A sampled controller PSS peak of 2,796 KiB and an emulator RSS peak of 222,312 KiB describe different processes. Neither is an aggregate workload measurement.

## Earlier connected sessions

| Run | Observed result | Record |
| --- | --- | --- |
| Python checkout | The existing voucher calculation absorbed the delivery charge. The attached session inspected the selected source and proposed a private edit. The function checker required all five observations, including the original shipping threshold and the empty order. A later independent check reproduced the candidate without a model. | [Investigation](first-session/session-ask-1.jsonl) · [fix](first-session/session-fix-1.jsonl) · [recheck](first-session/recheck.jsonl) |
| TypeScript catalog via MCP | The first attempt deliberately normalized text without removing combining marks. It passed 5 of 7 examples. After inspecting a helper the client revised the patch. The second candidate passed all 7. The three guest intervals dominated this trial. | [Responses](mcp-session/responses.jsonl) · [reconstructed requests](mcp-session/inputs.jsonl) · [patch](mcp-session/catalog-patch/change.patch) |
| JavaScript URL builder | One existing assertion failed on `abc/def`. Two decisions produced a private one-line edit. The same three Node tests then passed. A separate host-side comparison checked the exact exported patch against five different function examples. | [Session](release/web-session.jsonl) · [patch](release/web-patch/change.patch) · [independent comparison](release/web-recheck.jsonl) |
| Bolt’s own Rust source | A read-only investigation of guest reconciliation returned three references for that build without executing a check. The evidence test compares these with the saved excerpts and the new investigation with the current source. | [Investigation](release/harness-ask.jsonl) |

`test-files/` contains additional earlier checks on existing [Python](test-files/py.jsonl), [JavaScript](test-files/js.jsonl) and [TypeScript](test-files/ts.jsonl) test files. The recorded suites passed 4, 3 and 3 tests respectively with zero skips. `guest-imports.txt` records initial multi-module import checks.

The standalone CLI reported ChatGPT sign-in locally, but a separate minimal live probe returned HTTP 401. No project source was passed to that probe. The tests against the standalone CLI protocol use an offline stand-in. The connected sessions used this Codex conversation directly. They did not authenticate a second Codex client. Bolt cannot observe the outer client's actual tokens or subscription charges. Zero token counters in early records with no usage report mean unknown.

## Preserve the failures

While other compilation and emulation jobs were running, the independent JavaScript check timed out waiting for Docker to acknowledge one guest creation. The [original task](recovery/create-timeout.jsonl) withheld a result with exit 6 after about 44.6 seconds. Inspection found an exact matching container that Docker had created but never started. There had been no candidate test execution on that guest.

The [preview](recovery/preview.jsonl) and a [wrong ID](recovery/wrong.jsonl) left it alone. Explicit approval of the full ID allowed guarded [removal and confirmation](recovery/applied.jsonl). Reading the [resolution](recovery/replay.jsonl) repeated no write. The final release executable read the same resolution without Docker access. The original journal remains unresolved as historical evidence. A separate, fresh verification used the original patch and reviewed revision. It took about 32.8 seconds. The original coding session took about 95.8 seconds including waits. These intervals belong to different tasks and all count toward the cost of this experiment.

A subsequent [Python baseline](recovery/python-wall-limit.jsonl) hit the guest time limit under concurrent load. It ended with exit 3 after about 54 seconds. No authorization was expanded, no decisions were requested, no candidate was produced and the guest was accounted for.

## How to read the evidence

These files span multiple development builds. The JavaScript session and its recheck used the build immediately preceding the recovery command. The Rust investigation and release tests use the final controller. The source inputs for each claim are the exact bytes and modes selected at the time. An extracted copy on another filesystem can have a different revision. Historical receipts do not certify your checkout.

An export's `COMPLETE` marker binds the three associated files. Local digests detect accidental corruption. They establish neither authorship nor the completeness of the agreed examples. The human review state remains pending. No product command applied a fix to the example projects.

Run `python3 scripts/check_evidence.py` from the source root to check the included records without executing a project. See the [TLA+ report](model-check.json), [model scope](../formal/README.md) and [build instructions](../docs/BUILD.md).

## Historical portable controller timing · alpha.3

[Raw paired trials](release/cli-runs.jsonl) exercised the final static Linux x86-64 executable with a scripted session over stdin. Every pair began with an identical wrong change and ended with the same checked candidate. One client inspected the edited lines again. The other reused the revision-bound handle attached to the failure response. The input actions were prewritten. There was no inference, real model wait, human review, runtime test or VM startup. Each invocation used a fresh private state directory.

| Client behavior | Measured runs | Decisions | Checks | Process p50 | Process p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Another inspection | 100 | 4 | 3 | 27.279 ms | 48.492 ms |
| Use the supplied handle | 100 | 3 | 3 | 25.511 ms | 50.891 ms |

One warm-up pair was excluded. Runs were serial and order was randomized within pairs. The raw header records the CPU model, host kernel, CPU quota, ambient pressure and artifact digest. These are complete CLI subprocess intervals on one small text-only task. One decision was removed. The p95 did not improve. No model latency, end-to-end savings or general speed claim follows from these timings.
