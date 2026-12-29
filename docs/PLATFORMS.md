# Platform validation

**Bolt 5.0.0-alpha.2 · 23 December 2026**

Only Linux x86-64 has an exercised execution profile. Other builds expose the portable commands and refuse local guest checks. The user can inspect a Linux export without controlling a Docker daemon or sending any data to a server. All builds are private engineering artifacts. None has a vendor signature or a notarization ticket.

| Package | Binary | Evidence obtained | Unverified |
|---|---|---|---|
| `linux-x86_64` | 64-bit static musl ELF | Native Linux 6.18.64. Complete acceptance run, live guest, independent diff, export, recheck, cancellation and stale-state tests | Other hosts, pressure soak, dedicated aggregate enforcement |
| `linux-arm64` | 64-bit static musl ELF | Linux 6.12.123 under full-system ARM emulation. 20 unit tests, 15 process tests, nine previews, portable review, search and refusals for links and guest execution | Native hardware and guest profile |
| `windows-x86_64` | PE32+ console | Wine 10.7. 19 unit tests, 13 process tests, nine previews, search, denied guest, review of the Linux export, stalled output and typed Ctrl+C | Native Windows, ACLs, Ctrl+Break, packaging and signing |
| `windows-arm64` | PE32+ console | Wine 10.0 under full-system ARM emulation. 19 unit tests, 13 process tests, nine previews, search, review, refusal to run a guest, stalled output and typed Ctrl+C | Native Windows on ARM, Ctrl+Break, ACLs, durability and signing |
| `macos-universal` | Intel and Apple Silicon Mach-O slices | Both slices match the original builds. Direct libraries, 16 KiB slice alignment and declared minimum of macOS 13 checked. ARM64 linker code directory checked against all 468 pages | Native launch, Apple SDK linkage, Gatekeeper, signing, notarization and guest |
| WSL2 | Linux build | Microsoft kernel identification blocks the current execution profile | Native WSL2 testing, filesystem behavior, VM profile and recovery |

The [Rust static checks](../evidence/platforms/cross-clippy.txt) cover each target and its tests with warnings treated as errors. The [15 Linux process tests](../evidence/platforms/linux-release-cli.txt) ran against the distributed Linux x86-64 executable. The [native Linux smoke test](../evidence/platforms/linux-x86_64.json), [ARM Linux machine log](../evidence/platforms/linux-arm64-qemu.txt), [Windows x64 log](../evidence/platforms/windows-x86_64-wine.txt) and [Windows ARM log](../evidence/platforms/windows-arm64-wine-qemu.txt) record the tested paths.

The ARM tests booted a real ARM Linux kernel under software emulation. An earlier user-mode emulator could not reproduce the kernel API used for file access. All three compatibility machines read the exported fixture as inert data with networking disabled. The live guest probe is specific to Linux x86-64 and ran separately. Windows also excludes a Linux descriptor test and two Unix-specific filesystem tests. The three platforms therefore have different test counts.

The ARM Wine log retains startup warnings about the initial Windows system directory and a missing 32-bit `syswow64/rundll32.exe`. This stripped-down Debian environment runs the ARM64 console binaries only. All 64-bit CLI and test processes in that suite exited as expected. It offers no evidence for 32-bit compatibility, Windows services or native installation.

### Windows ARM shutdown investigation

Early test machines had a Wine profile ownership error and then insufficient profile space. The lab now creates a private 1 GiB temporary profile owned by the test user. With those limits fixed, the previous build sometimes returned status 139 after it printed the expected answer. Including Wine's preloader did not prevent the failure.

In the [development comparison](../evidence/platforms/windows-arm64-shutdown-before.txt) the earlier `bh doctor` crashed in two of five fresh processes. The same executable's `--version` and a small Rust program with a joined output thread each exited successfully five times. A probe with the old output writer failed twice, a separate signal worker failed twice and the combination failed four times. This small experiment identified a shutdown risk in the compatibility environment. It does not establish the cause on Windows hardware.

