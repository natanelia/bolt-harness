# Complete reads of multilingual source

24 December 2026 · Linux x86-64 6.18.64 · Xeon Platinum 8573C VM · rustc 1.100.1 (LLVM 23.1.5)

A single non-ASCII character used to force a scalar pass through up to 64 KiB of text. The updated scanner checks 16 possible character starts at a time on validated UTF-8 and only examines the third byte for relevant sequences. It trims a possible partial final character before validating the entire chunk. It still checks every byte, including controls, sensitive markers and word boundaries outside the returned page. Tests compare all 1,112,064 valid Unicode scalar values against the original display rules in full blocks. They also check restricted characters at different alignments, every two-byte input and split multibyte values at live read boundaries.

Both arms used static musl release builds with the checkpoint feature. The control was built at `5b53d18`. The driver checked exact results, one terminal event, revision agreement and no state writes. Each row covers two randomized runs of 100 pairs on warm files of approximately 4 MiB, following one warmup per arm. The repeat ran pinned to CPU 2. Numbers are wall milliseconds, **control / updated**, including process startup, input screening, two passes over the selection, output and exit. TypeScript searches for one present and one absent literal. The other rows return up to 12 KiB. The Python tools workload uses repeated local scripts. All other inputs are generated.

| Workload | Median | p95 | Repeat median | Repeat p95 | Faster pairs of 200 |
| --- | ---: | ---: | ---: | ---: | ---: |
| python | 19.65 / 19.93 | 24.24 / 25.49 | 17.00 / 17.24 | 22.63 / 23.28 | 105 |
| typescript | 19.28 / 19.72 | 25.65 / 32.36 | 17.15 / 17.63 | 22.51 / 24.10 | 77 |
| mixed | 35.03 / 24.55 | 49.98 / 35.31 | 30.46 / 20.72 | 46.19 / 27.39 | 196 |
| identifier | 18.67 / 19.28 | 26.44 / 26.76 | 16.42 / 16.35 | 22.50 / 20.33 | 101 |
| cjk | 33.95 / 25.50 | 52.15 / 36.87 | 29.86 / 22.37 | 36.95 / 28.71 | 191 |
| arabic | 35.62 / 25.66 | 43.36 / 36.21 | 30.30 / 21.85 | 39.35 / 30.14 | 190 |
| symbols | 40.47 / 28.17 | 56.62 / 37.22 | 35.27 / 23.91 | 42.15 / 34.77 | 194 |
| sparse | 33.31 / 21.15 | 42.68 / 28.25 | 28.95 / 18.13 | 39.20 / 25.04 | 197 |
| python_tools | 22.39 / 22.10 | 28.99 / 28.12 | 19.27 / 19.39 | 26.64 / 24.83 | 99 |
| punctuation | 20.48 / 20.83 | 29.54 / 28.46 | 17.68 / 18.12 | 23.95 / 23.44 | 86 |
| dense | 21.84 / 21.99 | 33.66 / 27.83 | 19.15 / 18.98 | 28.71 / 24.76 | 110 |

The updated build was faster in 968 of 1,000 multilingual pairs. For mixed text the pinned median first pass fell from 21.57 to 12.10 ms and the second pass from 4.67 to 4.48 ms. Both the median and the p95 of TypeScript search increased in both runs, even though that input never takes the Unicode fallback. Its pinned child CPU p95 was 21.00 / 21.21 ms. The repeated scripts and other ASCII results varied. File types, CPU scheduling and cache state matter. This trial concerns a local operation. It does not establish an overall advantage for any agent or language or qualify an efficiency default.

[First measurements](unicode-full.jsonl) · [Pinned repeat](unicode-repeat.jsonl)

```sh
python3 scripts/bench_bulk.py CONTROL CANDIDATE --mib 4 --cycles 100 --mixed-inputs --unicode-inputs --out full.jsonl
taskset -c 2 python3 scripts/bench_bulk.py CONTROL CANDIDATE --mib 4 --cycles 100 --mixed-inputs --unicode-inputs --out repeat.jsonl
```

### Focused repeat of ASCII controls

A [further 500 randomized pairs per case](unicode-ascii.jsonl) on CPU 2 used the same binaries. TypeScript search measured 17.72 / 17.75 ms median, 27.15 / 26.32 ms p95 and 16.02 / 16.04 ms median child CPU, with 245 faster pairs. Punctuation measured 18.15 / 18.31 ms median and 26.44 / 26.50 ms p95, with 241 faster pairs. The larger sample did not reproduce the earlier size of the TypeScript slowdown. These noisy controls cannot establish equivalence or an ASCII improvement.

```sh
taskset -c 2 python3 scripts/bench_bulk.py CONTROL CANDIDATE --mib 4 --cycles 500 --case typescript --case punctuation --out ascii.jsonl
```
