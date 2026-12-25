# Rust and C++23 in Bolt's source reader

24 December 2026 · Development experiment on Linux x86-64 · [Follow-up using the same AVX2 algorithm in both languages](language-avx2.md)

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

## Change after the compiler comparison

For each 128-byte chunk at most 128 bytes can be digits or letters. Bolt now sums those classifications into individual bytes and widens only the subtotals. This lets the optimizer add several lanes together on baseline x86-64. Exact counts are retained across all chunks and pages. The change uses safe Rust. Additional tests compare the counts across every byte value and the streaming classifier with an independent scalar implementation across thresholds, token lengths and split points.

Using the same driver on the changed source, the long identifier median was 1.505 ms for Rust, 3.753 ms for GCC and 5.601 ms for Clang. The earlier Rust median was 5.006 ms. The boundary workload fell from 3.886 to 2.251 ms. Portable Rust object text grew by 800 bytes. See the [portable](words-smallsum.json) and [native CPU](words-smallsum-native.json) raw observations. These separate runs can have different system noise. Use the source at Git commit `f41b281` to reproduce the initial comparison.

### Whole command

The separate [4 MiB CLI test](count-full.jsonl) and [repeat pinned to CPU 2](count-repeat.jsonl) compare the new release build with `6cf9096`. The newly compiled build also includes subsequent deadline and guest recovery work. The guest path is inactive here. The driver made 100 pairs per condition, validated the returned bytes or literal hits and checked both arms' source identities. All times below are wall milliseconds including process startup, the two source passes and output.

| Workload | Original median | Updated median | Original p95 | Updated p95 | Updated faster |
| --- | ---: | ---: | ---: | ---: | ---: |
| Long identifiers | 33.18 | 26.81 | 61.85 | 54.13 | 76/100 |
| Long identifiers, repeat | 32.13 | 26.14 | 54.73 | 46.95 | 82/100 |
| Mixed Unicode | 46.61 | 48.11 | 86.09 | 101.21 | 49/100 |
| Mixed Unicode, repeat | 41.90 | 44.09 | 76.32 | 73.07 | 50/100 |

The long-identifier improvement appeared in both runs. The mixed-text median was higher both times and p95 moved in opposite directions. Python and TypeScript medians also changed direction in the repeat. Treat the short-word and mixed-text costs as open performance questions. These development observations establish no general agent speedup or release qualification.
