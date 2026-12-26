# Bolt will use Rust

The CleverLang experiment ended on 26 December 2026. Bolt now has one supported source tree and one build, in Rust. The experimental checkout, compiler and binaries were removed. Only the historical comparison data and analysis remain. The older build and account commands below describe the archived experiments. Their drivers were last present in Rust commit `a84bfc0`, and the separate experimental sources are no longer available in this workspace.

## What changed the decision

The development target is time to a correct, reviewable patch under the requested budget. For a short repair the CleverLang controller took about 2 ms less. Rust took about 2 ms less on the 61-file repair and used less peak memory there. Rust also finished the larger reads, searches, checks, reviews and exports sooner. A live model request or a second repair attempt can cost more than these local differences. A small, synthetic lead cannot establish a live advantage. Continuing with Rust also retains the existing platform work, integration suite and release pipeline.

Both optimized binaries passed the same [245 CLI tests](workflows-af156bd.json). Further testing with repeated lines exposed a Rust undo defect outside those 245 cases. The raw release results below describe the binaries **before** that correction. The CleverLang arm passed its [42 source controls](controls-af156bd.json) and the [bounded stream trial](streams-af156bd.json). Its 18-hour terminal run was cancelled at retirement. There is no completed soak comparison.

## Final paired measurements

Linux x86-64, Intel Xeon Platinum 8573C, four CPU quota, kernel 6.18.64. Each row is 100 warm, alternating pairs after a warm-up, with a new process per command. The columns show p50 / p95 wall time in milliseconds and the median per-child peak RSS in KiB, from `wait4`. This does not measure total system memory. Rust release `7742182` and CleverLang release `af156bd` used private RAM-backed synthetic files. The two-edit repair uses a scripted client that first tries a wrong value. The 61-file case adds 60 selected TypeScript files. The independent check consumes a diff. Review and export reopen the one-file result. These are separate workloads. Do not add their medians. The figures exclude inference, network, project VM execution and human review.

| Workload | Rust ms | CleverLang ms | Rust KiB | CleverLang KiB |
| --- | ---: | ---: | ---: | ---: |
| Two edits, one file | 11.361 / 17.952 | 9.396 / 15.603 | 5994 | 6364 |
| One file, extra read | 11.843 / 21.400 | 9.432 / 12.777 | 6056 | 6364 |
| Two edits, 61 files | 22.178 / 30.908 | 24.476 / 32.922 | 6276 | 7060 |
| 61 files, extra read | 23.196 / 32.117 | 25.146 / 38.504 | 6248 | 7072 |
| External patch check | 8.196 / 13.643 | 8.704 / 13.893 | 5996 | 6108 |
| Review | 5.902 / 9.579 | 8.237 / 11.485 | 5856 | 5272 |
| Export | 6.247 / 9.226 | 8.718 / 16.086 | 5728 | 5256 |
| Version | 3.807 / 7.446 | 5.478 / 10.460 | 3324 | 2820 |
| File glob, 64 of 1,024 files | 6.507 / 11.910 | 10.813 / 18.056 | 4972 | 4740 |
| Eight literals, 1,024 files | 19.937 / 37.004 | 29.725 / 44.268 | 4970 | 4740 |
| Eight ranges, 1 MiB | 8.318 / 13.684 | 12.391 / 21.393 | 4980 | 4648 |
| Eight ranges, 8 MiB | 30.417 / 45.347 | 46.006 / 69.791 | 5032 | 4648 |

The Rust binary was 7,281,944 bytes. The smaller 3,826,208-byte comparison binary required the platform crypto library. The sizes do not include shared libraries. The last clean release build log for this port was interrupted after producing its binary and has no complete edit sequence. The [Rust build study](../build/README.md) covers the feedback loop separately.

To audit the results without either executable, run these commands from the repository root.

