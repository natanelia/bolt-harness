# Does parallel reading help a directory search?

The [candidate](window/reader.patch) was faster on this tree, with higher CPU and peak memory. **Keep the current serial reader.** Compare to the [predeclared questions and limits](../../AFTER_ALPHA8.md). These measurements cannot establish a default across projects.

## What changed

On an eligible flat directory the controller keeps scanning early files while one scoped worker reads a later window into a 512 KiB buffer. Earlier files must still be processed first. A later bad path must never displace an earlier invalid file. The controller reserves space for both parts, checks an upper bound for earlier files and falls back on uncertainty. It checks all bodies and repeats the live pass. There is no persistent index.

The [bounded model](model/README.md) illustrates two counterexamples for an unguarded candidate near the byte limit. The trial includes a prefix admission check for stable trees. It uses observed lengths for that decision. A writer can change a length after inspection. The observations do not justify an early read under a hard aggregate limit on a moving tree.

## Paired findings

[19 checks](window/valid.json) agreed with the alpha.8 release. These include nonmatching files, line boundaries, hit order, counts, aliases and a changed selection. The [candidate build](window/record.json) matches its [source fingerprint](window/bound.json). Both arms use the same synthetic inputs, Linux x86-64, warm files, Intel Xeon Platinum 8573C, CPU affinity 2 and 3, four-CPU quota on a shared host. There is a separate [two-round pilot](window/demo.jsonl). For each measured condition, one warm-up precedes 100 paired rounds. Order is balanced for four terms and shuffled with a fixed seed for eight. No model or network.

| 8,192 files at 512 bytes | Serial p50 / p95 | Worker p50 / p95 | Paired p50 ratio |
| --- | ---: | ---: | ---: |
| [Four terms in a terminal](window/grouped.jsonl), ms | 149.07 / 200.86 | 124.65 / 177.29 | 0.848 |
| Fresh command, four terms, ms | 149.24 / 204.28 | 124.98 / 197.11 | 0.842 |
| Fresh command CPU, ms | 148.73 / 201.28 | 178.43 / 222.71 | 1.212 |
| Terminal PSS after the command, KiB | 3,136 / 3,136 | 3,276 / 3,276 | 1.045 |
| [Eight terms, fresh command](window/tree-small.jsonl), ms | 161.34 / 239.22 | 141.45 / 192.43 | 0.840 |
| Eight terms, child peak RSS, KiB | 2,956 / 2,960 | 3,804 / 3,812 | 1.287 |

The terminal gained 21.79 ms at the median of 100 within-pair differences, winning 91 times. The separate eight-term run shows an 848 KiB higher child peak. The grouped fresh command used 30.47 ms more CPU at the paired median. Observed kernel CPU increased by 24.86 ms, without identifying a particular system call. See [order effects and counters](window/summary-8192.txt).

The 1,024-file control stays serial. With [four terms over 4 MiB](window/serial.jsonl) its terminal p50 ratio was 1.037 and p95 rose from 44.45 to 48.61 ms. The separate [eight-term control](window/tree-serial.jsonl) covers just 512 KiB. See the [separate summaries](window/summary-1024.txt). A noisy fallback is another reason to avoid extrapolation.

## Reproduce

Run from a trusted Bolt source tree with Python 3.11 or later. These commands read stored observations only.

```sh
D=experiments/search/leaf-window
R=$D/window
SHA=9abaccc7fc0a2968f27c00a164ea70d74f192d56b31f4aa23bd347d02bb24e9c
python3 -ISB "$D/test_report.py"
python3 -ISB "$D/report.py" "$R/valid.json" "$R/grouped.jsonl" "$R/tree-small.jsonl" --candidate-sha256 "$SHA"
python3 -ISB "$D/report.py" "$R/valid.json" "$R/serial.jsonl" "$R/tree-serial.jsonl" --candidate-sha256 "$SHA"
```

For a fresh candidate use a disposable tree at the commit in `record.json`, apply `reader.patch`, then compile using a fresh Cargo target with Rust 1.100.1 and Zig 0.14.1. The recorded build used `cargo-zigbuild rustc --bin bh --offline --locked --release --target x86_64-unknown-linux-musl --features checkpoint -- --emit=llvm-ir`. Compare with the archived Linux alpha.8 executable. Set `OLD` and `NEW` to their absolute paths. Run from this source root.

```sh
taskset -c 2,3 python3 -ISB "$D/check_leaf_window.py" "$OLD" "$NEW" --out checks.json
taskset -c 2,3 python3 -ISB "$D/paired_directory.py" "$OLD" "$NEW" --files 8192 --cycles 100 --out fresh.jsonl
taskset -c 2,3 python3 -EsB scripts/bench_tree.py "$NEW" --control "$OLD" --flat --counters --files 8192 --width 512 --cycles 100 --out peak.jsonl
```
