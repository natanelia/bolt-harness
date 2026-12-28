# Build and validation

## During development

Fetch the locked dependencies once with `cargo fetch --locked`. Use a stable target directory across edits. The optional `quick` profile keeps debug assertions, integer overflow checks, incremental compilation and source-line information for Bolt. It skips third-party debug information. The normal `dev` and `test` profiles retain full debugger support. Pick one profile for a work session to avoid building the dependencies twice.

```sh
cargo check --locked --offline --profile quick --bin bh
cargo test --locked --offline --profile quick --bin bh guest::tests
cargo build --locked --offline --profile quick --bin bh
./target/quick/bh --version
```

If you only need compiler feedback, start with `cargo check --locked --bin bh`. On this host the default profile took 3.00 s per controller edit at the median, compared with 3.30 s in `quick`. The smaller profile used about 91 MiB less target space in that trial. Both profiles reuse artifacts with subsequent commands in the same profile. [Compare all five samples and initial build costs](../evidence/development/build/report.html).

Run a focused test for behavior. These are separate actions, so running both on every edit can add work. A filter selects tests to run after compilation. The complete unit-test executable is still built. On Windows the executable is `target\quick\bh.exe`. Set `CARGO_TARGET_DIR` only if the default location is unsuitable.

Check for a `CARGO_INCREMENTAL=0` environment override or a wrapper that recreates the target directory if even a small edit is slow. [The local trial](../evidence/development/build/README.md) measures the effect on an actual edit. [Cargo profiles](https://doc.rust-lang.org/cargo/reference/profiles.html) describe the tradeoffs. Use `--timings` on any build command and open the Cargo timing report in the target directory to locate expensive crates.

Use a release build for performance measurements and distribution. Optimization level 3, ThinLTO and one code generation unit per crate can add substantial compilation time. A quick build is unsuitable for judging agent throughput or validating release artifacts.

### Compile just the code you are changing

The `bolt-core` workspace package contains the terminal input and editor, source screening, context projection and status types. It excludes provider clients, guest launchers and agent state. A package selection lets Cargo skip compiling those dependencies for this test.

```sh
cargo test --locked --offline --profile quick -p bolt-core --lib
cargo test --locked --offline --profile quick -p bolt-core --lib editor::
cargo test --locked --offline --profile quick -p bolt-core --lib disclosure::
cargo test --locked --offline --profile quick -p bolt-core --lib projection::
```

For other controller work select `--bin bh`. For a full pass use `cargo test --locked --offline --profile quick`. The workspace runs both packages and all integration suites by default. Running just the library cannot validate controller integration or release identity. [The measured tradeoff](../evidence/development/build/README.md#test-a-smaller-production-crate) includes the subsequent full CLI build.

### Integration tests

Use the suite name followed by an optional module filter. Editing the shared helpers now recompiles four executables. A narrow edit recompiles its one owning suite. Cargo still discovers independent targets under `tests/`. For a new module in a suite, add `mod name;` in its `main.rs`.

```sh
cargo test --locked --offline --profile quick --test actions agent_cli::
cargo test --locked --offline --profile quick --test checks acceptance::
cargo test --locked --offline --profile quick --test protocols bedrock::
cargo test --locked --offline --profile quick --test source scan::
```

| Suite | Module filters |
| --- | --- |
| `actions` | `agent_cli`, `continuation`, `follow`, `guidance`, `handles`, `learn`, `timing` |
| `checks` | `acceptance`, `obligations`, `presence`, `recipe`, `recovery`, `regrade`, `removal`, `retention`, `undo`, `verify_export`, `volatile`, `witness` |
| `protocols` | `bedrock`, `codex`, `doctor`, `mcp`, `policy`, `programs`, `session`, `skills` |
| `source` | `globs`, `impact`, `pool`, `ranges`, `scan`, `workspace` |

The former `--test acceptance` selector becomes `--test checks acceptance::`, for example. Use `cargo test --locked --offline` for the full default test inventory. The [measurement](../evidence/development/build/README.md#four-integration-suites) records the speed and storage tradeoffs of this change.

### When builds are slow

- For type errors use [Cargo check](https://doc.rust-lang.org/cargo/commands/cargo-check.html). It skips final code generation for the checked target. Build scripts and procedural macros still need executable code. Some errors appear only when building or linking.
- For an unchanged build that still recompiles crates, start with `cargo build -vv` using the same profile, target, feature set and toolchain as the previous command. Check Cargo's `Dirty` lines locally. Verbose logs can contain private paths or environment details. Keep `Cargo.lock` and reuse the target directory. Avoid a routine `cargo clean`.
- For a slow edit with warm dependencies, run `cargo test --profile quick --bin bh --timings` with the appropriate filter. Compare the time on the local target with the time on dependencies. Check whether the compiler is already using a fast linker before adding flags. The Linux x86-64 test host already used LLD 23.1.5. [Changing the backend](../evidence/development/build/README.md#does-a-different-rust-backend-help) gave little improvement for the measured edit.
- On a disposable CI runner, a compiler cache such as [sccache](https://github.com/mozilla/sccache/blob/main/docs/Rust.md) can help repeated dependency builds. It has limits on incremental Rust builds and linking. Scope any shared cache to trusted inputs. Bolt configures no compiler wrapper or remote cache.

## Build the CLI locally

Use a trusted copy of this source, a native Rust toolchain with Cargo (Rust 1.91 or later), Python 3.11 or later for the validation scripts, a C toolchain for the `ring` dependency and a native linker. Run from the repository root. The Linux x86-64 evidence used Rust 1.100.1. Cargo may need access to its registry for the initial fetch.

```sh
cargo fetch --locked
cargo build --release --locked --offline
./target/release/bh doctor
python3 scripts/check_host.py ./target/release/bh
```

The default build includes the source and journal improvements and uses a full Linux boot for project checks. To match the alpha.9 preview guest, build with `cargo build --release --locked --offline --features checkpoint`. Use `bh doctor --json` to check the compiled profile and image. The [earlier measurements](../evidence/alpha6/RESULTS.md) cover alpha.6. See [LLVM IR](LLVM.md) to emit, index and verify the compiler output.

For a Windows PowerShell session with an installed Rust toolchain and C++ build tools, use the native executable name.

```powershell
cargo fetch --locked
cargo build --release --locked --offline
.\target\release\bh.exe doctor
py -3 scripts/check_host.py .\target\release\bh.exe
```

If you downloaded the all-platform archive, select the executable directly, for example `python3 scripts/check_host.py bin/macos-universal/bh` or `py -3 scripts/check_host.py bin\windows-x86_64\bh.exe`. Add `--build BUILD.json` when using a [verified package](NATIVE_VALIDATION.md). If an archive tool dropped Unix mode bits, inspect the executable's checksum and then use `chmod u+x` on the intended trusted file.

The self-test uses a temporary directory, a synthetic TypeScript file with CRLF line endings, a private child task, and a text contract. It checks refusal of redirected browser and manual login, a grouped search, skill and extension selection, a nested Code Mode lookup, denial without a grant, a one-decision focused repair, an investigation, a negative result, continuation, review, export, independent verification, source preservation, denied traversal and stale input. It requires no provider login, network or Docker. `--out report.json` writes a new report. A successful self-test does not validate the operating system's sandbox, account access, package signing or production workload.

## Automated checks

```sh
cargo fmt --all -- --check
cargo clippy --locked --offline --all-targets --all-features -- -D warnings
cargo test --locked --offline
cargo test --locked --offline --features checkpoint
```

To inspect the saved evidence without running any project or model, use `python3 scripts/check_evidence.py`. It verifies the recorded exports, candidate and check identities, status of the interrupted task, and citation bytes. This is a consistency check on bundled files. It does not authenticate the author.

From the full alpha.9 source or CLI package on Linux with Python 3.11+, run `python3 -EsB scripts/check_release9.py` for the [combined evidence audit](../evidence/alpha9/RESULTS.md#offline-audit). Add `--binary PATH` to check the Linux x86-64 executable. Run `python3 -EsB scripts/check_alpha9.py` for a smaller check of the [build and smoke records](../evidence/alpha9/platforms/README.md), extension previews and grouped search cases. Use `./compare.sh --recorded`, `python3 -EsB scripts/report_files9.py` and `python3 -EsB scripts/report_prompt9.py` to replay the CLI, file and launch studies offline. See [website checks](WEBSITE.md) for chart verification and [archive verification](../evidence/alpha9/platforms/README.md#recheck-the-delivered-bytes) for the actual executables and LLVM modules.

To verify the [alpha.8 observations](../evidence/alpha8/RESULTS.md) on Linux with Python 3.11 or later, run `python3 -EsB scripts/check_alpha8.py`. The command uses the recorded observations and makes no requests. Add `--binary PATH` with the original alpha.8 Linux x86-64 executable to verify its identity. Add `--capture DIRECTORY` when you have the full original build capture. The audit compares evidence identities, reads all timed trials and recomputes the chart data, including rejected results. The separate 14-hour retention exercise is optional. Request it with `--require-soak` only with the supplemental evidence installed.

To check the [alpha.7 records](../evidence/alpha7/RESULTS.md), use Python 3.11+ on Linux. Run `python3 -EsB scripts/check_alpha7.py` from the root of a complete source or CLI package. Add `--binary /path/to/alpha7/bh` only when checking the archived alpha.7 Linux x86-64 executable. This verifies its size and SHA-256 without running it. The audit compares the captured builds, platform and guest evidence, terminal receipts, formal results, CLI trials and chart data. A matching aggregate includes deliberately rejected edits and a failed TypeScript run under load. Inspect the fields for the actual outcomes.

To validate the alpha.6 file benchmark and release records, run `python3 scripts/check_alpha6.py`. Run `python3 -m unittest discover -s scripts` for the corresponding negative controls and earlier regression tests. These commands work without a model or a guest.

The historical [paired trial audit](../scripts/check_performance.py) and its negative controls use only the bundled evidence. Run `python3 scripts/check_performance.py` and `python3 scripts/test_performance.py`. The second command damages copies in memory to check whether the audit rejects lost trials, stale identities, skipped cases and misreported timings.

### Test direct ChatGPT sign-in

The ordinary Rust suite covers the default direct provider, the optional legacy CLI adapter and the offline session protocol. The [formal models](../formal/README.md) check the sign-in and refresh rules independently.

On Linux, the sign-in fixtures need Python 3.11+, the `cryptography` package, a local loopback listener and a pseudo-terminal. They never require Codex, a real account, an API key or a model. The release binary exercises the local guardrails. A separate unit-test executable supports the synthetic issuer and Responses peer. Build both from identical sources with the same checkpoint setting. The test-only override is compiled out of the shipped CLI.

```sh
cargo build --locked --offline --release --features checkpoint
unit=$(cargo test --locked --offline --features checkpoint --bin bh \
  --config 'profile.test.package.ring.opt-level=3' --no-run --message-format=json |
  python3 -c 'import json,sys; print(next(m["executable"] for m in map(json.loads,sys.stdin) if m.get("executable")))')
python3 -EsB scripts/check_login.py ./target/release/bh --unit "$unit" --out login.json
python3 -EsB scripts/check_principal.py --unit "$unit" --out principal.json
python3 -EsB scripts/check_cache_chat.py --unit "$unit"
python3 -EsB scripts/bench_login.py ./target/release/bh --out login-timing.jsonl
python3 -EsB scripts/check_standalone.py ./target/release/bh --out standalone.json
```

The fixtures use a temporary home and empty executable search path. They test real PKCE exchanges with a locally generated issuer, signature and nonce failures, profile integrity, consent, two simultaneous refresh clients, ambiguous renewal, revocation, account changes and cancellation. A synthetic response drives the production action decoder, approval checks, private edits, checker and journal. The release binary independently reviews the saved repair. The fixture cannot validate OpenAI availability, account eligibility, real TLS service compatibility or subscription billing.

Omit `--unit` for a short, release-only check. The second command times local signed-out status. Optionally pass `--compare-codex /absolute/path/to/codex` to measure the native CLI status command against separate disposable profiles in balanced order. Pass `--previous /absolute/path/to/alpha5/bh` to also check the earlier repair order against the same missing account. This control uses a signed-out CLI fixture for the older binary and starts the matching offline guest twice.

The last command requires `/usr/bin/strace` and permission to trace child processes. It checks nine signed-out command paths with an empty executable directory. Each must show exactly one `execve` and no network calls. The test uses a disposable home. It does not trace any signed-in processes.

To count the model requests for two small investigations, replay fixed decisions on the temporary peer. The answers, source spans and budgets must agree within each pair. This records the UTF-8 request body sizes, excluding headers, transport and replies. It needs no guest.

```sh
python3 -EsB scripts/check_direct_repair.py ./target/release/bh --unit "$unit" --reads --out decisions
```

With a [working Linux guest profile](RUNNER.md), run a synthetic provider through a full stale-link repair. Its first decision deletes every link. The checker must catch the loss of a valid neighbor before the peer can propose a second edit against the new revision. The release executable reviews and exports the resulting patch after sign-out. This uses three offline guest runs.

```sh
python3 -EsB scripts/check_direct_repair.py ./target/release/bh --unit "$unit" --out direct
```

With the packaged image installed, run the other ignored integration test separately.

```sh
cargo test --locked --offline --features checkpoint --bin bh -- --ignored --nocapture guest::profile::multi_file_profiles
```

For the default guest omit `--features checkpoint`. This starts three offline VMs to check local imports. Use a quiet host. Concurrent compiler or emulation workloads can consume the time needed for a guest to finish. Preserve failed runs and classify timeouts separately from failed assertions.

To exercise the preview's input parser independently on Linux, use a fresh output path. Its fixtures include oversized records, malformed paths, unsupported metadata and a simulated write failure.

```sh
cc -std=c11 -O1 -g -fno-omit-frame-pointer -Wall -Wextra -Werror \
  -fsanitize=address,undefined -fno-sanitize-recover=all tests/archive.c -o archive-test
./archive-test
python3 scripts/check_checkpoint.py ./target/release/bh --out guest-probes.json
```

Only the last command needs the matching execution profile. It runs six offline VMs on synthetic inputs. The negative controls require a broken neighbor to fail and an unexpected baseline to stop the task. It also compares two random samples without writing their bytes to the report. These checks do not certify isolation or random number quality.

To reproduce the stale-link comparison, run the following against an installed preview from a trusted source directory. It performs nine isolated guest checks and one revision conflict. The report directory must be new. The interactive agent trace is a separate observation.

```sh
python3 scripts/check_lanes.py ./target/release/bh --out lanes
```

### Measure a local turn

For a short read-only comparison with the official Codex app-server, see [the quick comparison](FILE_TOOLS.md). The default is three measured cycles with one shared, disposable file client. It starts no guest or inference. Use the separate text-repair driver below for the larger trial.

```sh
python3 scripts/measure_cli.py ./target/release/bh --pairs 100 --out cli-runs.jsonl
```

This uses two prewritten client sequences on a synthetic exact-text task. Each pair receives the same first failed edit. One client inspects the target again and the other uses the fresh handle supplied with the failed check. The harness must deliver the same revision with all checks present in both runs. The script randomizes order, records one warm-up pair and saves the time from process start through exit, controller samples and the ambient host profile. Inputs are already available. It measures no model inference, user reading time or VM startup.

## Build a local execution profile

The optional operator build uses rootless Docker with BuildKit on Linux x86-64. Review the [build script](../scripts/build-linux.sh), [image recipe](../guest/Dockerfile) and guest drivers first. This setup step downloads the specified upstream Linux and language packages. It runs outside the harness and is separate from the offline task path. An optional `CODEX_PROXY_CERT` points to a trusted build-time CA file. No provider credentials are needed.

```sh
sh scripts/build-linux.sh
./target/release/bh doctor --live
```

For a separate local checkpoint build use `sh scripts/build-linux.sh --checkpoint`. That build boots two input-free VMs with networking disabled. It saves a distinct state for Python and for Node. Its image ID can change on every build. To test that image include `--features checkpoint` in the test compilation too.

The script embeds the locally built image ID in that Rust build. For the ignored integration test against the same locally built image, set the printed image ID for the test compilation.

```sh
BOLT_TRUSTED_GUEST="sha256:FULL_IMAGE_DIGEST" \
  cargo test --locked --offline --bin bh -- --ignored --nocapture guest::profile::multi_file_profiles
```

A different image or controller changes the checker ID. Old receipts remain historical. Do not silently change the guest underneath a checked task.

## Reproduce the cross-build

A Git checkout is required by the build and packaging scripts. The source zip can be built directly with Cargo. For a new release, freeze reviewed inputs in a local Git commit. Install the Rust standard libraries for all six targets, cargo-zigbuild 0.25.1 and Zig 0.14.1. The [original release](../evidence/platforms/builds.jsonl) and [alpha.9 checkpoint preview](../evidence/alpha9/platforms/builds.jsonl) have separate build records with targets, tools, lengths, digests and structural checks.

```sh
rustup target add x86_64-unknown-linux-musl aarch64-unknown-linux-musl \
  x86_64-apple-darwin aarch64-apple-darwin \
  x86_64-pc-windows-gnu aarch64-pc-windows-gnullvm
cargo fetch --locked
python3 scripts/build_matrix.py --out /absolute/new-capture
```

The [alpha.9 capture](../evidence/alpha9/platforms/README.md) includes 589 LLVM modules across six targets. Linux x86-64 ran natively, Linux ARM64 under QEMU and the two Windows builds under Wine with additional emulation for ARM64. The macOS slices received structural checks only. Native validation on those five targets remains open.

For the preview, add `--checkpoint` to both `build_matrix.py` and `package.py`. A new preview capture needs its own directory. For version `5.0.0-alpha.N`, store the reviewed preview reports under `evidence/alphaN/platforms/`. The packager reads the version from the frozen Cargo manifest and checks every executable against that release's records. Add `--llvm-ir` to `build_matrix.py` for [verified LLVM output](LLVM.md). The archive names include `-preview`.

The process reads tracked build inputs directly from the named Git revision into a fresh directory, clears any guest image override and runs Cargo offline. Keep `build.rs` with Cargo.toml and the lockfile. It binds the trusted source bytes at compile time. When adding a controller source file, include its name in the sorted list. The packager independently enumerates the tracked source set and checks that all binaries contain its identity. Select one lane with `--target linux-x86_64`, for example. The platform metadata check parses Linux ELF headers, Windows PE imports and macOS Mach-O slices, load commands and ARM64 ad-hoc page digests. The universal archive combines both unmodified macOS slices on 16 KiB boundaries.

Linux release builds use [an ELF linker script](../src/provider/pages.ld) to group functions by use. The plain terminal, argument parser and first source preview each have a section after the provider, decoder, checker and task code. The loader can leave unused pages out of memory. These hints use Rust symbol components. Recheck placement, PSS and latency after compiler, crate or feature changes. The first executable section aligns to the linker's maximum page size for the target. A fixed 4 KiB alignment let the end of a read-only segment share a 64 KiB virtual page with code on Linux ARM64. Packaging rejected that build. This is a placement hint. It grants no rights and does not guarantee which pages a command will fault in. The [packaging checks](../scripts/package.py) require complete static load segments with separate code and data permissions, a file-backed entry point and a non-executable stack. The checks compare virtual pages at 4 KiB on x86-64 and 64 KiB on ARM64. Native execution tests remain necessary on each host.

The macOS cross-build used Zig's bundled definitions and an import description generated from three public Keychain function names in `build.rs`. The system Security framework provides the implementation. A native build uses the installed SDK. It emitted a missing-SDK warning. Test natively with the Apple toolchain before distributing or signing. The Windows artifacts use the GNU and GNU LLVM targets. Wine smoke tests cannot verify a real Windows console, ACLs, native authentication or system integration.

## Package verified builds

`scripts/smoke.sh` is the portable protocol test used inside a fresh directory with a `bh` shell function bound to the exact target executable. `scripts/compat.py` uses the three specific local offline test images recorded in the reports. The carriers are development fixtures and are separate from the product guest. Their IDs are host-local and are not published or fetched by these scripts. Use the native Python self-test on a new machine.

Run `python3 -EsB scripts/compat.py linux-x86_64 CAPTURE --out linux-x86_64.txt` on a native x86-64 Linux host. This runs a private copy of the inspected binary under an empty temporary home with a limited path and no provider environment. For the other three offline test profiles, substitute `linux-arm64`, `windows-x86_64` or `windows-arm64` and use a separate report file for each. From alpha.7 onward, each report binds the exact executable and smoke script. The tests include a two-decision repair from a literal group, an independent model-free recheck and reading back the exported inverse.

The packaging script checks current tracked sources against the frozen capture, validates executable metadata, matches each runtime smoke report against the binary digest and includes toolchain and dependency notices. For a standard build it expects the corresponding `builds.jsonl` and `<platform>.txt` reports under `evidence/platforms` in the committed source. Use a fresh destination. The optional guest input is the gzip-compressed output of saving the exact untagged image ID using `docker image save`.

```sh
python3 scripts/package.py --capture /absolute/new-capture \
  --zig /absolute/zig-distribution --out /absolute/new-dist \
  --guest /absolute/bolt-guest.tar.gz
```

`BUILD.json` records the checker ID, source identity and exact source and build revisions. The resulting ZIP and TAR archives use a fixed timestamp derived from the source commit. Every member is read back and compared. The separate guest archive is checked against the compiled image ID and all uncompressed layer digests. `SHA256SUMS` is an integrity list. It is not a publisher signature.

### Historical alpha.6 inputs

`scripts/check_alpha6.py` audits older samples using `evidence/alpha6/inputs.json.gz`. This pinned data holds the controller input blobs from `7e7893ca3a0dfac1b4a05c26e59c2bd87fe58e01` and the sign-in test and fixture from `dec68b8a3f4639ccab0d78600ce86c99d6346672`. The offline audit reads those bytes without executing them. Measurements apply only to the binary and harness identified by the corresponding report. For a working source build, `python3 scripts/test_inputs.py` independently checks the sorted checker inputs, including the pinned guest probe.

## Compare a Rust repair and its paired export

Use two pinned, trusted Linux release binaries. Both receive exactly the same scripted inspection and edit requests. Fresh synthetic worktrees exercise a short file, longer code, repeated lines, blank lines, a CRLF file without its final newline and two widely separated edits. The benchmark checks generated forward and inverse bytes, both revisions, three assertions, execution counts and the unmodified working tree. An invalid pair makes the comparison fail.

```sh
python3 -EsB scripts/bench_patch.py --control "$BEFORE" --trial "$AFTER" \
  --control-revision "$OLD_COMMIT" --trial-revision "$NEW_COMMIT" \
  --samples 100 --work "$PRIVATE_TMPFS" --storage ram --out pairs.jsonl
python3 -EsB scripts/bench_patch.py --audit pairs.jsonl
```

Use full commit IDs. The driver logs the supplied IDs and hashes the binaries. Pair order alternates per condition after a warm-up. The combined time is the sum of the two serial commands for that sample. It excludes fixture creation, the driver's validation, model inference and developer time. Peak RSS is the larger of the two process high-water marks. The driver builds its small `wait4` wrapper using g++.
