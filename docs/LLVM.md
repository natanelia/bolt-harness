# Bolt release LLVM IR

The IR belongs to the `bh` harness. These builds compile Rust and its dependencies. They do not download a model, send a prompt or execute code from a selected project.

## Inspect the emitted code

Open `linux-x86_64/bh.ll` in the IR bundle, or decompress the separate `.ll.gz` download. Every target has an index called `functions.tsv`. Its columns give the first and last LLVM line, byte offset, byte length, compiler-provided function description and LLVM symbol. Line numbers are one-based and inclusive. Byte offsets start at zero. The range begins at `define` and ends after the closing brace. A function may have been inlined, split or eliminated.

For the measured Linux build, `Workspace::search` spans lines 233527–236399. This command uses the local index so it works even if the line numbers change.

```sh
cd linux-x86_64
awk -F '\t' '$5=="<bh::edit::Workspace>::search"{print $1, $2}' functions.tsv |
while read -r first last; do
    sed -n "$first,$last p" bh.ll
done
```

The other `.ll` files are the modules emitted by Rust's ThinLTO build, including dependencies and parts of the Rust standard library. Each file is an independent module. Concatenation would introduce conflicting LLVM names and metadata. The assembly and native libraries supplied by the platform linker need not have an LLVM representation.

See the [build records](../evidence/alpha5/platforms/builds.jsonl) for compiler versions, executable SHA-256 digests, counts and capture digests. Each [per-platform manifest](../evidence/alpha5/ir/) records every emitted module's original filename, actual target triple, size, definitions, declarations, verifier and checksum. The IR may contain compiler paths, embedded program strings and Rust package source paths. Inspect those before sharing a new build.

## Emit only the local target

A native Rust installation with Cargo is sufficient. Choose trusted sources, fetch the locked dependencies once, and run the command below at the root of this repository. The Cargo release profile uses optimization level 3, ThinLTO and one code generation unit. The preview also selects the `checkpoint` feature. Omit that feature for the full-boot guest profile.

```sh
cargo fetch --locked
cargo rustc --release --locked --offline --features checkpoint --bin bh -- --emit=llvm-ir
```

Look under `target/release`, or the corresponding directory in `CARGO_TARGET_DIR`. The primary module contains a `source_filename` like `"bh.…-cgu.0"`. Cargo output paths differ between versions. For repeat development builds Cargo can reuse existing work. A directory with previous builds may contain older .ll files. Use a clean, separate target directory for evidence.

```sh
find target/release -name 'bh*.ll' -exec grep -l '^source_filename = "bh\.[a-f0-9]*-cgu\.' {} +
```

On Windows use `Get-ChildItem -Recurse target/release -Filter 'bh*.ll'` in PowerShell. The [build guide](BUILD.md) lists prerequisites.

## Create verified release captures

The release builder uses a new compiler workspace for each target, preserving the executable and all Rust LLVM modules from that invocation. It verifies each module through the C API of the Linux Rust toolchain's shared LLVM library. It checks the LLVM version before parsing, requires a successful `LLVMVerifyModule` result, checks platform compatibility and reads the archive back after writing. Use trusted compiler output only.

```sh
python3 scripts/build_matrix.py --revision HEAD --checkpoint --llvm-ir \
  --target linux-x86_64 --out /absolute/new-linux-capture
```

Omit `--target linux-x86_64` for all six targets. A single-platform capture contains `ir/linux-x86_64.zip` with `bh.ll`, `IR.json` and `modules/`. On the Linux build host, verify the extracted controller and generate an index with the matching Rust toolchain.

```sh
python3 scripts/verify_ir.py /absolute/extracted/bh.ll
python3 scripts/index_ir.py /absolute/extracted/bh.ll > functions.tsv
```

Combine six successful targets for distribution. Use one full capture, or repeat `--capture` for several disjoint sets from the same revision, compiler and profile. The command validates executable metadata and all module digests before accepting the combined bundle. It also creates a combined input directory suitable for the [packager](BUILD.md).

```sh
python3 scripts/package_ir.py --capture /absolute/new-all-capture \
  --zig /absolute/zig-distribution --out /absolute/new-bundle
```

The original per-target ZIP digests refer to the separate capture archives. The distribution bundle puts their files under platform directories and adds indexes and third-party notices. Use the bundle checksum for the outer ZIP.

### What verification establishes

The recorded build used Rust 1.100.1 with LLVM 23.1.5. Successful parsing and verification establish LLVM structural validity. Runtime behavior, quality of the generated machine code and native OS support require separate tests. The Windows ARM64 Rust target is `aarch64-pc-windows-gnullvm` and its emitted LLVM triple is `aarch64-pc-windows-gnu`. The macOS controller targets 13.0. Some standard library modules target earlier versions of the same OS and architecture. The verifier preserves those triples and rejects newer versions or mismatched architectures. The cross-build used Zig's definitions and issued a missing Apple SDK warning.
