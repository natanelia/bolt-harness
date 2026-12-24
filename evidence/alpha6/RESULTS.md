# Bolt 5.0.0-alpha.6 measurement notes

24 December 2026 · Linux x86-64 · [Interactive charts](report.html) · [Sign in with ChatGPT](../../docs/CHATGPT.md)

`bh login` and model requests now use the OpenAI endpoints directly. Bolt can run without Codex installed. The Codex binaries below serve as the requested comparison and optional client. Experiments used temporary profiles with no personal credentials. We made no live inference requests, incurred no API charges and did not test an account's eligibility.

**For these local tool calls, Bolt returned matching results sooner at both p50 and p95.** A single search took 2.082 ms at p50 compared with 59.912 ms through Codex. A 128 KiB read took 2.454 ms compared with 3.921 ms. The largest ratio includes the cost of launching a sandboxed search process. The running tool and full-process experiments have different boundaries. No end-to-end coding speedup can be inferred.

## Direct tools

Latency in milliseconds, shown as **p50 / p95**. Lower is better. Median ratios divide the second column of measurements by the first. A ratio above 1 favors the first. Wins count individual matched trials. Each timing condition has one uncounted warm-up and 100 recorded trials with warm filesystem caches.

| Workload | Bolt | Codex | Median ratio | First faster |
| --- | ---: | ---: | ---: | ---: |
| Search for one line | 2.082 / 4.506 | 59.912 / 87.081 | 28.78× | 99/100 |
| Search for four lines | 2.446 / 5.035 | 59.626 / 82.646 | 24.37× | 100/100 |
| Read nine files, 99,000 bytes | 2.087 / 4.592 | 4.956 / 9.915 | 2.38× | 92/100 |
| Read one file, 128 KiB | 2.454 / 4.981 | 3.921 / 9.096 | 1.60× | 81/100 |
| Local signed-out status | 3.606 / 7.390 | 31.625 / 53.748 | 8.77× | 100/100 |

- **Search.** The selected text is 369,651 bytes in 61 files. Bolt has validated the selection before the timed tool request. The comparison uses the official, already-running Codex app-server with a network-disabled, read-only `command/exec` running ripgrep in fixed-string mode. One invocation handles all four patterns in the multi-query comparison. The timings include Codex's process and sandbox setup for the command. They cannot isolate the search algorithm.
- **Reads.** The drivers reconstruct and check all 99,000 or 131,072 bytes. Nine native `fs/readFile` calls are pipelined in one flush. Bolt returns three or four pages in response to one inspection. The direct measurement stops when the bytes and next prompt arrive. The task must still finish with the right source references and pass an independent receipt review. Native file calls have different snapshot and recovery guarantees.
- **Local status.** The status comparison starts each executable in a fresh temporary profile with an empty executable search path. Bolt reports structured local state. Codex prints its signed-out message. This row measures startup and a local status check. Neither opens a browser or contacts the model.

[Raw tool samples](files.jsonl) · [Four-literal trials](queries.jsonl) · [Local status samples](login-timing.jsonl)

## Cost of going through Codex

Each pair uses a fresh task in one warm Codex client. The native side uses the same tools as above. The other side calls Bolt via MCP over standard I/O. The direct ChatGPT provider never needs this bridge.

| Workload | Bolt through MCP | Native Codex | Median ratio | First faster |
| --- | ---: | ---: | ---: | ---: |
| Search for four lines | 6.588 / 12.230 | 80.792 / 120.040 | 12.26× | 100/100 |
| Read nine files, 99,000 bytes | 10.759 / 24.525 | 8.607 / 19.325 | 0.80× | 36/100 |
| Read one file, 128 KiB | 9.636 / 19.524 | 5.118 / 9.783 | 0.53× | 4/100 |

Search saved a process launch even after paying for the bridge. Reads showed the downside of the extra client round trip. The native Codex tools won on median for both read sizes. Bolt's direct measurements above are the relevant ones for a standalone session. See the separate [client measurements](attached-pairs.jsonl) before planning an integration.

