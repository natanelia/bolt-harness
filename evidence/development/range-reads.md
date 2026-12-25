# Eight distant excerpts from a single file

A single `bh read events.ts --lines 1-4,...` was faster than eight separate revision-pinned reads across the three measured sizes. Against a warm Codex command, the advantage disappeared on the largest file. Direct `sed` was faster at the median for all four sizes.

The Linux experiment used `5756566` (Rust, static musl checkpoint release) and Codex CLI `0.172.0-alpha.2`. Each run collected eight four-line ranges spread from the first to the last line of a generated TypeScript file. The driver independently generated and compared all 2,048 expected bytes. It also checked each Bolt path, line number, byte offset, length and full-file revision.

| Source and raw samples | Bolt grouped p50 / p95 ms | Bolt separate p50 / p95 ms | Warm Codex p50 / p95 ms | Direct sed p50 / p95 ms | Grouped Bolt faster than Codex | Median paired Bolt / Codex |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [128 KiB](ranges-128.jsonl) | 6.72 / 12.53 | 51.19 / 89.86 | 87.32 / 141.33 | 4.59 / 9.74 | 100/100 | 0.072 |
| [2 MiB](ranges-2048.jsonl) | 21.35 / 42.56 | 170.57 / 261.32 | 116.59 / 234.97 | 11.50 / 22.09 | 99/100 | 0.183 |
| [8 MiB](ranges-8192.jsonl) | 77.59 / 117.19 | 604.33 / 825.94 | 159.39 / 256.83 | 35.33 / 65.26 | 98/100 | 0.482 |
| [32 MiB](ranges-32768.jsonl) | 171.51 / 286.69 | unmeasured | 177.01 / 280.81 | 78.66 / 144.42 | 40/100 | 1.041 |

**Why the two medians at 32 MiB give a different impression.** The median of the 100 within-cycle ratios was 1.041. Dividing the two independently ranked medians gives 0.969. Latency varied across this shared machine. Bolt lost 60 comparisons and had higher p95. The data do not establish an advantage at 32 MiB.

## What each interval covers

- Each Bolt arm started a fresh process for each request, parsed JSON, extracted the selected text, screened the complete file and reopened the file to recheck its contents. The separate arm knew the exact byte lengths up front. Seven requests carried the first request's revision. The 32 MiB condition omitted the eight-process arm.
- The documented Codex app-server `command/exec` endpoint received one direct executable call with all eight `sed` ranges. It used a disposable profile, a read-only policy and disabled command networking. No shell, model, subscription or project was used. The warm request includes transport and reply decoding. One-time startup of 641, 484, 586 and 641 ms respectively was measured separately. Direct `sed` ran the same command in a new process. These two arms provide the selected bytes without Bolt's disclosure and independent revision checks.
- At 32 MiB Bolt reported 106.0 ms median to first observation and 59.2 ms for rechecking. Individual medians do not sum to whole-run medians. Removing the independent comparison would change the contract.
- On 25 December 2026 each size had one excluded warm-up per arm and 100 measured pairs, with randomized arm order. Each condition reused one file with warm caches on a shared x86-64 Xeon Platinum 8573C under a four-core quota. The samples include pressure and executable hashes. Rank p50 and p95 are calculated within each arm. Different size runs had different ambient load.
- These measurements concern a particular local tool interface and a generated input distribution. They do not measure model inference, end-to-end issue resolution, memory pressure on developer machines or human review.

## Reproduce

```sh
python3 scripts/bench_ranges.py /absolute/bh --codex /absolute/codex --kib 128 --cycles 100 --out ranges.jsonl
python3 scripts/bench_ranges.py /absolute/bh --codex /absolute/codex --kib 32768 --cycles 100 --no-serial --out large.jsonl
python3 scripts/bench_ranges.py --audit evidence/development/ranges-8192.jsonl
```

The [driver](../../scripts/bench_ranges.py) also runs without `--codex`. The offline audit checks the generated fixture and selection, arm order, sample counts, reported revision consistency and summary. Full byte equality runs during collection.

## Separate worker for hashing

The serial reader stays in production. A follow-up experiment moved SHA-256 updates for the first walk to one scoped worker. Two reusable 64 KiB buffers passed through bounded channels in order. The calling thread continued to screen, locate and assemble excerpts. The independent second read remained serial. Both implementations produced the same complete revision and exact excerpts for every trial. A separate set of 27 paired checks included split UTF-8, boundary lengths, rejected input and a match near the end.

