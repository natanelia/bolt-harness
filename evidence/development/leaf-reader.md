# How much does the file API cost?

The [Linux-only experiment](../../experiments/search/leaf-sys.patch) used direct `rustix` metadata and open calls on a held directory. Each file still required a single ordinary name, a no-follow open beneath the directory, matching identities, size and mode, a full read through EOF, and final checks of the name and descriptor. Two passes still covered the selected tree.

The direct version won exactly **150 of 300 pairs**. It took longer on the largest tree at the median. A separate implementation of the file boundary would require continued parity work. Bolt keeps the shared reader, including on Linux.

| Files × bytes | Shared p50 / p95 ms | Direct p50 / p95 ms | CPU p50 ms, shared → direct | Direct wins |
| --- | ---: | ---: | ---: | ---: |
| [1,024 × 512](leaf-sys-1024-512.jsonl) | 41.95 / 86.00 | 39.76 / 78.83 | 40.79 → 38.57 | 52 |
| [1,024 × 8,192](leaf-sys-1024-8192.jsonl) | 73.99 / 138.20 | 72.67 / 113.34 | 71.56 → 71.35 | 53 |
| [8,192 × 512](leaf-sys-8192-512.jsonl) | 212.01 / 339.62 | 216.11 / 327.51 | 209.44 → 213.30 | 45 |

The [same warm-tree method](paired.md) used one discarded warm-up and 100 randomized pairs per row. Median process peak RSS was 3,788 KiB for the shared reader and 3,732 KiB for the direct version on all three trees. The process measurement includes executable pages. All revisions and locations agreed. The prototype's 189 targeted Rust tests included changed bytes, a replacement with identical bytes, extra links, unsupported modes and incomplete consumption. These tests cover the exercised cases on Linux x86-64 only.

Build `2ee32e7` in two directories, applying the patch to just the second tree. Use `cargo zigbuild --offline --locked --release --features checkpoint --target x86_64-unknown-linux-musl` in each, with separate target directories. The source identities in the measured builds matched those inputs. Set `SHARED` and `DIRECT` to the respective binaries. Repeat the first command for each size in the table.

```sh
python3 -EsB scripts/bench_tree.py "$DIRECT" --control "$SHARED" \
  --files 8192 --width 512 --cycles 100 --counters --out leaf.jsonl
python3 -EsB scripts/audit_reader.py leaf.jsonl evidence/development/leaf-sys-*.jsonl
```
