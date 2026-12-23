# Build and validation

## Build the CLI locally

Use a trusted copy of this source, a native Rust toolchain with Cargo (Rust 1.91 or later), Python 3.11 or later for the validation scripts, and a native linker. Run from the repository root. The Linux x86-64 evidence used Rust 1.100.1. Cargo may need access to its registry for the initial fetch.

```sh
cargo fetch --locked
cargo build --release --locked --offline
./target/release/bh doctor
python3 scripts/check_host.py ./target/release/bh
```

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
cargo clippy --locked --offline --all-targets -- -D warnings
cargo test --locked --offline
```

To inspect the saved evidence without running any project or model, use `python3 scripts/check_evidence.py`. It verifies the recorded exports, candidate and check identities, status of the interrupted task, and citation bytes. This is a consistency check on bundled files. It does not authenticate the author.

The recorded Rust suite ran on Linux. The provider integration tests substitute a local CLI peer. They cover quota provenance, refusal, interrupted responses, unexpected tools, sign-in revocation and ambiguous completion. No subscription credentials are used for those tests. The [formal checks](../formal/README.md) use `tla-ts` with an optional second run on TLC.

One ignored integration test requires a [working Linux guest profile](RUNNER.md). With the packaged image installed, run it separately.

```sh
cargo test --locked --offline --bin bh -- --ignored --nocapture guest::profile::multi_file_profiles
```

This starts three offline VMs to check local imports. Use a quiet host. Concurrent compiler or emulation workloads can consume the time needed for a guest to finish. Preserve failed runs and classify timeouts separately from failed assertions.

### Measure a local turn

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

The script embeds the locally built image ID in that Rust build. For the ignored integration test against the same locally built image, set the printed image ID for the test compilation.

```sh
BOLT_TRUSTED_GUEST="sha256:FULL_IMAGE_DIGEST" \
  cargo test --locked --offline --bin bh -- --ignored --nocapture guest::profile::multi_file_profiles
```

A different image or controller changes the checker ID. Old receipts remain historical. Do not silently change the guest underneath a checked task.

## Reproduce the cross-build

A Git checkout is required by the build and packaging scripts. The source zip can be built directly with Cargo. For a new release, freeze reviewed inputs in a local Git commit. Install the Rust standard libraries for all six targets, cargo-zigbuild 0.25.1 and Zig 0.14.1. The captured [build records](../evidence/platforms/builds.jsonl) contain exact targets, tools, lengths, digests and structural checks.

```sh
rustup target add x86_64-unknown-linux-musl aarch64-unknown-linux-musl \
  x86_64-apple-darwin aarch64-apple-darwin \
  x86_64-pc-windows-gnu aarch64-pc-windows-gnullvm
cargo fetch --locked
python3 scripts/build_matrix.py --out /absolute/new-capture
```

The process reads tracked build inputs directly from the named Git revision into a fresh directory, clears any guest image override and runs Cargo offline. Select one lane with `--target linux-x86_64`, for example. The platform metadata check parses Linux ELF headers, Windows PE imports and macOS Mach-O slices, load commands and ARM64 ad-hoc page digests. The universal archive combines both unmodified macOS slices on 16 KiB boundaries.

The macOS build used Zig's bundled definitions without a native Apple SDK. It emitted a missing-SDK warning. Test natively with the Apple toolchain before distributing or signing. The Windows artifacts use the GNU and GNU LLVM targets. Wine smoke tests cannot verify a real Windows console, ACLs, native authentication or system integration.

## Package verified builds

`scripts/smoke.sh` is the portable protocol test used inside a fresh directory with a `bh` shell function bound to the exact target executable. `scripts/compat.py` uses the three specific local offline test images recorded in the reports. The carriers are development fixtures and are separate from the product guest. Their IDs are host-local and are not published or fetched by these scripts. Use the native Python self-test on a new machine.

The packaging script checks current tracked sources against the frozen capture, validates executable metadata, matches each runtime smoke report against the binary digest and includes toolchain and dependency notices. It expects the corresponding `builds.jsonl` and `<platform>.txt` reports under `evidence/platforms` in the committed source. Use a fresh destination. The optional guest input is the gzip-compressed output of saving the exact untagged image ID using `docker image save`.

```sh
python3 scripts/package.py --capture /absolute/new-capture \
  --zig /absolute/zig-distribution --out /absolute/new-dist \
  --guest /absolute/bolt-guest.tar.gz
```

The resulting ZIP and TAR archives use a fixed timestamp derived from the source commit. Every member is read back and compared. The separate guest archive is checked against the compiled image ID and all uncompressed layer digests. `SHA256SUMS` is an integrity list. It is not a publisher signature.
