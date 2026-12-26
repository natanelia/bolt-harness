# Keep the current 64 KiB page

The [isolated benchmark](../feeds.md) found savings in the first pass over large files. These whole-command results include both passes, launch, delivery and exit. **Neither candidate meets the promotion criterion.** Both lowered the median at 32 MiB on both CPUs. The reductions ranged from 3.9% to 7.4%. In the first series, p95 rose by 56.5% with 48 KiB and 17.2% with 64 KiB fresh reads. The second series showed a different tail. We kept the release reader.

The [48 KiB patch](../../../../experiments/search/aligned48.patch) reads smaller fresh chunks within the original 64 KiB allocation. The [64 KiB patch](../../../../experiments/search/aligned64.patch) adds 262 bytes to hold the maximum overlap, allowing up to 64 KiB of **new** bytes. Both use the original content identities, pair of walks, matchers, screening and checks. Only the first pass over standalone files of at least 1 MiB changes its read lengths. Verification already has no overlap. The compiled control was byte-identical to the Linux x86-64 alpha.7 package.

## Same eight line ranges, 2,048 bytes total

Each row links to 100 randomized pairs after excluding one warm-up pair. Times are wall p50 / p95 in milliseconds and memory is median process high-water RSS in KiB. Each arm runs a fresh process. A win means the trial finished first in that pair.

| CPU | Fresh KiB | File KiB | Control ms | Trial ms | Wins | RSS control → trial |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2 | 48 | [1,023](a48/ranges-1023.jsonl) | 5.020 / 7.477 | 5.103 / 7.267 | 38 | 2,896 → 2,896 |
| 2 | 48 | [1,024](a48/ranges-1024.jsonl) | 3.862 / 6.390 | 3.814 / 5.812 | 52 | 2,900 → 2,900 |
| 2 | 48 | [4,096](a48/ranges-4096.jsonl) | 7.627 / 11.243 | 7.387 / 10.504 | 62 | 3,024 → 3,024 |
| 2 | 48 | [32,768](a48/ranges-32768.jsonl) | 50.513 / 84.269 | 47.748 / 131.898 | 64 | 2,952 → 2,952 |
| 2 | 64 | [1,023](a64/ranges-1023.jsonl) | 5.296 / 7.364 | 5.340 / 8.004 | 48 | 2,896 → 2,776 |
| 2 | 64 | [1,024](a64/ranges-1024.jsonl) | 3.978 / 5.640 | 3.707 / 5.466 | 54 | 2,904 → 2,900 |
| 2 | 64 | [4,096](a64/ranges-4096.jsonl) | 7.845 / 12.287 | 7.195 / 9.910 | 67 | 3,028 → 3,026 |
| 2 | 64 | [32,768](a64/ranges-32768.jsonl) | 50.875 / 74.210 | 48.914 / 86.968 | 63 | 3,028 → 2,952 |
| 3 | 48 | [4,096](a48-rep/ranges-4096.jsonl) | 7.314 / 10.988 | 7.564 / 12.429 | 49 | 3,028 → 3,024 |
| 3 | 48 | [32,768](a48-rep/ranges-32768.jsonl) | 53.205 / 73.073 | 49.872 / 62.964 | 72 | 2,952 → 2,990 |
| 3 | 64 | [4,096](a64-rep/ranges-4096.jsonl) | 9.451 / 12.715 | 9.067 / 12.339 | 58 | 3,028 → 3,028 |
| 3 | 64 | [32,768](a64-rep/ranges-32768.jsonl) | 51.148 / 62.396 | 47.388 / 64.516 | 74 | 2,952 → 3,028 |

Each candidate has a distinct control series. Each condition reuses seed 778943, with the candidate first in 44 measured rounds. CPU assignments in the table come from the invocations. The raw headers omit affinity. In the initial 32 MiB series, 48 KiB reads increased total elapsed time by 4.3% despite the lower median. On the second CPU the same variant reduced total time by 6.7%. The two sets of observations came from a shared Linux x86-64 Intel Xeon Platinum 8573C host on 26 December 2026, with warm files and periodic terminal retention tasks. Process timing and CPU counters include startup, output handling and exit. CPU affinity selects a logical CPU without reserving it. The 1,023 KiB control exercises the unchanged path. Its differences are a reminder that these runs include scheduling effects and variations in code layout. The 1,200 pairs cover generated files on one machine. They cannot establish confidence bounds across developers, projects or hardware.

The [separate 114-case comparison](../../../../experiments/search/large_read_edges.py) uses 34 generated inputs. Each run checked expected byte ranges, line numbers, hits, legacy identities and treatment of malformed or withheld inputs. Other than timers, all fields had to match between the two builds. [48 KiB](a48/edges.json) · [64 KiB](a64/edges.json) · [repeat 48](a48-rep/edges.json) · [repeat 64](a64-rep/edges.json). Each returned 70 answers, 38 blocks, four stale outcomes, one exhausted limit and one partial result. This is evidence for the exercised cases.

## Repeat on Linux

Build clean copies of `dc22f74` with Rust 1.100.1 and Zig 0.14.1. Apply only the named patch to each trial using `git apply`. Use the following command for each build, storing the executables separately.

```sh
cargo zigbuild --offline --locked --release --bin bh --features checkpoint --target x86_64-unknown-linux-musl -j 3
```

Set `CONTROL` and `TRIAL` to absolute paths. Use a fresh output file per condition. The primary series used CPU 2 and file sizes of 32,768, 4,096, 1,024 and 1,023 KiB. The second used CPU 3 at 32,768 and 4,096 KiB.

```sh
python3 -ISB experiments/search/large_read_edges.py "$CONTROL" "$TRIAL"
taskset -c 2 python3 -EsB scripts/bench_ranges.py "$TRIAL" --control "$CONTROL" --kib 32768 --cycles 100 --out trial.jsonl
for run in evidence/development/large-file/alignment/*/ranges-*.jsonl
do
  python3 -EsB scripts/bench_ranges.py --audit "$run"
done
```