Bolt now joins the output thread once the last write has finished. A blocked pipe still has a bounded flush deadline. On Windows the console control handler sets a cancellation flag directly. A test exercises both a completed writer and a stalled one. Under the [same emulated environment](../evidence/platforms/windows-arm64-shutdown-after.txt), the new binary exited successfully five times per command for `--version`, `doctor` and `preview --example both-removed --json`. Each arm started with a version check, a separate unit suite and a fresh Wine profile. The extra preview command changed the mix after the fix. The samples are too small to estimate failure rates.

### Keyboard and pipe behavior

The [native Linux](../evidence/platforms/linux-x86_64-console.txt), [Wine x64](../evidence/platforms/windows-x86_64-console.txt) and [Wine ARM64](../evidence/platforms/windows-arm64-console.txt) probes each received 80,438 bytes from a normal search. When the reader stopped after the plan, the CLI exited 5 with an incomplete reply. An incomplete event stream always means the result is unknown. No answer was accepted from these pipes.

In another run, Linux received SIGINT and the two Wine processes received Ctrl+C on their own pseudo-terminals. All three produced a cancellation event with exit 130 and no answer. These are synthetic read-only tests. The [guest interruption test](../evidence/acceptance/cancelled.json) exercises a separate Linux cancellation path.

**Programmatic Ctrl+Break remains unverified.** In the [Wine x64 diagnostic](../evidence/platforms/windows-x86_64-break-diagnostic.txt), the Windows API accepted the request for a private process group. The probe stopped the test child after 15 seconds without a terminal record or a confirmed exit. A small independent process also failed to acknowledge the signal. We cannot attribute that behavior to any particular component or infer what native Windows will do. See the [lab instructions](../lab/README.md) to reproduce the two experiments separately.

## First use

Pick the matching platform archive. Compare its SHA-256 against the separately supplied `SHA256SUMS` using a trusted copy. The individual Unix archives preserve executable permissions. The all-platform ZIP has one executable under each `bin/<platform>` directory. ZIP extraction tools may omit Unix permissions. Keep the binary and evidence from the same build. Do not lower platform security settings to launch an untrusted download.

From the top of a Unix platform archive, use the following commands.

```sh
./bh doctor
./bh preview --example both-removed
./bh ask --base examples/typescript --path graph.ts --query gone
./bh review --bundle evidence/acceptance/python-patch
```

In PowerShell, use the equivalent commands.

```powershell
.\bh.exe doctor
.\bh.exe preview --example both-removed
.\bh.exe ask --base examples\typescript --path graph.ts --query gone
.\bh.exe review --bundle evidence\acceptance\python-patch
```

Use `bh preview --example both-removed` for a local demonstration of why a second witness matters. Open `evidence/report.html` in a browser for the offline visual comparison. The report contains only synthetic data. It can save a copy of a recorded example and its public receipt. It cannot apply a patch or start a guest.

## Build provenance

The release source is Git revision `55c43d5b7140ebe72305b8bdbd338da9c178e0a5`. Later documentation, validation assets and packaging tools are identified separately in `BUILD.json`. The binaries were built using Rust 1.100.1, Cargo 1.100.1, cargo-zigbuild 0.25.1 and Zig 0.14.1 on x86-64 Linux. Builds used the checked-in Cargo lock, release profile and default image identity. The ARM64 Windows build targets the LLVM variant of the GNU ABI.

The Apple cross-linker used Zig's system library descriptions. Rust warned that `xcrun` could not locate an Apple SDK in the Linux environment. The images refer to the system loader, libSystem, libiconv and libcharset. The ARM64 linker's ad hoc signature detects byte changes. It provides no publisher identity. A release requires a fresh native build using Xcode Command Line Tools and a verified Apple Silicon guest.

The [Rust 1.91.0 tests](../evidence/platforms/linux-rust-1.91.0-tests.txt) exercised the minimum declared compiler on native Linux. All 35 offline tests passed with that compiler and with the release toolchain. The live guest probe ran separately on the release toolchain.

The source package includes the lock file and build instructions. It does not embed the Rust toolchain or download dependencies at runtime. On a reviewed source checkout, install the host's Rust compiler and linker, then run the native checks.

```sh
cargo build --release --locked
cargo test --locked
python3 scripts/native_smoke.py --binary target/release/bh --bundle evidence/acceptance/python-patch
```