**Shutdown reliability remains open.** In the fresh-client series, all 100 measured results matched the source and survived independent review. The driver returned a failure after collecting `bh` exit status −9 (SIGKILL) on trials 19, 25, 46, 55, 58 and 93. We kept [all samples](attached-pairs.jsonl) and the [failure log](attached-pairs.log). The exit statuses do not identify the sender. The three warm-client series recorded no abnormal adopted helper exits.

A [separate paired experiment](connection.jsonl) changed only discovery. Asking for the inventory inside the active thread let Codex reuse its connection. Startup was 490.067 / 658.791 ms, compared with 528.170 / 663.199 ms for global discovery. The thread lookup won 63/100 pairs at startup. Whole client lifetime was 586.985 / 840.579 ms compared with 640.592 / 815.929 ms. The global arm reported two [additional abnormal exits](connection.log), trials 32 and 100. The thread arm reported none. Its longer p95 lifetime and small event counts leave this optimization experimental.

[Warm client search](client-search.jsonl) · [Warm client reads](client-read.jsonl) · [Fresh client control](attached-pairs.jsonl)

## Full local tasks and memory

This second experiment compares two versions of Bolt. Timings run from process start through exit. Each pair must deliver equal answers or equal candidate revisions. Source validation, edits, checks and receipt creation count. The repairs are scripted local text tasks with one incorrect edit and a correction. They require no language runtime, provider call or human review.

| Workload | Alpha.6 | Alpha.5 | Median ratio | First faster |
| --- | ---: | ---: | ---: | ---: |
| Search for one line | 22.701 / 29.416 | 32.226 / 48.349 | 1.42× | 93/100 |
| Read nine files, 99,000 bytes | 14.125 / 27.673 | 17.964 / 28.415 | 1.27× | 73/100 |
| Read one file, 128 KiB | 15.815 / 29.676 | 18.604 / 33.673 | 1.18× | 72/100 |
| Both read groups, JSON Lines | 19.668 / 25.805 | 23.698 / 30.491 | 1.20× | 76/100 |
| Both read groups, local MCP | 23.875 / 36.589 | 29.793 / 44.879 | 1.25× | 86/100 |
| Private repair, one file | 22.754 / 34.865 | 22.954 / 34.525 | 1.01× | 52/100 |
| Private repair, 61 files | 46.175 / 59.593 | 60.075 / 77.358 | 1.30× | 82/100 |

The largest median reduction in the full-process table was a single-line search, down 29.6%. The one-file edit was close to a tie and p95 increased by 0.34 ms. In a separate [system call trace](barriers.json) the sampled source opens fell from 20 to 6, and journal syncs from 4 to 2 for the read-only session. This optimization keeps the byte comparisons and a durable completion barrier. None of the nine injected errors resulted in an accepted answer or verified repair, either live or on replay.

| Controller PSS in MiB | Alpha.6 | Alpha.5 |
| --- | ---: | ---: |
| Search for one line | 3.715 / 3.719 | 2.781 / 2.785 |
| Read nine files, 99,000 bytes | 3.469 / 3.477 | 2.473 / 2.520 |
| Read one file, 128 KiB | 3.477 / 3.523 | 2.523 / 2.570 |
| Both read groups, JSON Lines | 3.602 / 3.648 | 2.656 / 2.699 |
| Both read groups, local MCP | 3.691 / 3.695 | 2.742 / 2.746 |
| Private repair, one file | 3.254 / 3.258 | 2.363 / 2.363 |
| Private repair, 61 files | 3.738 / 3.738 | 2.879 / 2.879 |

**Memory rose on every workload.** In a separate [100-pair breakdown](residency.jsonl), Linux reported 3,804 KiB PSS at p50 after returning the matching line, up from 2,848 KiB. File-backed PSS rose from 2,204 to 3,180 KiB. Anonymous PSS fell from 644 to 624 KiB. These samples point to file-backed pages, including mapped code and data. They do not isolate any single dependency. The measured increase exceeds the proposed 5% memory guard. This is a preview.

PSS is the highest sampled proportional set size of the individual Bolt process per task. These are separate runs. PSS can miss short spikes. Private memory, shared executable pages and the number of simultaneous processes can all change the result. QEMU, the guest worker, Docker, Codex, client memory and inference are outside the controller numbers.