```sh
python3 -EsB scripts/check_port_workflows.py --audit evidence/development/ports/workflows-af156bd.json
python3 -EsB scripts/bench_port_session.py --audit evidence/development/ports/session-af156bd.jsonl
python3 -EsB scripts/bench_ports.py --audit evidence/development/ports/source-af156bd.jsonl
```

## Earlier experiments


This first CleverLang build contains local commands. It has less linked functionality than the Rust CLI. Treat its memory and file size as observations about this revision. Use a later matched build to make a replacement decision.

Each command starts a new process in a clean environment with private, memory-backed synthetic sources. One warm-up and 100 warm pairs per command ran on an Intel Xeon Platinum 8573C, 4 CPU quota, shared Linux x86-64. Pair order alternates independently per workload. The first arm and workload order use a fixed seed. Results include process startup, two observations of source, rendering and exit. RSS is the kernel's per-child peak estimate in KiB from `wait4`. It differs from proportional and whole-workload memory. No inference or live authorization.

| Work | Rust p50 / p95 ms | CleverLang p50 / p95 ms | Rust / CleverLang median CPU ms | Rust / CleverLang median peak KiB |
| --- | ---: | ---: | ---: | ---: |
| Version | 4.287 / 9.565 | 7.427 / 13.023 | 3.203 / 6.529 | 3446 / 2644 |
| Glob, 64 of 1,024 files | 10.329 / 18.749 | 15.475 / 23.838 | 8.106 / 15.136 | 5028 / 3960 |
| Eight literals in 1,024 files | 35.895 / 48.073 | 57.589 / 86.963 | 34.384 / 56.086 | 5020 / 3948 |
| Eight ranges in 1 MiB | 14.069 / 21.719 | 27.908 / 38.020 | 11.825 / 27.059 | 5044 / 3948 |
| Eight ranges in 8 MiB | 53.701 / 71.457 | 127.372 / 183.017 | 51.556 / 126.677 | 5044 / 3948 |

`initial.jsonl` identifies the exact binaries, source revisions and measurement environment. Rust `7742182` used Cargo release. CleverLang `7bcf437` used Clever 0.4.2 and Clang 19 -O3. Each read, listing and search had to agree with generated expected results. Both arms returned identical results including revision IDs after removing two time fields. Each version matched its own binary. No samples were excluded. Recompute from the Rust repository root with `python3 -EsB scripts/bench_ports.py --audit evidence/development/ports/initial.jsonl`.

Run `python3 -EsB scripts/check_port_safety.py PATH_TO_BINARY FRESH_JSON` to exercise independent controls on new files. Rust passed 42/42. The first CleverLang build passed 41/42 and rejected a valid read combining `--no-history` and `--state`. These controls are separate from timings. The reports keep verdicts and categories. No source or provider content is included.

The independent Rust rebuild in `rust-release.jsonl` produced the same SHA-256 as the earlier native release. Across two trials, clean builds took 325.5 and 403.2 seconds, unchanged builds took 0.38 and 0.43 seconds, and one controller edit took 286.5 and 265.5 seconds. Build samples include variable shared load. Reported times describe the specific configurations only.

## Timed builds and cache invalidation

The first CleverLang CLI with sessions, review and export at `de457e6` was built in the same private RAM-backed Linux scratch as Rust with four Make jobs. The release executable passed all 42 independent source controls. The Clever compiler generated C for the controller and the provider. Clang 19.1.7 compiled those units and the C host adapters. Every edit appends the same numbered suffix to the same controller diagnostic used in Rust. The driver exercises the binary after every build and checks the updated diagnostic and embedded checker identity outside the timing interval.

| Profile | Clean s | Unchanged s | Median edit s | Edits |
| --- | ---: | ---: | ---: | ---: |
| Rust release `7742182` repeat | 403.175 | 0.425 | 265.502 | 1 |
| CleverLang release `de457e6` | 157.191 | 0.016 | 96.076 | 1 |
| CleverLang development `de457e6` | 13.565 | 9.838 | 10.491 | 5 |
| Same development sources, Make rules from `dce9733` | 12.655 | 0.193 | 8.585 | 5 |

