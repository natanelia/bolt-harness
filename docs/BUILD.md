# Build and validation

## Build the CLI locally

Use a trusted copy of this source, a native Rust toolchain with Cargo (Rust 1.91 or later), Python 3.11 or later for the validation scripts, and a native linker. Run from the repository root. The Linux x86-64 evidence used Rust 1.100.1. Cargo may need access to its registry for the initial fetch.

```sh
cargo fetch --locked
cargo build --release --locked --offline
./target/release/bh doctor
python3 scripts/check_host.py ./target/release/bh
```

The default build includes the source and journal improvements and uses a full Linux boot for project checks. To match the alpha.5 preview guest, build with `cargo build --release --locked --offline --features checkpoint`. Use `bh doctor --json` to check the compiled profile and image. The [measurements](../evidence/alpha5/RESULTS.md) cover the preview build. See [LLVM IR](LLVM.md) to emit, index and verify the compiler output.

For a Windows PowerShell session with an installed Rust toolchain and C++ build tools, use the native executable name.

```powershell
cargo fetch --locked
cargo build --release --locked --offline
.\target\release\bh.exe doctor
py -3 scripts/check_host.py .\target\release\bh.exe
```

If you downloaded the all-platform archive, select the executable directly, for example `python3 scripts/check_host.py bin/macos-universal/bh` or `py -3 scripts/check_host.py bin\windows-x86_64\bh.exe`. If an archive tool dropped Unix mode bits, inspect the executable's checksum and then use `chmod u+x` on the intended trusted file.

The self-test uses a temporary directory, a synthetic TypeScript file with CRLF line endings, a private child task, and a text contract. It checks an investigation, a negative result, continuation, review, export, independent verification, source preservation, denied traversal and stale input. It requires no provider login, network or Docker. `--out report.json` writes a new report. A successful self-test does not validate the operating system's sandbox, account access, package signing or production workload.

## Automated checks

```sh
cargo fmt --all -- --check
cargo clippy --locked --offline --all-targets --all-features -- -D warnings
cargo test --locked --offline
cargo test --locked --offline --features checkpoint
```

To inspect the saved evidence without running any project or model, use `python3 scripts/check_evidence.py`. It verifies the recorded exports, candidate and check identities, status of the interrupted task, and citation bytes. This is a consistency check on bundled files. It does not authenticate the author.

To validate the current file benchmark and release records, run `python3 scripts/check_alpha5.py`. Run `python3 -m unittest discover -s scripts` for the corresponding negative controls and earlier regression tests. These commands work without a model or a guest.

The historical [paired trial audit](../scripts/check_performance.py) and its negative controls use only the bundled evidence. Run `python3 scripts/check_performance.py` and `python3 scripts/test_performance.py`. The second command damages copies in memory to check whether the audit rejects lost trials, stale identities, skipped cases and misreported timings.

The recorded Rust suite ran on Linux. The provider integration tests substitute a local CLI peer. They cover quota provenance, refusal, interrupted responses, unexpected tools, sign-in revocation and ambiguous completion. No subscription credentials are used for those tests. The [formal checks](../formal/README.md) use `tla-ts` with an optional second run on TLC.

One ignored integration test requires a [working Linux guest profile](RUNNER.md). With the packaged image installed, run it separately.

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

A Git checkout is required by the build and packaging scripts. The source zip can be built directly with Cargo. For a new release, freeze reviewed inputs in a local Git commit. Install the Rust standard libraries for all six targets, cargo-zigbuild 0.25.1 and Zig 0.14.1. The [original release](../evidence/platforms/builds.jsonl) and [checkpoint preview](../evidence/optimization/platforms/builds.jsonl) have separate build records with targets, tools, lengths, digests and structural checks.

```sh
rustup target add x86_64-unknown-linux-musl aarch64-unknown-linux-musl \
  x86_64-apple-darwin aarch64-apple-darwin \
  x86_64-pc-windows-gnu aarch64-pc-windows-gnullvm
cargo fetch --locked
python3 scripts/build_matrix.py --out /absolute/new-capture
```

For the preview, add `--checkpoint` to both `build_matrix.py` and `package.py`. A new preview capture needs its own directory. Store the reviewed preview reports under `evidence/alpha5/platforms/`. Add `--llvm-ir` to `build_matrix.py` for [verified LLVM output](LLVM.md). The archive names include `-preview`.

The process reads tracked build inputs directly from the named Git revision into a fresh directory, clears any guest image override and runs Cargo offline. Keep `build.rs` with Cargo.toml and the lockfile. It binds the trusted source bytes at compile time. When adding a controller source file, include its name in the sorted list. The packager independently enumerates the tracked source set and checks that all binaries contain its identity. Select one lane with `--target linux-x86_64`, for example. The platform metadata check parses Linux ELF headers, Windows PE imports and macOS Mach-O slices, load commands and ARM64 ad-hoc page digests. The universal archive combines both unmodified macOS slices on 16 KiB boundaries.

The macOS build used Zig's bundled definitions without a native Apple SDK. It emitted a missing-SDK warning. Test natively with the Apple toolchain before distributing or signing. The Windows artifacts use the GNU and GNU LLVM targets. Wine smoke tests cannot verify a real Windows console, ACLs, native authentication or system integration.

## Package verified builds

`scripts/smoke.sh` is the portable protocol test used inside a fresh directory with a `bh` shell function bound to the exact target executable. `scripts/compat.py` uses the three specific local offline test images recorded in the reports. The carriers are development fixtures and are separate from the product guest. Their IDs are host-local and are not published or fetched by these scripts. Use the native Python self-test on a new machine.

The packaging script checks current tracked sources against the frozen capture, validates executable metadata, matches each runtime smoke report against the binary digest and includes toolchain and dependency notices. For a standard build it expects the corresponding `builds.jsonl` and `<platform>.txt` reports under `evidence/platforms` in the committed source. Use a fresh destination. The optional guest input is the gzip-compressed output of saving the exact untagged image ID using `docker image save`.

```sh
python3 scripts/package.py --capture /absolute/new-capture \
  --zig /absolute/zig-distribution --out /absolute/new-dist \
  --guest /absolute/bolt-guest.tar.gz
```

`BUILD.json` records the checker ID, source identity and exact source and build revisions. The resulting ZIP and TAR archives use a fixed timestamp derived from the source commit. Every member is read back and compared. The separate guest archive is checked against the compiled image ID and all uncompressed layer digests. `SHA256SUMS` is an integrity list. It is not a publisher signature.
