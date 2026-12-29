# NymCode release LLVM IR

The IR belongs to the `nymcode` harness. These builds compile Rust and its dependencies. They do not download a model, send a prompt or execute code from a selected project.

These archived inventories use the original Bolt filenames. Build NymCode with the [current toolchain](BUILD.md#build-the-cli-locally).

## Alpha.14 module inventory

Each [checkpoint build](../evidence/alpha14/platforms/builds.jsonl) at `00a9357` emitted the executable and IR in one compiler invocation. Controller columns cover `bh.ll`. On Linux x86-64 the separate `bolt-core` module contains 217 definitions. The [module manifests](../evidence/alpha14/ir/) list targets, sizes and hashes.

| Target | Modules | Controller functions | Controller IR bytes | Total IR bytes | Executable bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| linux-x86_64 | 98 | 3,837 | 201,629,925 | 273,656,094 | 9,139,040 |
| linux-arm64 | 97 | 3,770 | 196,990,964 | 268,045,654 | 7,676,336 |
| macos-arm64 | 95 | 3,716 | 195,992,660 | 265,116,647 | 9,016,304 |
| macos-x86_64 | 96 | 3,718 | 197,560,807 | 267,762,147 | 10,144,728 |
| windows-x86_64 | 101 | 3,697 | 192,688,923 | 263,535,345 | 8,701,440 |
| windows-arm64 | 102 | 3,696 | 190,305,372 | 259,790,695 | 7,178,752 |
| All targets | 589 | 22,434 | 1,175,168,651 | 1,597,906,582 | 51,856,600 |

The companion `Bolt-5.0.0-alpha.14-all-llvm-ir.zip` contains all six targets and two function indexes per target. Its size is 176,307,454 bytes. Its SHA-256 digest is `d6c0333ffb9048a89c42561a2759a005990608a6ce9608dfab1b4fec848382f5`.

## Alpha.13 module inventory

Each [checkpoint build](../evidence/alpha13/platforms/builds.jsonl) at `1585cc9` emitted the executable and IR in one compiler invocation. Controller columns cover `bh.ll`. On Linux x86-64 the separate `bolt-core` module contains 217 definitions. The [module manifests](../evidence/alpha13/ir/) list targets, sizes and hashes.

| Target | Modules | Controller functions | Controller IR bytes | Total IR bytes | Executable bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| linux-x86_64 | 98 | 3,836 | 201,585,951 | 273,561,195 | 9,137,184 |
| linux-arm64 | 97 | 3,769 | 196,945,615 | 267,949,276 | 7,674,096 |
| macos-arm64 | 95 | 3,715 | 195,943,471 | 265,016,509 | 9,016,320 |
| macos-x86_64 | 96 | 3,717 | 197,511,453 | 267,661,867 | 10,140,670 |
| windows-x86_64 | 101 | 3,696 | 192,636,140 | 263,431,665 | 8,699,392 |
| windows-arm64 | 102 | 3,695 | 190,252,265 | 259,686,618 | 7,172,096 |
| All targets | 589 | 22,428 | 1,174,874,895 | 1,597,307,130 | 51,839,758 |

The companion `Bolt-5.0.0-alpha.13-all-llvm-ir.zip` contains all six targets and two function indexes per target. Its size is 176,229,838 bytes. Its SHA-256 digest is `246567cf0115737a66ca8fb38105f42068d8b6682be429fdb810afbf8d6672f8`.

## Alpha.12 module inventory

The [checkpoint build](../evidence/alpha12/platforms/builds.jsonl) at `b0ab6b8` produced the executable and the IR for each target in the same compiler invocation. The controller column counts `bh.ll` alone. On Linux x86-64 the separate `bolt-core` module adds 217 definitions. [Module manifests](../evidence/alpha12/ir/) include individual sizes, target triples and SHA-256 digests.

| Target | Modules | Controller functions | Controller IR bytes | Total IR bytes | Executable bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| linux-x86_64 | 98 | 3,683 | 194,898,459 | 266,619,257 | 8,883,392 |
| linux-arm64 | 97 | 3,629 | 190,910,455 | 261,674,619 | 7,447,664 |
| macos-arm64 | 95 | 3,578 | 189,487,222 | 258,316,391 | 7,430,640 |
| macos-x86_64 | 96 | 3,579 | 191,322,700 | 261,214,375 | 8,460,864 |
| windows-x86_64 | 101 | 3,556 | 186,619,720 | 257,134,546 | 8,477,696 |
| windows-arm64 | 102 | 3,556 | 184,336,196 | 253,508,183 | 6,989,824 |
| All targets | 589 | 21,581 | 1,137,574,752 | 1,558,467,371 | 47,690,080 |

The companion `Bolt-5.0.0-alpha.12-all-llvm-ir.zip` contains all six targets and two function indexes per target. Its size is 171,739,446 bytes. Its SHA-256 digest is `43af1d748ebdb62f6aadb8ebe1671232a9d36f3b6f8fd853019f9d186561f855`.

## Alpha.11 module inventory

The [checkpoint build](../evidence/alpha11/platforms/builds.jsonl) at `364f5ec` produced the executable and the IR for each target in the same compiler invocation. The controller column counts `bh.ll` alone. On Linux x86-64 the separate `bolt-core` module adds 190 definitions. [Module manifests](../evidence/alpha11/ir/) include individual sizes, target triples and SHA-256 digests.

| Target | Modules | Controller functions | Controller IR bytes | Total IR bytes | Executable bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| linux-x86_64 | 98 | 3,661 | 193,947,597 | 265,248,900 | 8,829,376 |
| linux-arm64 | 97 | 3,608 | 189,973,568 | 260,353,521 | 7,410,848 |
| macos-arm64 | 95 | 3,558 | 188,892,874 | 257,334,297 | 7,380,800 |
| macos-x86_64 | 96 | 3,558 | 190,384,219 | 259,853,573 | 8,411,416 |
| windows-x86_64 | 101 | 3,532 | 185,656,538 | 255,773,001 | 8,423,936 |
| windows-arm64 | 102 | 3,533 | 183,381,518 | 252,173,212 | 6,946,816 |
| All targets | 589 | 21,450 | 1,132,236,314 | 1,550,736,504 | 47,403,192 |

The companion `Bolt-5.0.0-alpha.11-all-llvm-ir.zip` contains all six targets and two function indexes per target. Its size is 170,720,117 bytes. Its SHA-256 digest is `9d59a042c45cb3ecd3d7d9a7c68c06a2191c768227777bdff5d117f5e0e60f52`.

## Alpha.10 module inventory

The [checkpoint build](../evidence/alpha10/platforms/builds.jsonl) at `d893691` produced the executable and the IR for each target in the same compiler invocation. The controller column counts `bh.ll` alone. On Linux x86-64 the separate `bolt-core` module adds 190 definitions. [Module manifests](../evidence/alpha10/ir/) include individual sizes, target triples and SHA-256 digests.

| Target | Modules | Controller functions | Controller IR bytes | Total IR bytes | Executable bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| linux-x86_64 | 98 | 3,633 | 192,521,739 | 263,823,042 | 8,771,808 |
| linux-arm64 | 97 | 3,578 | 188,556,341 | 258,936,294 | 7,371,200 |
| macos-arm64 | 95 | 3,531 | 187,543,083 | 255,984,506 | 7,347,776 |
| macos-x86_64 | 96 | 3,531 | 188,697,444 | 258,166,798 | 8,358,160 |
| windows-x86_64 | 101 | 3,510 | 184,196,884 | 254,313,347 | 8,366,080 |
| windows-arm64 | 102 | 3,511 | 182,001,249 | 250,792,943 | 6,902,272 |
| All targets | 589 | 21,294 | 1,123,516,740 | 1,542,016,930 | 47,117,296 |

The companion `Bolt-5.0.0-alpha.10-all-llvm-ir.zip` contains all six targets and two function indexes per target. Its size is 169,672,420 bytes. Its SHA-256 digest is `a925dc5b9af622eb68bba053c3aaaef599031d036243c5557381e4a106435ec8`.

## Alpha.9 module inventory

Each target includes its controller, core crate and dependency modules from the release build. The controller count is for `bh.ll` alone. The Linux x86-64 `bolt-core` module contributes another 156 indexed functions. All byte counts refer to uncompressed modules and individual executable slices. [Coverage by host](../evidence/alpha9/platforms/README.md) distinguishes compilation from native tests.

| Target | Modules | Controller functions | Controller IR bytes | Total IR bytes | Executable bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| linux-x86_64 | 98 | 2,852 | 144,882,723 | 215,280,627 | 7,538,528 |
| linux-arm64 | 97 | 2,846 | 143,692,510 | 213,170,009 | 6,398,176 |
| macos-arm64 | 95 | 2,795 | 142,568,771 | 210,142,815 | 6,355,568 |
| macos-x86_64 | 96 | 2,798 | 143,324,283 | 211,926,679 | 7,221,728 |
| windows-x86_64 | 101 | 2,779 | 138,869,867 | 208,174,258 | 7,201,280 |
| windows-arm64 | 102 | 2,779 | 137,961,422 | 205,943,413 | 5,955,584 |
| All targets | 589 | 16,849 | 851,299,576 | 1,264,637,801 | 40,670,864 |

## Alpha.8 module inventory

Each target includes its controller, core crate and dependency modules from the release build. The controller count is for `bh.ll` alone. The Linux x86-64 `bolt-core` module contributes another 156 indexed functions. All byte counts refer to uncompressed modules and individual executable slices. [Coverage by host](../evidence/alpha8/platforms/README.md) distinguishes compilation from native tests.

| Target | Modules | Controller functions | Controller IR bytes | Total IR bytes | Executable bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| linux-x86_64 | 98 | 2,841 | 144,493,626 | 214,891,530 | 7,524,384 |
| linux-arm64 | 97 | 2,835 | 143,296,646 | 212,774,145 | 6,386,784 |
| macos-arm64 | 95 | 2,784 | 142,173,252 | 209,747,296 | 6,339,120 |
| macos-x86_64 | 96 | 2,787 | 142,936,511 | 211,538,907 | 7,209,480 |
| windows-x86_64 | 101 | 2,768 | 138,500,928 | 207,805,319 | 7,187,968 |
| windows-arm64 | 102 | 2,768 | 137,573,962 | 205,555,953 | 5,939,200 |
| All targets | 589 | 16,783 | 848,974,925 | 1,262,313,150 | 40,586,936 |

## Alpha.7 module inventory

The [archived build records](../evidence/alpha7/platforms/builds.jsonl) and [module manifests](../evidence/alpha7/ir/) belong to alpha.7.

| Target | Modules | Controller functions | Controller IR bytes | Total IR bytes | Executable bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| linux-x86_64 | 98 | 2,828 | 143,036,391 | 213,434,295 | 7,479,872 |
| linux-arm64 | 97 | 2,822 | 141,582,503 | 211,060,002 | 6,358,592 |
| macos-arm64 | 95 | 2,771 | 140,656,677 | 208,230,721 | 6,306,208 |
| macos-x86_64 | 96 | 2,774 | 141,410,567 | 210,012,963 | 7,160,440 |
| windows-x86_64 | 101 | 2,733 | 135,918,724 | 205,223,115 | 7,114,240 |
| windows-arm64 | 102 | 2,734 | 134,929,947 | 202,911,938 | 5,883,904 |
| All targets | 589 | 16,662 | 837,534,809 | 1,250,873,034 | 40,303,256 |

## Inspect the emitted code

Open `linux-x86_64/nymcode.ll` in the IR bundle, or decompress the matching `.ll.gz` file if supplied. Every target has an index called `functions.tsv`. Its columns give the first and last LLVM line, byte offset, byte length, compiler-provided function description and LLVM symbol. Line numbers are one-based and inclusive. Byte offsets start at zero. The range begins at `define` and ends after the closing brace. A function may have been inlined, split or eliminated.

Builds with the `nymcode-core` workspace crate also include `core-functions.tsv`. Its offsets apply to that target's `modules/nymcode.nymcode_core-*.ll` file. Look in both indexes when following a Rust function through a ThinLTO build. The alpha.12, alpha.11, alpha.10, alpha.9, alpha.8 and alpha.7 archives include both indexes for every platform.

```sh
cd linux-x86_64
grep -F 'nymcode_core::' functions.tsv core-functions.tsv
```

The release reader derives the expected set of indexes from the packaged source, checks the module inventory, reruns LLVM verification and rebuilds each index from its module. It checks the actual bytes at the recorded ranges too. An empty or missing core module blocks packaging when the manifest includes `nymcode-core`.

Use the controller index to extract `Workspace::search_limited` from the Linux build. Line numbers change with the compiler and source revision.

```sh
cd linux-x86_64
awk -F '\t' '$5=="<nymcode::edit::Workspace>::search_limited"{print $1, $2}' functions.tsv |
while read -r first last; do
    sed -n "$first,$last p" nymcode.ll
done
```

The other `.ll` files are the modules emitted by Rust's ThinLTO build, including dependencies and parts of the Rust standard library. Each file is an independent module. Concatenation would introduce conflicting LLVM names and metadata. The assembly and native libraries supplied by the platform linker need not have an LLVM representation.

See the [build records](../evidence/alpha13/platforms/builds.jsonl) for compiler versions, executable SHA-256 digests, counts and capture digests. Each [per-platform manifest](../evidence/alpha13/ir/) records every emitted module's original filename, actual target triple, size, definitions, declarations, verifier and checksum. The IR may contain compiler paths, embedded program strings and Rust package source paths. Inspect those before sharing a new build.

## Emit only the local target

A native Rust installation with Cargo is sufficient. Choose trusted sources, fetch the locked dependencies once, and run the command below at the root of this repository. The Cargo release profile uses optimization level 3 for the controller, size optimization for the CLI parser packages named in `Cargo.toml`, ThinLTO and one code generation unit. The preview also selects the `checkpoint` feature. Omit that feature for the full-boot guest profile.

```sh
cargo fetch --locked
cargo rustc --release --locked --offline --features checkpoint --bin nymcode -- --emit=llvm-ir
```

Look under `target/release`, or the corresponding directory in `CARGO_TARGET_DIR`. The primary module contains a `source_filename` like `"nymcode.…-cgu.0"`. Cargo output paths differ between versions. For repeat development builds Cargo can reuse existing work. A directory with previous builds may contain older .ll files. Use a clean, separate target directory for evidence.

```sh
find target/release -name 'nymcode*.ll' -exec grep -l '^source_filename = "nymcode\.[a-f0-9]*-cgu\.' {} +
```

On Windows use `Get-ChildItem -Recurse target/release -Filter 'nymcode*.ll'` in PowerShell. The [build guide](BUILD.md) lists prerequisites.

## Create verified release captures

The release builder uses a new compiler workspace for each target, preserving the executable and all Rust LLVM modules from that invocation. It verifies each module through the C API of the Linux Rust toolchain's shared LLVM library. It checks the LLVM version before parsing, requires a successful `LLVMVerifyModule` result, checks platform compatibility and reads the archive back after writing. Use trusted compiler output only.

```sh
python3 scripts/build_matrix.py --revision HEAD --checkpoint --llvm-ir \
  --target linux-x86_64 --out /absolute/new-linux-capture
```

Omit `--target linux-x86_64` for all six targets. A single-platform capture contains `ir/linux-x86_64.zip` with `nymcode.ll`, `IR.json` and `modules/`. On the Linux build host, verify the extracted controller and generate an index with the matching Rust toolchain.

```sh
python3 scripts/verify_ir.py /absolute/extracted/nymcode.ll
python3 scripts/index_ir.py /absolute/extracted/nymcode.ll > functions.tsv
```

Combine six successful targets for distribution. Use one full capture, or repeat `--capture` for several disjoint sets from the same revision, compiler and profile. The command validates executable metadata and all module digests before accepting the combined bundle. It also creates a combined input directory suitable for the [packager](BUILD.md).

```sh
python3 scripts/package_ir.py --capture /absolute/new-all-capture \
  --zig /absolute/zig-distribution --out /absolute/new-bundle
```

The original per-target ZIP digests refer to the separate capture archives. The distribution bundle puts their files under platform directories and adds indexes and third-party notices. Use the bundle checksum for the outer ZIP.

## Verify the packaged pair

Use the matching Linux x86-64 Rust 1.100.1 toolchain with its LLVM 23.1.5 shared library. Run the following on trusted local builds. Keep the original archive names and each adjacent `SHA256SUMS` file. The [release instructions](RELEASE12_CHECKS.md) describe the required inputs. The script checks the six executable slices, matches the two sets of manifests and runs `LLVMVerifyModule` on each emitted module. It also rebuilds every controller index and checks the referenced function boundaries.

```sh
python3 -EsB scripts/verify_release.py \
  dist/alpha14/Bolt-5.0.0-alpha.14-preview-all.zip \
  dist/alpha14/ir/Bolt-5.0.0-alpha.14-all-llvm-ir.zip \
  --out readback.json
```

The verifier uses one temporary module at a time. It also checks each executable for the compiled sign-in and inference URLs, platform credential and browser symbols, and accidental inclusion of test-only transport markers. These are packaging checks. Live platform behavior still needs native testing. Local checksums detect unexpected changes. They cannot establish publisher identity.

### What verification establishes

The recorded build used Rust 1.100.1 with LLVM 23.1.5. Successful parsing and verification establish LLVM structural validity. Runtime behavior, quality of the generated machine code and native OS support require separate tests. The Windows ARM64 Rust target is `aarch64-pc-windows-gnullvm` and its emitted LLVM triple is `aarch64-pc-windows-gnu`. The macOS controller targets 13.0. Some standard library modules target earlier versions of the same OS and architecture. The verifier preserves those triples and rejects newer versions or mismatched architectures. The cross-build used Zig's definitions and issued a missing Apple SDK warning.
