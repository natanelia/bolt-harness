# Two existing libraries for source identities

Bolt keeps `sha2` for source scans. In an isolated test of the streaming APIs, `ring` took longer on collections of small files, and the large-file results were mixed. Both produced identical SHA-256 outputs in all 800 measured pairs and eight warm-ups. No file format, integrity scheme or permission changed.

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
