# Scanning credential-like words in 16-byte blocks

A word that is fully between two separators within a 16-byte block cannot reach the 20-byte credential threshold. Bolt now checks the complete word at the first separator in each block and carries the suffix from the last separator. It still inspects all control bytes and potential secrets, checks Unicode on the complete valid string, searches for the full sensitive marker set and accounts for words spanning pages. A compile-time assertion protects the relationship between block size and the shortest token rule. This block selection uses portable, safe Rust.

The [whole-command results](bulk-block.jsonl) cover generated files near 4 MiB, the two full source passes, new process startup and exit, rendering and reading the pipe. Both executables used the same Linux x86-64 release profile and warm filesystem cache. The control was `7147246`. The other executable included the block change and the same provider, checker rules and guest profile. Each condition started with one warmup then 100 randomly ordered pairs. The driver separately calculated the result, including UTF-8 page length or search byte and line. It required identical source identity and result across runs. All times are milliseconds.

| Work | Control p50 | Block p50 | Control p95 | Block p95 | Pairs faster |
| --- | ---: | ---: | ---: | ---: | ---: |
| Python page | 35.27 | 26.18 | 68.83 | 37.72 | 84 |
| Two TypeScript searches, including a miss | 35.42 | 26.28 | 55.25 | 43.40 | 87 |
| Page of mixed Unicode and ASCII | 53.30 | 39.53 | 93.45 | 65.27 | 88 |
| Page with long identifiers | 35.99 | 29.77 | 68.06 | 45.97 | 80 |

These are synthetic observations from one shared Linux machine. Input distribution and competing work affect both latency and tails. The experiment does not measure cold disks, other platforms, other harnesses, or time to an accepted change.

```sh
python3 scripts/bench_bulk.py CONTROL CANDIDATE --mib 4 --cycles 100 --out bulk.jsonl
python3 scripts/compare_releases.py CONTROL CANDIDATE --cycles 100 --case search --case reads --case large --out selected.jsonl
```

## Already selected source

The [smaller paired trials](word-small.jsonl) measured 100 pairs per operation on the same machine. Median full process time fell from 22.54 to 22.33 ms for the 61-file search, 15.60 to 15.45 ms for nine files and 16.30 to 15.47 ms for 128 KiB. The change affects source screening. The tool interval after sealing was mixed and the p95 of that interval for nine files rose from 4.18 to 5.89 ms.

A [fresh run](word-small-rep.jsonl) reversed that latter result, with the p95 of the nine-file tool interval falling from 4.34 to 3.86 ms. Its whole-process p95 increased from 26.23 to 26.79 ms while the median fell from 15.61 to 15.35 ms. The short-operation tail remains inconclusive. The primary evidence for this change is the full scan of larger files.

Unit tests exercise each of the 65,536 separator patterns in a block against the scalar token check with both full and split input. Controls exercise all ASCII values in every lane, selected multi-byte characters, marker overlaps, incomplete final characters, stale siblings and credential-like text after the requested excerpt. These controls support agreement on the tested cases. They cannot establish perfect secret detection.
