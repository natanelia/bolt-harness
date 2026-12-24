# Rust and C++23 in Bolt's source reader

24 December 2026 · Development experiment on Linux x86-64

**Keep the controller in Rust.** This trial found a promising improvement for handling long identifiers. It gives no evidence for a full rewrite. Implementation, compiler version and instruction set all affected the outcome. No C++ library was added to the product.

## Timed work

The experiment extracts `Screen::words::<true>` and its helpers from `src/source/disclosure.rs` at `6f36de7`. The C++23 version uses a span over the same immutable bytes and the same 16-byte block algorithm. Both return one of three outcomes for each prevalidated ASCII input. Before timing, an independent Python expression and both implementations agreed on 69,059 inputs per build, including all 65,536 separator patterns, all ASCII characters in every lane, threshold cases and mixed controls. A bad input in the final block must also be withheld.

The harness loads all three shared objects in one process. Each group uses one byte buffer of 4 MiB plus 7 bytes, three warmups per arm and 102 timed observations per arm. It shuffles all six permutations with 17 occurrences of each order. Timings include the same call through Python's foreign function interface. Medians and nearest-rank p95 are in milliseconds. The original compiler comparison was preceded by short exploratory runs to understand vectorization.

| Input, portable x86-64 | Rust p50 / p95 | GCC C++23 p50 / p95 | Clang C++23 p50 / p95 |
| --- | ---: | ---: | ---: |
| Python source | 1.794 / 3.305 | 2.389 / 4.554 | 1.784 / 3.317 |
| TypeScript source | 1.834 / 3.573 | 2.028 / 3.920 | 2.000 / 3.731 |
| 613-byte identifiers | 5.006 / 7.102 | 3.227 / 5.553 | 5.107 / 7.672 |
| Words near thresholds | 3.886 / 6.279 | 3.709 / 5.915 | 4.008 / 6.347 |
| Withheld final word | 1.863 / 3.070 | 2.191 / 3.501 | 1.986 / 3.205 |

A repeat pinned to a different CPU on the same machine put Rust at 2.135 ms for Python and 2.102 ms for TypeScript, versus 2.256 and 2.211 ms in Clang. GCC again led on long identifiers at 3.603 ms against 5.061 ms for Rust. On the native CPU profile, medians for those identifiers were 1.885 ms for Rust, 3.166 ms for GCC and 1.706 ms for Clang. The shared machine's tails were noisy. A difference of a few microseconds in the medians is inconclusive.

GCC 14.2 reported a missed vectorization in the four-way delimiter comparison. Two bit masks spelling the same character sets let GCC vectorize that loop. This cut its Python median from 11.062 to 2.065 ms in the separate spelling tests. Clang 19.1.7 favored the direct comparisons, with Python medians of 1.998 ms for direct and 3.141 ms for the masks. The table uses masks for GCC and direct comparisons for Clang, with the original Rust 1.100.1 implementation (LLVM 23.1.5). The native comparison also uses those choices.

The classifier uses fixed-size local storage in all three builds. The compiled object text sections were 2,321 bytes for Rust, 3,026 for GCC and 1,683 for Clang on portable x86-64. Object text excludes runtime support and linked executable overhead. No process memory comparison can be inferred from those sizes. The isolated loop excludes Unicode inputs, streaming carry, literal marker screening, file I/O, source freshness, model generation, review and startup. It cannot establish a whole-product speedup or one language's general superiority.

## Reproduce

Run on Linux x86-64 with Python, Rust, g++ 14, Zig 0.14.1 and GNU size. Choose a CPU in the allowed affinity set. The original host exposed an Intel Xeon Platinum 8573C. The output includes compiler versions, arguments, workload and code identities, per-pair order, timings, pressure and cgroup samples.

```sh
python3 scripts/bench_languages.py --cpu 2 --out balanced.json
python3 scripts/bench_languages.py --cpu 3 --out repeat.json
python3 scripts/bench_languages.py --cpu 2 --profile native --out native.json
python3 scripts/bench_languages.py --cpu 2 --cpp literal --out literal.json
python3 scripts/bench_languages.py --cpu 2 --cpp mask --out masks.json
```

Raw records are available for the [portable run](words-balanced.json), [repeat](words-repeat.json), [native CPU](words-native.json), [direct comparisons](words-literal.json) and [masked comparisons](words-mask.json).