[Raw paired release trials](paired.jsonl) · [Source and durability fault trials](barriers.json)

## Reducing requests

| Workload | Fewer calls | Original sequence | Median ratio | First faster |
| --- | ---: | ---: | ---: | ---: |
| Group four literal searches | 2.446 / 5.035 | 8.076 / 12.654 | 3.30× | 96/100 |
| Supply the starting file during setup | 69.453 / 129.089 | 71.390 / 125.590 | 1.03× | 59/100 |

The [grouped search](queries.jsonl) took 22.301 / 30.571 ms for the whole process compared with 27.794 / 38.581 ms for four separate tool requests. For the [focused repair](client-focus.jsonl) in Codex, the controller reached a valid candidate in 21.589 / 43.281 ms compared with 28.424 / 58.849 ms. Full task timing includes client work. Its p95 was slightly worse with focus. Focus is opt-in on an already selected file.

The next comparison counts actual serialized Responses request bodies in two small [scripted investigations](decisions/report.json), including the instructions, action schema and current context. It excludes transport, headers, sign-in and replies. Each script uses a temporary local issuer and a synthetic streaming peer. The same source bytes, limits, answers and citations must agree within each pair. The release binary reviews all four records.

| Investigation | Separate steps | Combined step | Reduction in body bytes |
| --- | ---: | ---: | ---: |
| Four independent literals | 5 requests · 24,332 bytes | 2 requests · 9,558 bytes | 60.7% |
| Known starting file | 2 requests · 8,533 bytes | 1 request · 4,514 bytes | 47.1% |

Each example ran once per path. A real model can make different decisions. These counts cannot establish end-to-end latency, token savings or monetary savings.

[Separate requests](decisions/single.jsonl) · [Grouped search](decisions/group.jsonl) · [Explicit read](decisions/read.jsonl) · [Opening excerpt](decisions/focus.jsonl)

## Checking an actual repair

The [development fixture](../../tests/fixtures/lanes/) starts with AB, AC and BA. Removing B left AB and AC. The protected example requires only AC and the original input must stay intact. Two wrong patches each satisfied two of six cases. [One erased valid neighbors](lanes/clear.jsonl), [one modified the input](lanes/mutate.jsonl). [An old revision](lanes/stale.jsonl) was rejected before booting a guest.

| Path | Checks | First valid (s) | Task (s) | Largest span (s) | Controller PSS (KiB) | QEMU RSS (KiB) |
| --- | ---: | ---: | ---: | --- | ---: | ---: |
| [Scripted Responses, wrong edit then repair](direct/explain.jsonl) | 3 | 16.923 | 16.930 | Baseline 5.891 | 10,683 | 176,268 |
| [Scripted local session, wrong edit then repair](lanes/scripted.trace.jsonl) | 3 | 17.872 | 17.874 | Baseline 6.510 | 3,376 | 176,488 |
| [Attached session with initial excerpt](witness.trace.jsonl) | 2 | 25.597 | 25.598 | Wait for client 10.492 | 3,304 | 176,576 |
| [External diff, no model](lanes/correct.trace.jsonl) | 2 | 9.499 | 9.500 | Candidate 5.030 | 3,292 | 176,372 |

Each row is one observation in the local environment. The first three repair paths and the independent check ended with the same candidate and identical grades. The direct test uses a Rust test executable with test-only loopback transport. The stand-alone release binary [reviewed](direct/review.jsonl) and [exported](direct/export.jsonl) its saved patch after confirmed local sign-out. The exported [patch](witness-export/change.patch) matches the reference exactly. No checkout writes, skips or unresolved effects were reported on these successful runs. User review remains pending.

The two synthetic Responses arrived within a few milliseconds on loopback. Baseline and candidate spans covered 16.256 of 16.930 seconds. Of that interval, QEMU reported 8.434 seconds across three fresh VMs. Guest driver durations are inside those spans and cannot be added again. The next useful experiment for this fixture would isolate guest creation and teardown from guest runtime. This experiment cannot determine the dominant cost with a live provider.

The direct run includes a test build's local passphrase unlock. The initial browser exchange, later logout, replay and export fell outside the task timer. The attached session includes the delay until the external client supplied its edit. The task timer ends before human review and excludes separate review commands. No billing or human review time was measured.

