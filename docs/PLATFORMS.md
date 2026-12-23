# Platform validation

**Bolt 5.0.0-alpha.1 · 23 December 2026**

Only Linux x86-64 has an exercised execution profile. Other builds expose the portable commands and refuse local guest checks. The user can inspect a Linux export without controlling a Docker daemon or sending any data to a server. All builds are private engineering artifacts. None has a vendor signature or a notarization ticket.

| Package | Binary | Evidence obtained | Unverified |
|---|---|---|---|
| `linux-x86_64` | 64-bit static musl ELF | Native Linux 6.18.64. Complete acceptance run, live guest, independent diff, export, recheck, cancellation and stale-state tests | Other hosts, pressure soak, dedicated aggregate enforcement |
| `linux-arm64` | 64-bit static musl ELF | Full-system ARM emulation, Linux 6.12.123. Local doctor, fixture, search, denied symlink and denied guest | Native hardware, portable review and guest profile |
| `windows-x86_64` | PE32+ console | Wine 10.7. Version, local doctor, fixture, search, denied guest and review of the Linux export | Native Windows, ACLs, console interruption, packaging and signing |
| `windows-arm64` | PE32+ console | Architecture, subsystem and imported system DLLs checked | All execution, native ACLs and signing |
| `macos-universal` | Intel and Apple Silicon Mach-O slices | Both slices match the original builds. Direct libraries, 16 KiB slice alignment and declared minimum of macOS 13 checked. ARM64 linker code directory checked against all 428 pages | Native launch, Apple SDK linkage, Gatekeeper, signing, notarization and guest |
| WSL2 | Linux build | Microsoft kernel identification blocks the current execution profile | Native WSL2 testing, filesystem behavior, VM profile and recovery |

The [native Linux output](../evidence/platforms/linux-x86_64.json), [ARM machine log](../evidence/platforms/linux-arm64-qemu.txt) and [Wine log](../evidence/platforms/windows-x86_64-wine.txt) record the tested paths. The ARM emulator ran a real ARM kernel. Earlier user-mode emulation could not reproduce the file resolver's kernel API. The validated boundary remained in place. The Wine runner imported the exported fixture as inert data. Neither emulated environment received a network connection.

## First use

Pick the matching platform archive. Compare its SHA-256 against the separately supplied `SHA256SUMS` using a trusted copy. The individual Unix archives preserve executable permissions. The all-platform ZIP has one executable under each `bin/<platform>` directory. ZIP extraction tools may omit Unix permissions. Keep the binary and evidence from the same build. Do not lower platform security settings to launch an untrusted download.

From the top of a Unix platform archive, use the following commands.

```sh
./bh doctor
./bh ask --base examples/typescript --path graph.ts --query gone
./bh review --bundle evidence/acceptance/python-patch
```

In PowerShell, use the equivalent commands.

```powershell
.\bh.exe doctor
.\bh.exe ask --base examples\typescript --path graph.ts --query gone
.\bh.exe review --bundle evidence\acceptance\python-patch
```

Open `evidence/report.html` in a browser for the offline visual comparison. The report contains only synthetic data. It can save a copy of a recorded example and its public receipt. It cannot apply a patch or start a guest.

## Build provenance

The release source is Git revision `d3285862851ddd175019780c4aaabe4cdac13cc7`. Later documentation, validation assets and packaging tools are identified separately in `BUILD.json`. The binaries were built using Rust 1.100.1, Cargo 1.100.1, cargo-zigbuild 0.25.1 and Zig 0.14.1 on x86-64 Linux. Builds used the checked-in Cargo lock, release profile and default image identity. The ARM64 Windows build targets the LLVM variant of the GNU ABI.

The Apple cross-linker used Zig's system library descriptions. Rust warned that `xcrun` could not locate an Apple SDK in the Linux environment. The images refer to the system loader, libSystem, libiconv and libcharset. The ARM64 linker's ad hoc signature detects byte changes. It provides no publisher identity. A release requires a fresh native build using Xcode Command Line Tools and a verified Apple Silicon guest.

The source package includes the lock file and build instructions. It does not embed the Rust toolchain or download dependencies at runtime. On a reviewed source checkout, install the host's Rust compiler and linker, then run the native checks.

```sh
cargo build --release --locked
cargo test --locked
python3 scripts/native_smoke.py --binary target/release/bh --bundle evidence/acceptance/python-patch
```

On Windows use `py -3 scripts\native_smoke.py --binary target\release\bh.exe --bundle evidence\acceptance\python-patch`. A rebuilt CLI with another runner digest will reject the sample as stale. Omit that optional bundle only when testing an independently rebuilt profile. Recreate matching evidence with the new runner.

For the same cross-build layout, use the six target triples from `scripts/package.py`. Install the target standard libraries with `rustup target add`, pin Zig and cargo-zigbuild, fetch the locked crates, and build once per target. From a clean Git checkout, `scripts/package.py` expects one `<triple>/bh` or `<triple>/bh.exe` per architecture. It verifies the native file formats, library references and the binary used for the acceptance suite. It reads each completed archive back and compares every member byte for byte. It never publishes a package.

## Before claiming native support

Run the offline smoke script on native machines and retain the versioned result with the OS build, architecture and file system. Exercise paths with spaces, case collisions, reparse points or symlinks, hard links, non-ASCII display, interruption, truncated journals and permissions. Verify that failed imports preserve the original file and return a single terminal event. Keep an unapproved execution profile blocked.

For a new VM host, validate clean boot, private input, network and credential isolation, process-tree teardown, resource enforcement, fresh clocks, guest pressure and recovery independently. Run the same baseline, wrong candidate, changed-test, changed-preimage and successful export suite. On Apple Silicon include unified memory pressure and guest high-water measurements. Compare at least 100 runs per pinned latency condition before promoting defaults.
