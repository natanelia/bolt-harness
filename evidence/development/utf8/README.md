# Validating 64 KiB source windows

Keep the [single-buffer scanner](../../../src/source/scan.rs) and pass complete windows to the safe `simdutf8` 0.1.5 API. The standard library still examines up to three bytes of a possible incomplete suffix. A malformed window, a rejected disclosure check or a mismatched second pass withholds the entire result. No additional worker, cache, file mapping or provider access is involved.

The clearest benefit was on non-ASCII text. Across 600 warm pairs of CJK, Arabic and symbol-heavy 4 MiB reads, the updated program finished sooner 541 times. Ordinary ASCII workloads were close. The [Linux musl binary](f5045d6.jsonl) increased by 4,392 bytes over the [control](../engine/00b09f3.jsonl). It has one new locked crate with no additional dependencies.

## Reading or searching a 4 MiB file

Each cell gives control → updated milliseconds, including process creation, screening the whole file, a second pass, rendering and exit. One warm-up per arm was excluded. Both [free placement](bulk-utf-r13-4.jsonl) and [logical CPU 2](bulk-utf-cpu2-r13-4.jsonl) used 100 paired trials on each of 15 cases with randomized arm and case order. The driver compared exact results, counts and identities. TypeScript searched for two strings. The other cases returned up to 12 KiB.

| Input | Free p50 | Free p95 | CPU 2 p50 | CPU 2 p95 |
| --- | ---: | ---: | ---: | ---: |
| CJK | 22.13 → 18.13 | 30.24 → 27.86 | 20.93 → 16.71 | 27.52 → 21.08 |
| Arabic | 22.44 → 18.00 | 31.19 → 29.34 | 20.66 → 16.36 | 24.71 → 19.51 |
| Symbols | 24.33 → 19.15 | 34.45 → 23.46 | 21.96 → 17.53 | 31.03 → 25.72 |
| Mixed | 20.41 → 17.72 | 25.18 → 25.80 | 18.74 → 17.15 | 24.32 → 21.94 |
| Sparse Unicode | 18.50 → 18.02 | 26.46 → 22.98 | 16.65 → 17.01 | 21.01 → 23.93 |
| TypeScript | 16.52 → 16.87 | 21.49 → 24.32 | 15.16 → 15.40 | 19.38 → 19.52 |
| Python | 16.20 → 15.58 | 22.93 → 21.47 | 15.22 → 15.11 | 21.48 → 21.00 |

A [follow-up on logical CPU 3](bulk-utf-main-r13-4.jsonl) ran 500 additional pairs on each of four less conclusive workloads. Median TypeScript search moved from 15.58 to 15.32 ms, Python from 15.10 to 15.07 ms, dense punctuation from 15.06 to 15.24 ms and sparse Unicode from 17.05 to 16.92 ms. All four p95 values increased. The largest relative increase was TypeScript at 23.29 → 24.47 ms. These results do not qualify a general performance default under the PRD's statistical release criteria.

## Exact ranges and directory controls

An additional 100 fresh pairs per row used the Linux `wait4` launcher. The range requests returned eight distant sections of a generated ASCII file. The directory requests searched for eight terms, including one absent term, on a generated Python and TypeScript tree. The observed increase in median peak RSS ranged from 92 to 196 KiB including executable pages. The process high-water mark includes memory outside the validator.

| Input | p50 ms | p95 ms | Median CPU ms | Median peak RSS KiB |
| --- | ---: | ---: | ---: | ---: |
| [128 KiB](utf-r13-128.jsonl) | 5.02 → 4.84 | 9.51 → 11.14 | 4.04 → 4.03 | 5,624 → 5,820 |
| [4 MiB](utf-r13-4096.jsonl) | 17.19 → 16.67 | 23.06 → 26.76 | 16.69 → 16.05 | 5,628 → 5,820 |
| [8 MiB](utf-r13-8192.jsonl) | 28.74 → 28.49 | 35.31 → 36.20 | 27.61 → 28.08 | 5,628 → 5,820 |
| [32 MiB](utf-r13-32768.jsonl) | 103.53 → 103.66 | 132.33 → 133.15 | 102.95 → 103.26 | 5,624 → 5,820 |
| [1,024 × 512 B](utf-tree-1024-512.jsonl) | 22.51 → 22.38 | 34.37 → 30.14 | 22.18 → 22.10 | 5,612 → 5,704 |
| [1,024 × 8 KiB](utf-tree-1024-8192.jsonl) | 52.55 → 53.31 | 89.41 → 86.33 | 51.53 → 52.67 | 5,612 → 5,704 |
| [8,192 × 512 B](utf-tree-8192-512.jsonl) | 164.54 → 160.53 | 275.58 → 244.11 | 163.62 → 159.94 | 5,508 → 5,704 |

These 5,700 paired measurements used Linux x86-64 6.18.64, Intel Xeon Platinum 8573C, a four-CPU quota and 16 GiB, on 26 December 2026. Both release builds used Rust 1.100.1 and the checkpoint feature. Caches were warm and the VM was shared. A low-frequency ten-terminal retention run was active. No project execution, model or human wait was included. Other processors, operating systems, multilingual repositories and general agent performance remain unmeasured here.

```sh
d=evidence/development/utf8
python3 -EsB scripts/audit_reader.py "$d"/bulk-*.jsonl "$d"/utf-tree-*.jsonl
for f in "$d"/utf-r13-*.jsonl; do
    python3 -EsB scripts/bench_ranges.py --audit "$f"
done
```
