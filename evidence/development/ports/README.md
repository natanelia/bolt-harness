# Rust and CleverLang, first measured overlap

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
