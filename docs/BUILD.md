# Build and validation

Already have a download? Follow the [installation guide](NATIVE_VALIDATION.md) to check the archive and open a chat. To compile NymCode on your computer, [build the CLI locally](#build-the-cli-locally). To reproduce the unsigned 5.0.0-alpha.14 preview, follow the [cross-build](#reproduce-the-cross-build), [packaging](#package-verified-builds) and [release checks](../evidence/alpha14/README.md).

## During development

Fetch the locked dependencies once with `cargo fetch --locked`. Use a stable target directory across edits. The optional `quick` profile keeps debug assertions, integer overflow checks, incremental compilation and source-line information for NymCode. It skips third-party debug information. The normal `dev` and `test` profiles retain full debugger support. Pick one profile for a work session to avoid building the dependencies twice.

```sh
cargo check --locked --offline --profile quick --bin nymcode
cargo test --locked --offline --profile quick --bin nymcode guest::tests
cargo build --locked --offline --profile quick --bin nymcode
./target/quick/nymcode --version
```

If you only need compiler feedback, start with `cargo check --locked --bin nymcode`. On this host the default profile took 3.00 s per controller edit at the median, compared with 3.30 s in `quick`. The smaller profile used about 91 MiB less target space in that trial. Both profiles reuse artifacts with subsequent commands in the same profile. [Compare all five samples and initial build costs](../evidence/development/build/report.html).

Run a focused test for behavior. These are separate actions, so running both on every edit can add work. A filter selects tests to run after compilation. The complete unit-test executable is still built. On Windows the executable is `target\quick\nymcode.exe`. Set `CARGO_TARGET_DIR` only if the default location is unsuitable.

Check for a `CARGO_INCREMENTAL=0` environment override or a wrapper that recreates the target directory if even a small edit is slow. [The local trial](../evidence/development/build/README.md) measures the effect on an actual edit. [Cargo profiles](https://doc.rust-lang.org/cargo/reference/profiles.html) describe the tradeoffs. Use `--timings` on any build command and open the Cargo timing report in the target directory to locate expensive crates.

Use a release build for performance measurements and distribution. Optimization level 3, ThinLTO and one code generation unit per crate can add substantial compilation time. A quick build is unsuitable for judging agent throughput or validating release artifacts.

### Compile just the code you are changing

The `nymcode-core` workspace package contains the terminal input and editor, source screening, context projection and status types. It excludes provider clients, guest launchers and agent state. A package selection lets Cargo skip compiling those dependencies for this test.

```sh
cargo test --locked --offline --profile quick -p nymcode-core --lib
cargo test --locked --offline --profile quick -p nymcode-core --lib editor::
cargo test --locked --offline --profile quick -p nymcode-core --lib disclosure::
cargo test --locked --offline --profile quick -p nymcode-core --lib projection::
```

For other controller work select `--bin nymcode`. For a full pass use `cargo test --locked --offline --profile quick`. The workspace runs both packages and all integration suites by default. Running just the library cannot validate controller integration or release identity. [The measured tradeoff](../evidence/development/build/README.md#test-a-smaller-production-crate) includes the subsequent full CLI build.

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
- For a slow edit with warm dependencies, run `cargo test --profile quick --bin nymcode --timings` with the appropriate filter. Compare the time on the local target with the time on dependencies. Check whether the compiler is already using a fast linker before adding flags. The Linux x86-64 test host already used LLD 23.1.5. [Changing the backend](../evidence/development/build/README.md#does-a-different-rust-backend-help) gave little improvement for the measured edit.
- On a disposable CI runner, a compiler cache such as [sccache](https://github.com/mozilla/sccache/blob/main/docs/Rust.md) can help repeated dependency builds. It has limits on incremental Rust builds and linking. Scope any shared cache to trusted inputs. NymCode configures no compiler wrapper or remote cache.

## Build the CLI locally

Use a trusted copy of this source, a native Rust toolchain with Cargo (Rust 1.91 or later), Python 3.11 or later for the validation scripts, a C toolchain for the `ring` dependency and a native linker. Run from the repository root. The alpha.14 release checks pin Rust 1.100.1. Cargo may need access to its registry for the initial fetch.

```sh
cargo fetch --locked
cargo build --release --locked --offline
./target/release/nymcode doctor
python3 scripts/check_host.py ./target/release/nymcode
```

The default Cargo build boots a fresh Linux VM for each isolated check. To use the same guest profile as the alpha.14 preview, run `cargo build --release --locked --offline --features checkpoint`. Keep `NYMCODE_TRUSTED_GUEST` unset for the distributed profile. Use `./target/release/nymcode doctor --json` to see the compiled image and profile. Neither build installs the [separate guest](RUNNER.md#install-the-separate-guest). Only native Linux x86-64 supports isolated project checks in this preview.

Type `./target/release/nymcode` in a terminal for the [interactive chat](TERMINAL_GOALS.md). From a project folder, use the absolute path to your built executable.

For Windows PowerShell with Rust and C++ build tools installed, use the native executable name. Add `--features checkpoint` to the build command for the preview configuration.

```powershell
cargo fetch --locked
cargo build --release --locked --offline
.\target\release\nymcode.exe doctor
py -3 scripts/check_host.py .\target\release\nymcode.exe
```

If you downloaded the combined `-all.zip`, compare the full SHA-256 digest with an independently trusted `SHA256SUMS` before extracting the ZIP to a fresh directory. Use the matching executable from the archive root, for example `python3 -ISB scripts/check_host.py bin/macos-universal/nymcode --build BUILD.json` or `py -3 -ISB scripts/check_host.py bin\windows-x86_64\nymcode.exe --build BUILD.json`. If extraction dropped Unix mode bits, check the executable’s digest and use `chmod u+x` on that trusted file only. Respect platform trust checks.

The self-test uses a temporary directory, a synthetic TypeScript file with CRLF line endings, a private child task, and a text contract. It checks refusal of redirected browser and manual login, a grouped search, skill and extension selection, a nested Code Mode lookup, denial without a grant, a one-decision focused repair, an investigation, a negative result, continuation, review, export, independent verification, source preservation, denied traversal and stale input. It requires no provider login, network or Docker. `--out report.json` writes a new report. A successful self-test does not validate the operating system's sandbox, account access, package signing or production workload.

## Automated checks

```sh
cargo fmt --all -- --check
cargo clippy --workspace --locked --offline --all-targets --all-features -- -D warnings
cargo test --workspace --locked --offline
cargo test --workspace --locked --offline --features checkpoint
```

On Linux, check cross-folder permissions and draft continuity with the real terminal and a synthetic local model. Add `--guest` to test script exits and file visibility with the [offline runner](RUNNER.md). These tests use synthetic files in a private temporary directory and make no provider calls.

```sh
python3 -EsB scripts/check_sandbox.py target/debug/nymcode
python3 -EsB scripts/check_sandbox.py target/debug/nymcode --guest
```

The default Rust test run leaves out eight cases requiring a specific environment. Exercise the [two large journal cases](LARGE_JOURNAL.md#reproduce), [synthetic ChatGPT broker](#test-direct-chatgpt-sign-in), [two guest cases](#test-the-checkpoint-guest), sandbox disclosure barrier and two Bedrock loopback cases separately. Use a disposable environment without provider credentials. Only the test executable accepts the local peers. Set `UNIT` to the test executable printed by the first command and `NYMCODE` to the corresponding application binary.

```sh
cargo test --locked --offline --features checkpoint --bin nymcode --no-run
"$UNIT" provider::bedrock::tests::converse_and_replay --ignored --exact
python3 -EsB scripts/check_bedrock_login.py "$NYMCODE" --fixture "$UNIT"
python3 -EsB scripts/check_chat_login.py "$NYMCODE"
python3 -EsB scripts/check_sandbox_sync.py "$UNIT"
```

For an independent Bedrock comparison, use a trusted, local Node.js installation and an absolute path to a separate `node_modules` directory. The release check used `@aws-sdk/credential-provider-ini` 3.974.2, `@smithy/core` 3.43.3 and `@smithy/signature-v4` 5.7.6. The optional driver reads synthetic credentials in a temporary home and signs each of four captured requests locally. The CLI and the default tests have no JavaScript SDK dependency.

```sh
python3 -EsB scripts/check_bedrock_login.py "$NYMCODE" --fixture "$UNIT" --sdk-modules "$MODULES"
```

For alpha.14, use Python 3.11+ on Linux and a trusted source tree with the matching release records. The following audit checks the build records, six target manifests and four smoke transcripts without launching NymCode. To check downloads, add the exact arguments for [archive and LLVM checks](../evidence/alpha14/README.md). A successful audit covers the selected inputs only. Native platform testing, signing, a 48-hour soak, real task trials and the other [production gates](PRD.md#11-release-criteria-and-build-order) are separate.

```sh
python3 -EsB scripts/check_release14.py --records evidence/alpha14
```

### Earlier evidence

Use the [alpha.11 reader](RELEASE11_CHECKS.md) and [alpha.10 reader](RELEASE10_CHECKS.md) for previous distributions.

To inspect the saved evidence without running any project or model, use `python3 scripts/check_evidence.py`. It verifies the recorded exports, candidate and check identities, status of the interrupted task, and citation bytes. This is a consistency check on bundled files. It does not authenticate the author.

From the full alpha.9 source or CLI package on Linux with Python 3.11+, run `python3 -EsB scripts/check_release9.py` for the [combined evidence audit](../evidence/alpha9/RESULTS.md#offline-audit). Add `--binary PATH` to check the Linux x86-64 executable. Run `python3 -EsB scripts/check_alpha9.py` for a smaller check of the [build and smoke records](../evidence/alpha9/platforms/README.md), extension previews and grouped search cases. Use `./compare.sh --recorded`, `python3 -EsB scripts/report_files9.py` and `python3 -EsB scripts/report_prompt9.py` to replay the CLI, file and launch studies offline. See [website checks](WEBSITE.md) for chart verification and [archive verification](../evidence/alpha9/platforms/README.md#recheck-the-delivered-bytes) for the actual executables and LLVM modules.

To verify the [alpha.8 observations](../evidence/alpha8/RESULTS.md) on Linux with Python 3.11 or later, run `python3 -EsB scripts/check_alpha8.py`. The command uses the recorded observations and makes no requests. Add `--binary PATH` with the original alpha.8 Linux x86-64 executable to verify its identity. Add `--capture DIRECTORY` when you have the full original build capture. The audit compares evidence identities, reads all timed trials and recomputes the chart data, including rejected results. The separate 14-hour retention exercise is optional. Request it with `--require-soak` only with the supplemental evidence installed.

To check the [alpha.7 records](../evidence/alpha7/RESULTS.md), use Python 3.11+ on Linux. Run `python3 -EsB scripts/check_alpha7.py` from the root of a complete source or CLI package. Add `--binary /path/to/alpha7/nymcode` only when checking the archived alpha.7 Linux x86-64 executable. This verifies its size and SHA-256 without running it. The audit compares the captured builds, platform and guest evidence, terminal receipts, formal results, CLI trials and chart data. A matching aggregate includes deliberately rejected edits and a failed TypeScript run under load. Inspect the fields for the actual outcomes.

To validate the alpha.6 file benchmark and release records, run `python3 scripts/check_alpha6.py`. Run `python3 -m unittest discover -s scripts` for the corresponding negative controls and earlier regression tests. These commands work without a model or a guest.

The historical [paired trial audit](../scripts/check_performance.py) and its negative controls use only the bundled evidence. Run `python3 scripts/check_performance.py` and `python3 scripts/test_performance.py`. The second command damages copies in memory to check whether the audit rejects lost trials, stale identities, skipped cases and misreported timings.

### Test direct ChatGPT sign-in

The ordinary Rust suite covers the default direct provider, the optional legacy CLI adapter and the offline session protocol. The [formal models](../formal/README.md) check the sign-in and refresh rules independently.

On Linux, the sign-in fixtures need Python 3.11+, the `cryptography` package, a local loopback listener and a pseudo-terminal. They never require Codex, a real account, an API key or a model. The release binary exercises the local guardrails. A separate unit-test executable supports the synthetic issuer and Responses peer. Build both from identical sources with the same checkpoint setting. The test-only override is compiled out of the shipped CLI.

```sh
cargo build --locked --offline --release --features checkpoint
unit=$(cargo test --locked --offline --features checkpoint --bin nymcode \
  --config 'profile.test.package.ring.opt-level=3' --no-run --message-format=json |
  python3 -c 'import json,sys; print(next(m["executable"] for m in map(json.loads,sys.stdin) if m.get("executable")))')
python3 -EsB scripts/check_login.py ./target/release/nymcode --unit "$unit" --out login.json
python3 -EsB scripts/check_principal.py --unit "$unit" --out principal.json
python3 -EsB scripts/check_cache_chat.py --unit "$unit"
python3 -EsB scripts/bench_login.py ./target/release/nymcode --out login-timing.jsonl
python3 -EsB scripts/check_standalone.py ./target/release/nymcode --out standalone.json
```

The fixtures use a temporary home and empty executable search path. They test real PKCE exchanges with a locally generated issuer, signature and nonce failures, profile integrity, consent, two simultaneous refresh clients, ambiguous renewal, revocation, account changes and cancellation. A synthetic response drives the production action decoder, approval checks, private edits, checker and journal. The release binary independently reviews the saved repair. The fixture cannot validate OpenAI availability, account eligibility, real TLS service compatibility or subscription billing.

For a short release-only check, run just `check_login.py` without `--unit`. The separate `bench_login.py` script times local signed-out status. Optionally pass `--compare-codex /absolute/path/to/codex` to measure the native CLI status command against separate disposable profiles in balanced order. Pass `--previous /absolute/path/to/alpha5/nymcode` to also check the earlier repair order against the same missing account. This control uses a signed-out CLI fixture for the older binary and starts the matching offline guest twice.

The last command requires `/usr/bin/strace` and permission to trace child processes. It checks eleven signed-out command paths with an empty executable directory, including missing Bedrock consent and an unavailable AWS profile. Each must show exactly one `execve` and no network calls. The test uses a disposable home. It does not trace any signed-in processes.

To count the model requests for two small investigations, replay fixed decisions on the temporary peer. The answers, source spans and budgets must agree within each pair. This records the UTF-8 request body sizes, excluding headers, transport and replies. It needs no guest.

```sh
python3 -EsB scripts/check_direct_repair.py ./target/release/nymcode --unit "$unit" --reads --out decisions
```

With a [working Linux guest profile](RUNNER.md), run a synthetic provider through a full stale-link repair. Its first decision deletes every link. The checker must catch the loss of a valid neighbor before the peer can propose a second edit against the new revision. The release executable reviews and exports the resulting patch after sign-out. This uses three offline guest runs.

```sh
python3 -EsB scripts/check_direct_repair.py ./target/release/nymcode --unit "$unit" --out direct
```

### Test the checkpoint guest

On native Linux x86-64 with the [matching offline guest](RUNNER.md#install-the-separate-guest), run the two guest tests serially on a quiet machine.

```sh
cargo test --locked --offline --features checkpoint --bin nymcode guest::profile:: \
  -- --ignored --nocapture --test-threads=1
```

One case checks local imports in three offline VMs. The other checks stopped launcher cleanup and engine identity. Omit `--features checkpoint` when testing the default guest. Concurrent builds and emulation can consume the guest’s time budget. Keep timeout results separate from assertion failures.

To exercise the preview's input parser independently on Linux, use a fresh output path. Its fixtures include oversized records, malformed paths, unsupported metadata and a simulated write failure.

```sh
cc -std=c11 -O1 -g -fno-omit-frame-pointer -Wall -Wextra -Werror \
  -fsanitize=address,undefined -fno-sanitize-recover=all tests/archive.c -o archive-test
./archive-test
python3 scripts/check_checkpoint.py ./target/release/nymcode --out guest-probes.json
```

Only the last command needs the matching execution profile. It runs six offline VMs on synthetic inputs. The negative controls require a broken neighbor to fail and an unexpected baseline to stop the task. It also compares two random samples without writing their bytes to the report. These checks do not certify isolation or random number quality.

To reproduce the stale-link comparison, run the following against an installed preview from a trusted source directory. It performs nine isolated guest checks and one revision conflict. The report directory must be new. The interactive agent trace is a separate observation.

```sh
python3 scripts/check_lanes.py ./target/release/nymcode --out lanes
```

### Measure a local turn

For a short read-only comparison with the official Codex app-server, see [the quick comparison](FILE_TOOLS.md). The default is three measured cycles with one shared, disposable file client. It starts no guest or inference. Use the separate text-repair driver below for the larger trial.

```sh
python3 scripts/measure_cli.py ./target/release/nymcode --pairs 100 --out cli-runs.jsonl
```

This uses two prewritten client sequences on a synthetic exact-text task. Each pair receives the same first failed edit. One client inspects the target again and the other uses the fresh handle supplied with the failed check. The harness must deliver the same revision with all checks present in both runs. The script randomizes order, records one warm-up pair and saves the time from process start through exit, controller samples and the ambient host profile. Inputs are already available. It measures no model inference, user reading time or VM startup.

## Build a local execution profile

The optional operator build uses rootless Docker with BuildKit on Linux x86-64. Review the [build script](../scripts/build-linux.sh), [image recipe](../guest/Dockerfile) and guest drivers first. This setup step downloads the specified upstream Linux and language packages. It runs outside the harness and is separate from the offline task path. An optional `CODEX_PROXY_CERT` points to a trusted build-time CA file. No provider credentials are needed.

```sh
sh scripts/build-linux.sh
./target/release/nymcode doctor --live
```

For a separate local checkpoint build use `sh scripts/build-linux.sh --checkpoint`. That build boots two input-free VMs with networking disabled. It saves a distinct state for Python and for Node. Its image ID can change on every build. To test that image include `--features checkpoint` in the test compilation too.

The script embeds the locally built image ID in that Rust build. For a guest integration test against the same locally built image, set the printed image ID for the test compilation.

```sh
NYMCODE_TRUSTED_GUEST="sha256:FULL_IMAGE_DIGEST" \
  cargo test --locked --offline --bin nymcode -- --ignored --nocapture guest::profile::multi_file_profiles
```

A different image or controller changes the checker ID. Old receipts remain historical. Do not silently change the guest underneath a checked task.

## Reproduce the cross-build

A source ZIP can be built with Cargo. The preview matrix and packaging scripts need a Git checkout. Run the following on Linux x86-64 from a clean checkout of your reviewed build commit. Do not carry over profile overrides from development benchmarks. Keep output directories outside the project. These steps describe a new capture. To check an existing release, use its [recorded evidence](../evidence/alpha14/README.md) unchanged.

The alpha.14 verifier pins Rust and Cargo 1.100.1, LLVM 23.1.5, cargo-zigbuild 0.25.1 and Zig 0.14.1. Install the Rust toolchain with its shared LLVM library and license files. Put `cargo-zigbuild` and `zig` on `PATH`. Set `ZIG_DIR` to the absolute Zig distribution directory containing `LICENSE` and `lib/`. Fetch the target libraries and dependencies once, then use an offline build.

```sh
rustup target add x86_64-unknown-linux-musl aarch64-unknown-linux-musl \
  x86_64-apple-darwin aarch64-apple-darwin \
  x86_64-pc-windows-gnu aarch64-pc-windows-gnullvm
cargo fetch --locked
```

Use the same shell for the following steps. Check each result before continuing. `WORK` needs several GiB of available space and permission to run build tools.

```sh
WORK=$(mktemp -d "$HOME/nymcode-preview.XXXXXXXX")
REVISION=00a93578bcead27b3740d873cd817b860ad6263a
CAPTURE="$WORK/combined"
python3 -EsB scripts/build_matrix.py --revision "$REVISION" \
  --checkpoint --llvm-ir --share-host-tools --out "$WORK/matrix"
python3 -EsB scripts/package_ir.py --capture "$WORK/matrix" \
  --zig "$ZIG_DIR" --out "$CAPTURE"
```

This controller revision is pinned for alpha.14. Run the scripts from the release checkout with Git history available. A source ZIP alone has no Git objects. Changed controller bytes or a different Linux executable require new records and a new release identity.

The matrix reads tracked build inputs directly from the named revision, clears any guest image override and calls Cargo offline. Each of the six targets gets fresh target artifacts. `--share-host-tools` reuses build scripts and procedural macros only inside this capture. For a development check of one target, add `--target linux-x86_64` to the first command and stop there.

Use the **combined** capture for all later steps. `package_ir.py` orders the build records for the release checks and writes the six executables, six module manifests under `ir/` and the verified `all-llvm-ir.zip` bundle. The raw matrix has a different record order. See [LLVM IR](LLVM.md) for split builds, module indexes and verification.

Keep `build.rs` with the Cargo manifest and lockfile. It binds trusted source bytes at compile time. Add new controller sources to its sorted list. Packaging independently enumerates the tracked source set and checks the identity in each binary. The metadata checks parse Linux ELF headers, Windows PE imports and macOS Mach-O slices, load commands and ARM64 ad hoc page digests. The universal archive combines both macOS slices on 16 KiB boundaries.

Linux release builds use [an ELF linker script](../src/provider/pages.ld) to group functions by use. The plain terminal, argument parser and first source preview each have a section after the provider, decoder, checker and task code. The loader can leave unused pages out of memory. These hints use Rust symbol components. Recheck placement, PSS and latency after compiler, crate or feature changes. The first executable section aligns to the linker's maximum page size for the target. A fixed 4 KiB alignment let the end of a read-only segment share a 64 KiB virtual page with code on Linux ARM64. Packaging rejected that build. This is a placement hint. It grants no rights and does not guarantee which pages a command will fault in. The [packaging checks](../scripts/package.py) require complete static load segments with separate code and data permissions, a file-backed entry point and a non-executable stack. The checks compare virtual pages at 4 KiB on x86-64 and 64 KiB on ARM64. Native execution tests remain necessary on each host.

The macOS cross-build uses Zig's bundled definitions and an import description generated from three public Keychain function names in `build.rs`. The system Security framework provides the implementation. A native build uses the installed SDK. Test natively with the Apple toolchain before distributing or signing. The Windows artifacts use the GNU and GNU LLVM targets. Wine smoke tests cannot verify a real Windows console, ACLs, native authentication or system integration.

## Package verified builds

Use the combined capture above. The portable protocol fixture [smoke.sh](../scripts/smoke.sh) runs in a fresh directory with a shell function bound to the chosen executable. The Linux x86-64 test uses a private copy, a temporary home and a limited executable path. The other three smoke tests require the exact local compatibility images pinned in [compat.py](../scripts/compat.py). These development fixtures are separate from the project guest. The scripts never fetch them. Without a matching carrier you can still run the [native host test](NATIVE_VALIDATION.md), but the complete preview package requires all four transcripts.

```sh
RECORDS="$WORK/records"
mkdir -p "$RECORDS/platforms" "$RECORDS/ir"
cp evidence/alpha14/inputs.json.gz "$RECORDS/"
cp "$CAPTURE/builds.jsonl" "$RECORDS/platforms/"
cp "$CAPTURE"/ir/*.json "$RECORDS/ir/"
for platform in linux-x86_64 linux-arm64 windows-x86_64 windows-arm64; do
  python3 -EsB scripts/compat.py "$platform" "$CAPTURE" \
    --out "$RECORDS/platforms/$platform.txt" || break
done
python3 -EsB scripts/check_release14.py --records "$RECORDS" \
  --capture "$CAPTURE" --require capture
```

Only Linux x86-64 has a native smoke test in this matrix. Linux ARM64 uses emulation and both Windows targets use Wine, with additional emulation on ARM64. The macOS slices receive structural checks only. The smoke tests bind the exact executable and script. They cover a grouped search, private repair, independent recheck and exported inverse. They leave native terminal handling, provider access and signing open.

A new build records its own timings. Use its own records when checking a fresh capture. To verify an existing download use the [original records](../evidence/alpha14/README.md) and the packaged bytes directly. Do not substitute fresh timings or new observations for the recorded run.

Review the records before committing them under `evidence/alpha14/platforms/` and `evidence/alpha14/ir/` in the release tree. Keep the compiled source, examples, guest files, fixtures and smoke driver unchanged. Include the [source snapshot and observations](../evidence/alpha14/README.md) for the checks you will require. Keep historical releases intact. The packager reads the current Git commit, requires a clean tracked tree and compares the published build and smoke records with the combined capture.

For a distribution that includes the separate guest archive, set `GUEST` to the absolute path to the gzip-compressed Docker save archive of the pinned, untagged image. The alpha.14 distribution check requires this exact archive. To inspect the executables alone, use `--capture "$CAPTURE" --require capture` without `--dist`.

```sh
DIST="$WORK/dist"
python3 -EsB scripts/package.py --checkpoint --capture "$CAPTURE" \
  --zig "$ZIG_DIR" --out "$DIST" --guest "$GUEST"
python3 -EsB scripts/check_release14.py --records evidence/alpha14 \
  --capture "$CAPTURE" --dist "$DIST" --require capture --require dist
```

`BUILD.json` records the checker, compiled source identity and separate build and packaging revisions. ZIP and TAR timestamps come from the source commit. Every member is read back and compared. The optional guest archive is checked against the image ID and all uncompressed layer digests. `SHA256SUMS` records integrity. Publisher signing and Apple notarization remain separate.

Before delivery, [verify the paired LLVM ZIP](../evidence/alpha14/README.md#downloads), run the [installation test](NATIVE_VALIDATION.md#test-the-installation-offline) on the exact single-platform downloads and check the [full evidence inventory](../evidence/alpha14/README.md). The [alpha.9 capture](../evidence/alpha9/platforms/README.md) is a historical example. Earlier samples cannot establish a new build’s performance.

### Compact app downloads

Produce five smaller archives after checking the full distribution. Use the same checkout as the source ZIP. Each file has `-app-` in its name and a separate checksum. The executable, `BUILD.json` and license bytes must match the full developer package. The compact package keeps [the first-run guide](APP.md), local adapters, examples and the offline installation checks. The source ZIP remains available separately for compiling NymCode, running the full audits and reading the raw measurements.

```sh
python3 -ISB scripts/package_apps.py --distribution "$DIST" --out "$DIST/apps"
python3 -ISB scripts/package_apps.py --distribution "$DIST" --verify "$DIST/apps"
```

The packager refuses an existing output directory. Verification requires the exact file inventory, readback, digests and permissions. Neither command runs an executable from an archive. Follow the [native installation test](NATIVE_VALIDATION.md#test-the-installation-offline) on each supported OS.

For a clean Linux x86-64 first run, use the trusted app archive and its full SHA-256 as `APP` and `APP_SHA`. This command requires Bubblewrap, user namespaces, a merged `/usr` layout and `/usr/bin/python3`. It verifies the package, then launches the actual application with a fresh home, a read-only app folder, no host network, no account and no Codex installation. It follows `START.md` through the local preview, keyboard help and exit before testing the bundled installer checks.

```sh
python3 -ISB scripts/check_app_install.py --distribution "$DIST" --app "$APP" --sha256 "$APP_SHA"
```

The first terminal opens one selected file without an account and checks the sign-in guidance. The next two open the [sandbox example](APP.md#see-what-sandboxed-changes) with a local test profile, from inside `shop`. They require the same sibling file to be visible under Sandboxed, blocked after choosing Read only and blocked after closing a Sandboxed session. A listening socket checks that these local steps never request inference. The package is mounted read-only throughout.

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