The original development target regenerated the entire controller for an unchanged tree. The revised target rebuilt zero generated units in that condition. The new rules examine source bytes and build settings on every invocation. An edit still regenerates the controller. The individual edit times vary substantially, including a 38.196 s sample. Do not infer a reliable edit speedup from five samples. Both release measurements include code generation and static linkage where configured, with different features, dependencies and optimization profiles. No cross-language build winner follows from these samples.

`python3 -EsB scripts/bench_clever_build.py --audit evidence/development/ports/clever-revised.jsonl` checks the second development sequence. The first sequence is `clever-dev.jsonl`. Reproduce with `--repository ../bolt-clever --revision de457e6 --profile dev --edits 5 --work PRIVATE_TMPFS --out NEW.jsonl` and repeat with `--build-revision dce9733` and a fresh output name. The overlay replaces exactly the three build-rule files listed in the report. For `clever-release.jsonl` use `--profile release --edits 1` without the overlay. Peak child RSS is the largest child estimate, separate from aggregate memory or controller runtime.

## Portable release after the first scan change

`revised.jsonl` uses the same protocol as `initial.jsonl` on the `de457e6` release, with the verified Rust executable unchanged. All 100 pairs agreed per case. This revision includes additional functionality. Comparing the two CleverLang revisions includes that change in feature set and shared machine variability.

| Work | Rust p50 / p95 ms | CleverLang p50 / p95 ms | Rust / CleverLang median peak KiB |
| --- | ---: | ---: | ---: |
| Version | 5.621 / 11.915 | 7.135 / 15.351 | 3324 / 2632 |
| Glob | 11.978 / 21.886 | 17.338 / 31.413 | 4970 / 4056 |
| Literals | 36.069 / 61.147 | 53.162 / 84.399 | 4972 / 4080 |
| 1 MiB ranges | 14.343 / 22.107 | 24.458 / 43.712 | 4968 / 4192 |
| 8 MiB ranges | 52.395 / 85.390 | 96.336 / 162.785 | 4996 / 4192 |

## CPU-specific development experiment

The `ssse3.jsonl` arm uses `de457e6` again, this time with Clang `-O3 -DNDEBUG -mssse3`. This requires SSSE3. Do not distribute this profile as generic x86-64. All 42 source controls and all 100 paired outputs per condition passed. A single release build took 122.935 s from clean, 0.016 s unchanged and 184.919 s after an edit. The edit overlapped other workloads on this shared host. Check `clever-ssse3-build.jsonl` and `clever-ssse3-controls.json` for exact inputs.

| Work | Rust p50 / p95 ms | CleverLang p50 / p95 ms | Rust / CleverLang median peak KiB |
| --- | ---: | ---: | ---: |
| Version | 4.274 / 10.534 | 6.603 / 13.436 | 3324 / 2632 |
| Glob | 10.027 / 20.392 | 16.120 / 26.877 | 4968 / 4060 |
| Literals | 34.028 / 57.272 | 48.811 / 86.021 | 4972 / 4080 |
| 1 MiB ranges | 12.795 / 21.843 | 17.564 / 30.465 | 5028 / 4140 |
| 8 MiB ranges | 50.356 / 87.714 | 60.027 / 105.083 | 5028 / 4200 |

The smaller child peak does not establish a lower whole-system memory cost. Rust led all five median timings in this batch. The lower absolute 8 MiB time compared with the earlier CleverLang build motivates an isolated dispatch experiment. The two batches were separate runs with different load.

## Independent direct-account trial

`accounts-54896cf.json` contains 33 offline CLI outcomes. Use the CleverLang source at `54896cf`. Run `make -j3 CC=clang CFLAGS=-O1 build/bh-test-provider` and then run `python3 -EsB scripts/check_port_login.py /path/to/bolt-clever/build/bh-test-provider NEW.json` from the Rust tree. The script requires Linux, Python with cryptography, nm, a PTY and a private loopback callback. The comparison executable is a test target with an anonymous socket instead of HTTPS. It does not load an external model, a real registration or an outside account. Do not install this executable.