The [runtime test](guest-imports.txt) exercised project imports in Python, JavaScript and TypeScript. [Six independent VM probes](guest-probes.json) checked execution boundaries, expected outcomes and incomplete evidence. An [earlier TypeScript attempt during concurrent builds](pilot/README.md) returned incomplete observations and was withheld. It remains a reliability warning. Guest support is limited to the pinned Linux x86-64 profile. Memory admission is separate from enforcement. Host-wide peak memory and per-task Docker attribution remain unmeasured.

## Sign-in and recovery checks

- The [74 account scenarios](login.json) include successful and denied local authorization, issuer and audience errors, nonce and signature validation, consent changes, concurrent refresh, interrupted streams, revocation and recovery. The successful exchanges used a local test issuer, never a personal subscription. The shipping binary has fixed production URLs.
- [Nine signed-out commands](standalone.json) each produced a single `execve` and no network system call under Linux `strace`. The fresh home stayed empty. Neither an API key variable nor a Codex home redirected the task.
- Both alpha.6 signed-out repairs stopped without a guest. Both alpha.5 controls booted one guest each before detecting the missing account. The old CLI used a fixed signed-out fixture. Two runs per arm establish operation counts only.
- Both [TLA+ engines](formal.json) agreed on 8,023 distinct states across nine finite models and replayed 20 recorded inputs. All 74 mutations triggered the intended failures and 46 coverage goals were reached. The models exercise specific invariants within their declared bounds.
- [Default](test-default.txt) and [checkpoint](test-checkpoint.txt) Rust suites each passed 104 tests. The two ignored integration entries cover the local identity peer and guest runtime. They ran separately on the checkpoint build.
- [Native Linux](platforms/native-linux.json), [emulated Linux ARM64](platforms/linux-arm64.txt), [Windows x64 via Wine](platforms/windows-x86_64.txt) and [emulated Windows ARM64](platforms/windows-arm64.txt) completed the portable checks. The [six builds](platforms/builds.jsonl) have [541 LLVM modules](../../docs/LLVM.md) and 8,302 indexed controller functions. macOS used cross-compilation and structural checks. Native macOS, Windows, Linux ARM64, WSL and operating-system login integrations need validation.

## Repeat the measurements

The test host reported Linux 6.18.64 on an Intel Xeon Platinum 8573C, with a four-core cgroup quota and 16 GiB memory ceiling. Python 3.12.14 drove the measurements. Builds used Rust 1.100.1 and LLVM 23.1.5. The comparison used `codex-cli 0.172.0-alpha.2` and ripgrep 15.2.0. Runs used a fresh temporary project or state per arm as recorded. The release and native control comparison orders were seeded. The raw files record the sequence, warm-ups and available load, CPU quota and memory event counters. Pressure stall readings were unavailable. No caches were forcibly evicted. Per-condition quantiles use nearest ranks 50 and 95. These developer trials do not measure cold boots or supply confidence bounds.

The [three-cycle local diagnostic](quick-local.log) took 0.71 s with no Codex or ripgrep executable on its search path. The [quick comparison](quick.log) took 1.13 s with both installed. These are script timings from individual runs. The local diagnostic checks four workloads. The Codex quick comparison includes sequential and pipelined nine-file reads. Its fast mode checks executable metadata. The 100-trial measurements use complete file digests. The [driver memory control](driver-buffers.json) isolates hashing the same 320,253,624-byte executable.

Run at the root of a Linux binary package.

```sh
./compare.sh --local
./compare.sh --codex --cycles 100
python3 -EsB scripts/check_alpha6.py
python3 -EsB -m unittest discover -s scripts
```

Only the second command needs the official Codex CLI and ripgrep. The last two audit recorded results, without model calls or guest launches. See [file experiments](../../docs/FILE_TOOLS.md) and [build and integration tests](../../docs/BUILD.md) for exact commands. The [release controls](../../docs/CONTRACTS.md) describe where evidence expires. A large speed ratio on one operation cannot establish an advantage on whole coding tasks. The consented task pilot, blinded human grading, billing comparison, memory-pressure testing and soak remain open.
