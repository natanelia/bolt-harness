# The same word scan in Rust and C++23

25 December 2026 · Linux x86-64 · [Original comparison](language.md)

**Keep the controller in Rust.** This one kernel has no consistent language winner. With the x86-64 baseline flags, Rust led all five medians. With this host's native flags, Clang C++23 led four and Rust led on long identifiers. The baseline permits a portable executable with guarded AVX2 acceleration. Native builds can require CPU features unavailable on another host.

| Workload | Rust | GCC C++23 | Clang C++23 |
|---|---:|---:|---:|
| [Baseline flags](avx7-language.json) · Python | 1.056 / 4.778 | 1.342 / 4.927 | 1.252 / 4.431 |
| TypeScript | 0.839 / 2.457 | 1.025 / 2.874 | 1.047 / 2.819 |
| Long identifiers | 0.521 / 2.167 | 2.315 / 4.825 | 2.383 / 4.894 |
| Near thresholds | 1.801 / 4.685 | 2.665 / 5.963 | 2.337 / 6.900 |
| Sensitive last block | 0.718 / 2.757 | 1.106 / 2.985 | 0.764 / 2.676 |
| [Host flags](avx7-language-native.json) · Python | 1.234 / 2.603 | 1.116 / 2.569 | 0.966 / 2.513 |
| TypeScript | 0.989 / 3.458 | 1.147 / 4.000 | 0.776 / 3.353 |
| Long identifiers | 0.863 / 4.179 | 3.247 / 7.804 | 2.024 / 5.784 |
| Near thresholds | 1.932 / 4.801 | 2.477 / 5.347 | 1.633 / 3.734 |
| Sensitive last block | 1.318 / 6.560 | 1.217 / 5.143 | 1.145 / 4.054 |

All cells are p50 / p95 in milliseconds for one 4 MiB plus seven byte buffer. The median averages the two central observations. P95 uses nearest rank. The linked logs include the build commands and hashes, code sizes, CPU, pressure counters and timings. On the two profiles respectively, the total object code in text sections was 4,636 / 4,037 bytes for Rust, 9,806 / 11,018 for GCC and 4,517 / 4,299 for Clang. Object code size cannot predict process memory.

## Controls

The [driver](../../scripts/bench_languages.py) extracted the actual word logic from the Rust source at `a06c4a9`. The [C++23 code](../../experiments/language/words.cpp) uses the same vector lookup tables, independent 16-byte boundaries and guarded CPU selection. Rust and C++ retain language-specific counting and tail routines. Each classifier agreed with a separate Python implementation on all 84,931 inputs, including interrupted words, NULs, near misses and both halves of a vector. These tests use prevalidated ASCII. They do not exercise marker filtering, file access, Unicode validation, host isolation or an entire agent session.

Intel Xeon Platinum 8573C, CPU 2, four CPU quota, 16 GiB memory limit. Rust 1.100.1, GCC 14.2.0 and Clang 19.1.7 via Zig. The driver loaded all three implementations into one process and used the same input address. Three warmups per arm preceded 102 observations. Each of the six possible orders occurred 17 times, shuffled with a fixed seed. The two profiles were separate runs on shared hardware. Compare within a profile. Tail spread and the change in the leading implementation are reasons to repeat on target machines before a decision.

```sh
python3 -EsB scripts/bench_languages.py --cpu 2 --profile baseline --cpp avx2 --out baseline.json
python3 -EsB scripts/bench_languages.py --cpu 2 --profile native --cpp avx2 --out native.json
python3 -EsB scripts/audit_reader.py evidence/development/avx7-language*.json
```

The auditor checks the recorded schedules, counts, timings and summaries. It cannot establish authorship or prove observed verdicts after the fact. Run the benchmark for fresh validation.
