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