On Windows use `py -3 scripts\native_smoke.py --binary target\release\bh.exe --bundle evidence\acceptance\python-patch`. A rebuilt CLI with another runner digest will reject the sample as stale. Omit that optional bundle only when testing an independently rebuilt profile. Recreate matching evidence with the new runner.

## Reproduce the cross-build

The [build ledger](../evidence/platforms/builds.jsonl) records the seven invocations. Two produce Linux x86-64 binaries with distinct guest identities. The control build is the only one distributed. Pinned compiler versions and the same source revision reduce drift. Independent builds can still differ byte-for-byte.

The cross-build helper reads a reviewed local Git commit. It captures just the locked Rust package, guest and examples into a new folder. In a trusted checkout, obtain the required toolchains and dependencies, then run the offline matrix. The optional comparison arm requires the experimental image ID. Omit `--experimental-image` for the six normal builds.

```sh
rustup target add x86_64-unknown-linux-musl aarch64-unknown-linux-musl \
    aarch64-apple-darwin x86_64-apple-darwin \
    x86_64-pc-windows-gnu aarch64-pc-windows-gnullvm
cargo fetch --locked
python3 scripts/build_matrix.py --revision HEAD --out /tmp/bolt-build \
    --experimental-image sha256:236c2194657cb0c74ccb8984553c8257b0f35dfa3a170583cc516e9f6b38644f
```

From a clean Git checkout, `scripts/package.py` expects one `<triple>/bh` or `<triple>/bh.exe` per architecture. It verifies the native file formats, library references, formal evidence and the executable used for the acceptance suite. It reads each completed archive back and compares every member byte for byte. It never publishes a package. A locally built CLI with a different hash needs fresh evidence and independently reviewed CI pins before making a matching release.

## Repeat the compatibility checks

Build the [three compatibility environments](../lab/README.md) in a local rootless Linux engine. Supply each full immutable local image ID. These tests pass the selected executable, the Rust test programs and four small files from the public export through standard input. They have no network and no writable host mounts. The compatibility carriers play no role in the product checker.

```sh
python3 scripts/build_compat_tests.py --out /tmp/bolt-tests
python3 scripts/compat.py --profile linux-arm64 \
    --tests /tmp/bolt-tests/linux-arm64 \
    --binary /tmp/bolt-build/bin/aarch64-unknown-linux-musl/bh \
    --image "$ARM_IMAGE_ID" --out /tmp/bolt-arm.txt
python3 scripts/compat.py --profile windows-x86_64 \
    --tests /tmp/bolt-tests/windows-x86_64 \
    --binary /tmp/bolt-build/bin/x86_64-pc-windows-gnu/bh.exe \
    --image "$WINE_IMAGE_ID" --out /tmp/bolt-wine.txt
python3 scripts/compat.py --profile windows-arm64 \
    --tests /tmp/bolt-tests/windows-arm64 \
    --binary /tmp/bolt-build/bin/aarch64-pc-windows-gnullvm/bh.exe \
    --image "$WINE_ARM_IMAGE_ID" --out /tmp/bolt-wine-arm.txt
```

The unit tests use the same Rust sources in a debug test harness. The process tests launch the exact release executable through a path fixed when the test harness was built. The test-only build variable `BOLT_RELOCATED_TEST_CLI` selects this path. Neither the product binary nor a runtime environment variable can change it. Omit `--tests` for a lighter smoke test.

These trials are compatibility probes only. The Windows private directory currently inherits local ACLs. Bolt does not validate those ACLs or perform a Windows directory durability barrier. Use a user-private directory for synthetic state and avoid sensitive data on unvalidated profiles.

## Before claiming native support

Run the offline smoke script on native machines and retain the versioned result with the OS build, architecture and file system. Exercise paths with spaces, case collisions, reparse points or symlinks, hard links, non-ASCII display, interruption, truncated journals and permissions. Verify that failed imports preserve the original file and return a single terminal event. Keep an unapproved execution profile blocked.

For a new VM host, validate clean boot, private input, network and credential isolation, process-tree teardown, resource enforcement, fresh clocks, guest pressure and recovery independently. Run the same baseline, wrong candidate, changed-test, changed-preimage and successful export suite. On Apple Silicon include unified memory pressure and guest high-water measurements. Compare at least 100 runs per pinned latency condition before promoting defaults.