The driver uses the same issuer, PKCE callbacks, response sequences, signed synthetic identities, two source questions, focus span and protected text assertion as `scripts/check_login.py`. It checks the explicit 4,096-token output bound before passing the other request fields to the original strict fixture. It verifies a single terminal event, unchanged source, usage including cache and reasoning subsets, and exactly one unresolved intent per ambiguous inference. Only counts and public statuses are retained. A missing single-query citation interrupted the first attempt. The fixed controller preserves the unique short line for model decisions. An attached client still opts in to receive that text. This is protocol compatibility evidence. Transport, keyring support, live entitlement and actual charges remain separate checks.

## Release comparison through a failed edit

The portable Linux releases `7742182` and `54896cf` were paired on the same host with 100 warm measurements and one warm-up per arm per case. `clever-54896cf-build.jsonl` records a 206.846 s clean build, a 0.173 s unchanged build and a 162.415 s one-line edit. The release executable was 2,249,672 bytes. The largest child RSS estimate in the clean build was 772,724 KiB. All 42 independent source controls passed.

`session-54896cf.jsonl` includes seven conditions. The attached client changes Grey to Red, learns that the required new value is missing, and changes Red to Gray. The adjacent mark remains unchanged. With an extra read, the client explicitly asks for the exact span again before its second change. The context condition includes 60 additional selected TypeScript files. The external check consumes an independently provided diff. Review and export each reopen the one-file repair from that same pair. All expected revisions, patch digests and assertion observations are reconstructed outside both tools. The test excludes agent inference, user wait and human acceptance time. These are complete process invocations on warm RAM-backed scratch, including journal work. They do not measure persistent disk latency or power-loss recovery.

| Process | Rust p50 / p95 ms | CleverLang p50 / p95 ms | Rust / CleverLang median peak KiB |
| --- | ---: | ---: | ---: |
| Repair | 18.033 / 27.280 | 12.009 / 17.735 | 5980 / 5260 |
| Repair with extra read | 18.377 / 29.934 | 12.086 / 21.069 | 5980 / 5284 |
| Repair with context | 34.219 / 53.826 | 33.677 / 45.967 | 6232 / 5820 |
| Context and extra read | 35.787 / 53.687 | 36.073 / 46.622 | 6232 / 5784 |
| External check | 12.900 / 20.451 | 11.397 / 20.096 | 5976 / 5076 |
| Reopen review | 9.293 / 15.117 | 10.977 / 15.547 | 5892 / 5280 |
| Inert export | 9.613 / 14.120 | 11.477 / 16.832 | 5712 / 5280 |

`source-54896cf.jsonl` repeats the five original read-only conditions. This is a distinct batch. Do not add medians from the two experiments.

| Work | Rust p50 / p95 ms | CleverLang p50 / p95 ms | Rust / CleverLang median peak KiB |
| --- | ---: | ---: | ---: |
| Version | 5.089 / 9.273 | 6.736 / 13.536 | 3344 / 2776 |
| Glob | 9.915 / 17.390 | 14.804 / 27.486 | 4944 / 4428 |
| Literals | 30.185 / 54.888 | 46.390 / 85.240 | 4946 / 4490 |
| 1 MiB ranges | 12.580 / 21.158 | 21.722 / 35.786 | 4944 / 4564 |
| 8 MiB ranges | 46.947 / 73.533 | 88.699 / 130.400 | 4948 / 4572 |

For offline validation, run `python3 -EsB scripts/bench_port_session.py --audit evidence/development/ports/session-54896cf.jsonl` and the equivalent `bench_ports.py` command on the source file. To rerun, use `--rust BINARY --clever BINARY --rust-revision FULL_ID --clever-revision FULL_ID --samples 100 --work PRIVATE_TMPFS --out NEW.jsonl`. Add `--storage ram` for the session driver when using tmpfs. The audit checks structure, outcomes, counters, identities and pairing. It cannot attest to the origin of a log. Single machine samples and correlated synthetic tasks do not qualify either harness for an efficiency claim across projects.