Each entry is the **serial / worker** measurement from a new Linux process. Each run randomized 100 pairs after warming both executables. The C++23 `wait4` launcher measured from fork to exit. This excludes the parent’s parsing and avoids attributing Python’s own high-water mark to the command. The driver checked the answers after each exit.

| Fixture | p50 ms | p95 ms | Median CPU ms | Median peak RSS KiB | Median voluntary switches | Faster with worker |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [32 MiB](flow-32.jsonl) | 188.68 / 302.01 | 351.21 / 458.25 | 186.58 / 170.60 | 3,732 / 3,844 | 5 / 970.5 | 8/100 |
| [8 MiB](flow-8.jsonl) | 56.53 / 79.67 | 96.58 / 113.43 | 54.33 / 48.42 | 3,712 / 3,824 | 5 / 245.5 | 13/100 |

The 32 MiB run used normal affinity. The second run used `taskset -c 2,3`. The first pass was typically slower with the worker and the extra context switches were substantial. Lower median CPU time did not offset the delay. The host was shared, the worker's contribution to each wait is unknown, and direct comparisons across separate runs are weak.

Rebuild `29aee92` for the serial control and `7aeb9a7` with the [experiment patch](reader-pipeline.patch) for the trial. Both source trees have identical build inputs before applying the patch. The trial scan file after applying it has SHA-256 `a3aee83f9bf568c53e02b902d09bd05b8e36fa0d6f697fe45d25560463a16194`. Use separate disposable copies and the x86-64 musl release profile with `checkpoint`. Run the driver from `9a294b8` or later.

```sh
python3 scripts/bench_ranges.py "$TRIAL" --control "$SERIAL" --kib 32768 --cycles 100 --out flow.jsonl
python3 scripts/bench_ranges.py --audit flow.jsonl
```

## Larger batches for the first pass

A [second experiment](../../experiments/search/ordered-batch.patch) changed only how often the reader passes bytes to a scoped hashing thread. Two 896 KiB batches replace handoffs on every 64 KiB page. Search, screening and the independent second walk still use the existing windows. Both builds produced the [same results on 38 checks](batch-parity.json), including cross-page UTF-8, partial final batches, stale inputs and denied reads.

Each cell is serial → worker. Linux x86-64 on a shared Xeon Platinum 8573C, one warm-up per arm, 100 randomized pairs per size. The latency percentiles use the driver's nearest ranks. The process counters use medians across the same trials. The fixtures request eight exact ranges.

| Input | Process p50 ms | Process p95 ms | Voluntary switches | Peak RSS KiB | Worker wins |
| --- | ---: | ---: | ---: | ---: | ---: |
| [8 MiB](batch-8.jsonl) | 42.52 → 44.05 | 89.40 → 72.16 | 5 → 22 | 4,068 → 5,048 | 48/100 |
| [32 MiB](batch-32.jsonl) | 143.19 → 147.30 | 193.42 → 219.48 | 5 → 71 | 4,068 → 5,048 | 45/100 |

The worker incurred far fewer handoffs than the earlier two-page trial. It still cost about 980 KiB of extra resident memory and lost both medians. Only the smaller p95 improved. Keep the serial implementation. The OS counters describe individual child processes. Host load, processor placement and compiler layout can affect these samples. Compare only the paired arms within each row.

For the control use `bac88c6`. The trial starts at `4102b49`, which has identical build inputs. Apply the patch to a disposable copy. Its `src/source/scan.rs` SHA-256 is `3587cc8a25732c91e227c0c8755e9c0d91a42ce3961d4d4908454c56f866857e`. Build both for `x86_64-unknown-linux-musl` in release mode with `checkpoint`.

```sh
python3 experiments/search/equal_read.py "$SERIAL" "$TRIAL" --out equal.json
python3 scripts/bench_ranges.py "$TRIAL" --control "$SERIAL" --kib 32768 --cycles 100 --out big.jsonl
python3 scripts/bench_ranges.py "$TRIAL" --control "$SERIAL" --kib 8192 --cycles 100 --out small.jsonl
python3 scripts/bench_ranges.py --audit evidence/development/batch-32.jsonl
python3 scripts/bench_ranges.py --audit evidence/development/batch-8.jsonl
```
