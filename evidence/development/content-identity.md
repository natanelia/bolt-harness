# Two existing libraries for source identities

The original comparison below kept `sha2` for source scans. A [26 December follow-up](large-file/README.md) measured complete commands and introduced a versioned identity for a single live file of at least 1 MiB. All directory searches and privately editable files keep the original format.

This experiment compared two SHA-256 implementations. In an isolated test of the streaming APIs, `ring` took longer on collections of small files, and the large-file results were mixed. Both produced identical SHA-256 outputs in all 800 measured pairs and eight warm-ups. No file format, integrity scheme or permission changed.

The [driver](../../experiments/search/identity.rs) feeds seven small metadata fragments followed by 64 KiB pages for each simulated file. Each condition has one warm-up and 100 measured pairs, alternating order on one CPU. The tables show median / p95 milliseconds. The two series took place at different times on one shared Linux x86-64 Xeon Platinum 8573C host, with low-frequency session retention work active. Rust 1.100.1 used the locked libraries from the musl release build. Absolute times varied. The costs here exclude filesystem operations, candidate generation, text classification and the independent second walk.

| Files × bytes | [CPU 3](identical-cost.csv) `sha2` | CPU 3 `ring` | [CPU 2](identical-cost-repeat.csv) `sha2` | CPU 2 `ring` |
| --- | ---: | ---: | ---: | ---: |
| 8,192 × 512 | 7.60 / 13.25 | 11.48 / 17.11 | 10.82 / 14.79 | 15.05 / 20.91 |
| 1,024 × 8,192 | 9.98 / 12.43 | 10.57 / 13.69 | 13.46 / 18.45 | 14.26 / 20.29 |
| 1 × 4 MiB | 5.18 / 8.32 | 4.68 / 7.31 | 6.66 / 10.19 | 6.49 / 11.52 |
| 1 × 32 MiB | 39.19 / 49.13 | 39.27 / 51.48 | 53.14 / 80.65 | 53.96 / 92.04 |

## Repeat in Bash

Use a clean target directory containing only one locked build of each dependency for this target. Choose available CPU numbers on your host. Each CSV row includes the execution order. Exclude trial zero for each width.

```bash
set -eu
target=x86_64-unknown-linux-musl
cargo zigbuild --release --locked --features checkpoint --target "$target"
d=${CARGO_TARGET_DIR:-target}/$target/release
deps=()
for dir in "$d"/deps "$d"/build/*/*/out; do
    if test -d "$dir"; then deps+=(-L "dependency=$dir"); fi
done
lab=$(mktemp -d)
rustc --edition=2024 --target "$target" -O -C codegen-units=1 -C lto=thin \
  "${deps[@]}" --extern "ring=$(find "$d" -name 'libring-*.rlib')" \
  --extern "sha2=$(find "$d" -name 'libsha2-*.rlib')" \
  experiments/search/identity.rs -o "$lab/identity"
taskset -c 3 "$lab/identity" 100 > "$lab/first.csv"
taskset -c 2 "$lab/identity" 100 > "$lab/second.csv"
```

## Can a different comparison pass preserve the existing revision?

26 December 2026 · Two complete passes · 100 timed triples per condition

**Keep the existing SHA-256 revision and comparison.** A second identity in the first walk saved 8.4 ms on a contiguous 32 MiB input with the vector build. The same operation took 15.9 ms longer using the pure implementation. Both versions took much longer for many short files. Changing the public identity too would invalidate old values and require independent compatibility evidence.

The [isolated Rust benchmark](../../experiments/search/live-identity/src/main.rs) generates all source bytes in memory and passes seven metadata fragments per file. The first sweep includes a 256-byte carry after the first 64 KiB. The second sweep uses full 64 KiB pages. All arms process the same bytes twice. Each timed triple checks that the old and retained public IDs match, that both arms that use BLAKE3 agree on the comparison ID and that the two sweeps produce equal comparison values. The six permutations repeat in a fixed cycle following an excluded warm-up.

| Files × bytes | [Vector build](identity-vector.csv) current | Retain current ID | Change both | [Pure build](identity-pure.csv) current | Retain current ID | Change both |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 8,192 × 512 | 13.77 | 40.51 | 33.77 | 15.38 | 47.65 | 39.42 |
| 1,024 × 8,192 | 19.96 | 28.43 | 18.92 | 19.97 | 41.57 | 30.49 |
| 1 × 4 MiB | 9.15 | 7.85 | 3.46 | 9.49 | 11.00 | 6.66 |
| 1 × 32 MiB | 77.72 | 69.32 | 32.90 | 79.33 | 95.26 | 58.57 |

Each value is the median elapsed milliseconds for both passes. The current arm feeds SHA-256 twice. Retaining the public ID feeds both SHA-256 and BLAKE3 during the first pass, then BLAKE3 during the second. The last arm uses BLAKE3 throughout. The companion Cargo package is independent of the Bolt build.

The samples used logical CPU 3 on the same Xeon 8573C, Linux x86-64 musl, rustc 1.100.1 and the locked crates. The vector build contained the library's AVX-512 assembly symbols. The CPU advertises AVX-512. The pure feature uses Rust intrinsics where supported. These are separate runs on a shared host. The benchmark omits all filesystem operations, policy and text screening, matching, output, guest and model work. It cannot predict the latency of a complete file tool on another processor.

```sh
cd experiments/search/live-identity
target=x86_64-unknown-linux-musl
CC_x86_64_unknown_linux_musl=cc cargo build --locked --release --target "$target"
taskset -c 3 "target/$target/release/bolt-identity-cost" 100 > vector.csv
cargo build --locked --release --target "$target" --features pure
taskset -c 3 "target/$target/release/bolt-identity-cost" 100 > pure.csv
```