## Black-box compatibility checkpoint

The runner in `scripts/check_port_workflows.py` compiles all four existing Rust CLI integration suites once and feeds them the two native executables, one at a time. It uses the exact same tests, private directories, no provider accounts, an independent process group per case and a 30-second timeout. It retains the exit status and assertion site for failures. It excludes library unit tests, separate VM and PTY fixtures and any live services. These tests measure behavior, including CLI and private journal contracts. Per-case elapsed time includes the test runner and its fixture setup. Use the dedicated paired trials for speed.

The first recorded comparison uses Rust `7742182` release and CleverLang `1300afa` development (`make -j3 CC=clang CFLAGS=-O1 dev`, which builds the generated controller with `-O0`) on Linux x86-64. It passed the following cases.

| Build | Agent actions | Checks and recovery | Protocols | Source | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| Rust | 65/65 | 60/60 | 55/55 | 65/65 | 245/245 |
| CleverLang | 51/65 | 33/60 | 27/55 | 52/65 | 163/245 |

`workflows-1300afa.json` records all results including 82 failed CleverLang tests. A missing case, failing reference or incomplete port returns nonzero. This checkpoint exposed journal, session, provider, permission and evidence differences even where a narrow scripted case already agreed.

```sh
python3 -EsB scripts/check_port_workflows.py --rust /path/to/rust/bh \
  --rust-revision "$(git rev-parse 7742182)" --clever /path/to/clever/build/dev \
  --clever-revision "$(git -C ../bolt-clever rev-parse 1300afa)" --out workflows.json
python3 -EsB scripts/check_port_workflows.py --audit workflows.json
```

The development machine needs Python 3.11 or later, Rust 2024 edition support, the locked test dependencies present in the offline Cargo cache and a trusted checkout of the named suites. The binaries must be trusted local builds. The script records supplied commit identifiers and computed binary digests. It cannot independently prove which sources produced a supplied executable.

### Second compatibility pass

`workflows-5bbf46e.json` records the same tests with CleverLang `5bbf46e` in the development profile and the same Rust release binary. The CleverLang port passed 65/65 agent actions, 60/60 checks, 45/55 protocols and 65/65 source tests (235/245). Rust passed 245/245. Every remaining failure exercised the explicitly selected legacy CLI process with a synthetic test peer. Direct sign-in is independent of that route. This run measures compatibility. It uses different build profiles and carries no inference cost or latency claim.

### Third compatibility pass

`workflows-f2d28d9.json` passed the unchanged 245 CLI tests in both arms. The Rust release binary is still pinned at `7742182`. The CleverLang development binary is pinned at `f2d28d9`. This covers 65 actions, 60 checker cases, 55 protocol tests and 65 source tests. Ten earlier failures now pass through the separately selected, synthetic CLI route. The default continues to use direct ChatGPT. No account or live model was used. An audit of the saved result also passed.

A preceding development trial finished at 244/245 when a managed policy was withheld as potentially sensitive. The temporary directory name was discarded, so the precise input is unknown. A separate paired control demonstrated a relevant boundary in both implementations. Under a short temporary root ending in a dot, a path component made from 28 lowercase w characters, a hyphen, 10 lowercase q characters and 5 digits reached the plan. With 6 digits it matched the credential heuristic and blocked admission. With a dot at the hyphen position it reached the plan again. The private development driver now puts a dot before random suffixes. The checked-in comparison already had that separator and was unchanged, as were both filters. The conservative filter can still block legitimate paths.

This establishes compatibility with these fixtures, including lost acknowledgements and stale context, on Linux x86-64. The trial is neither a release timing comparison nor evidence of equivalent behavior on all projects, operating systems or live accounts.
