# Reducing work in source screening

On one Linux x86-64 host, the revised scanner won 1,807 of 3,000 randomized pairs against the [previous word classifier](avx2.md). Total time for 1,500 measured commands fell from 54.50 to 51.11 seconds in the first run and from 42.23 to 39.40 seconds with both arms restricted to CPU 2. Child CPU totals fell from 51.40 to 47.80 seconds and 38.10 to 35.79 seconds. Every measured page, hit, source identity and output digest matched.

Each row gives control / candidate times in milliseconds, for 100 measured pairs per run. The TypeScript case runs a two-literal search. The rest page the first 12 KiB after checking the whole file twice. Each file is about 4 MiB. Python tools repeats six of Bolt's own scripts. The other inputs are generated. Higher p95 values on some inputs matter, including the mixed and symbol cases on CPU 2. Fragment-heavy pages sometimes took longer. Background contention differed across the runs. Compare within each pair.

| Input | Median | p95 | Pinned median | Pinned p95 | Faster of 200 |
|---|---:|---:|---:|---:|---:|
| Python | 28.26 / 26.82 | 50.63 / 50.87 | 23.05 / 21.78 | 35.24 / 29.04 | 127 |
| Typescript | 28.92 / 28.12 | 53.28 / 55.06 | 24.32 / 22.43 | 35.21 / 35.53 | 113 |
| Mixed | 35.97 / 31.31 | 70.36 / 53.58 | 28.25 / 26.98 | 39.88 / 45.88 | 126 |
| Identifier | 27.98 / 25.48 | 57.81 / 43.93 | 22.48 / 21.89 | 33.31 / 32.18 | 122 |
| Cjk | 39.60 / 35.19 | 74.02 / 64.52 | 32.44 / 29.55 | 39.29 / 41.03 | 138 |
| Arabic | 35.09 / 35.60 | 56.55 / 61.00 | 29.19 / 27.99 | 37.68 / 39.96 | 110 |
| Symbols | 39.63 / 37.51 | 73.05 / 66.41 | 32.35 / 31.07 | 42.27 / 46.15 | 100 |
| Sparse | 30.27 / 31.09 | 55.79 / 52.60 | 25.19 / 25.11 | 35.56 / 33.76 | 98 |
| Fragments | 29.66 / 29.31 | 53.97 / 58.70 | 24.31 / 24.92 | 35.21 / 32.77 | 91 |
| Repeated | 27.21 / 26.43 | 57.47 / 63.39 | 22.30 / 22.62 | 35.61 / 30.56 | 112 |
| Lookalikes | 31.10 / 31.33 | 49.85 / 51.77 | 25.58 / 23.97 | 39.91 / 31.47 | 107 |
| Prefixes | 37.32 / 34.61 | 73.69 / 54.25 | 30.65 / 27.98 | 45.14 / 38.81 | 126 |
| Python tools | 33.22 / 27.53 | 59.17 / 43.22 | 26.42 / 22.46 | 38.82 / 29.79 | 159 |
| Punctuation | 28.48 / 28.16 | 58.67 / 57.65 | 23.13 / 21.84 | 34.63 / 30.74 | 124 |
| Dense | 31.85 / 25.96 | 57.49 / 44.75 | 26.46 / 22.06 | 36.43 / 35.48 | 154 |

## Why this changed

Every literal privacy rule needs a particular four-byte fragment. For blocks large enough for AVX2, each byte contributes its low four bits to a table. This preserves ASCII case folding and can produce extra candidates. An exact comparison against the full rule still decides every match. A compile-time guard requires each rule to be covered. Dense candidates switch back to the portable check with an overlap to protect matches crossing the boundary. The portable path also covers short inputs, other architectures and x86-64 CPUs without AVX2.

The [first](frag-full.jsonl) and [repeated](frag-repeat.jsonl) trials of `f99fd6b` found extra work in repeated TypeScript annotations. The `mber` in `number` passed the initial filter. The TypeScript median moved from 27.21 to 29.00 and 26.26 to 26.88 ms. Changing the grouping removed these candidates. A small offline search penalized the number of accepted four-nibble patterns and their frequency in Rust source. The fixed table went from 33 to 24 patterns. A [separate recount](marker-work.json) on `32ada2e` found 1,510 to 353 candidate positions across 78 Rust files, and 1,610 to 983 on 130 Python files. The search used the Rust counts to select patterns. The Python counts were diagnostic. This recount ignores early termination, fallback work and the overlap of vector loads. It measures filter selectivity only.

The main experiment compares `883684c` with `42eea7f`. Both are release builds for Linux musl with the checkpoint feature on an Intel Xeon Platinum 8573C under Linux 6.18.64. The executable grew by 4,896 bytes. Each arm has one warm-up per case. Every independent command includes process startup, two source passes, rendering and pipe reads. All cases used a warm filesystem cache. No provider, guest or repository code ran. These are component measurements, with no inference about human review or end-to-end acceptance.

## Reproduce

[Ordinary affinity](marked-full.jsonl) and [fixed CPU](marked-repeat.jsonl) retain the individual observations, binary identities and environment counters. Run from the repository root with the two binaries and an unused output directory.

```sh
python3 -EsB scripts/bench_bulk.py CONTROL CANDIDATE --cycles 100 --mib 4 --mixed-inputs --unicode-inputs --marker-inputs --out free.jsonl
taskset -c 2 python3 -EsB scripts/bench_bulk.py CONTROL CANDIDATE --cycles 100 --mib 4 --mixed-inputs --unicode-inputs --marker-inputs --out fixed.jsonl
python3 -EsB scripts/audit_reader.py evidence/development/{frag,marked}-{full,repeat}.jsonl

archive=$(mktemp -d)
git archive 32ada2e src scripts | tar -xf - -C "$archive"
file=src/source/disclosure/markers_x86.rs
git show f99fd6b:$file > "$archive/old.rs"
python3 -EsB experiments/search/marker_work.py "$archive" "$archive/old.rs" "$archive/$file"
```
