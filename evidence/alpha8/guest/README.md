# Runner checks for alpha.8

On Linux x86-64 the [checkpoint unit binary](../offline/login.json) exercised the pinned offline guest after the release compilation and Wine runs had stopped. Each profile returned two expected observations from project code. The [test log](profiles.txt) records 2.232 seconds for Python, 4.984 for JavaScript and 8.080 for TypeScript. These are individual timings, with no inference or human review. A separate lifecycle test checked the stopped launcher and its engine before cleanup.

The same test binary ran a [local Bedrock exchange](../offline/bedrock.txt) and the sign-in service fixtures. No cloud account was used. The two text logs omit only the test harness's leading and trailing blank lines. The test executable's SHA-256 is `e582931db7926d4a2d7273f848d81c50b50e111cb4396b06a2523b4c1a279ab9`.

The regular Rust workspace suite passed 464 tests with the default profile and 464 with the checkpoint profile. Each excluded the four environment-dependent tests described above. The separate exercises used the checkpoint test build. The two regular runs cover the same cases. Formatting and Clippy checks passed on the release sources.

```sh
cargo test --workspace --locked --offline
cargo test --workspace --locked --offline --features checkpoint
cargo fmt --all --check
cargo clippy --workspace --offline --locked --all-targets --all-features -- -D warnings
```

For an isolated repeat of the guest checks, install the [matching image](../../../docs/RUNNER.md#install-the-separate-guest) first. The test build differs from a distributed executable. The [lane](../lanes/README.md) and [checkout](../pricing/README.md) exercises use the actual Linux release.

```sh
cargo test --offline --locked --features checkpoint --bin bh -- guest::profile:: --ignored --nocapture --test-threads=1
```

## Host coverage

[Linux x86-64](../platforms/linux-x86_64.txt) ran natively. [Linux ARM64](../platforms/linux-arm64.txt), [Windows x64](../platforms/windows-x86_64.txt) and [Windows ARM64](../platforms/windows-arm64.txt) ran compatibility checks with emulation or Wine. The first Windows x64 container creation failed with exit 125 when the storage driver ran out of space. No application process started. After freeing disk space the same executable, smoke script and image completed. Both macOS slices were built and inspected. No native Apple, Windows or ARM machine was used. Only the Linux x86-64 guest is available for executing project code in this preview.
