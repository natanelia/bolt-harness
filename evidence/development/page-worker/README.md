# Keep each file on one thread

The [two-page worker](../../../experiments/search/page-worker.patch) consumed fresh source bytes while the calling thread screened and searched the next 64 KiB window. It won 59 of 500 pairs on the range reads that activated it. At 32 MiB the median number of voluntary context switches rose from 5 to 1,010. More switches accompanied a slower first pass and more CPU time. The independent second pass still ran serially. The controller now uses the original single buffer.

## Eight ranges in one command

Linux x86-64, Intel Xeon Platinum 8573C VM, four-CPU quota, 16 GiB, 26 December 2026. The [control](../engine/00b09f3.jsonl) and [trial](1ac870c.jsonl) are Rust 1.100.1 checkpoint releases. The [driver](../../../scripts/bench_ranges.py) shuffled the arms within each pair, checked exact text, locations and revisions and measured a fresh process to exit against warm files. Each row has one excluded warm-up per arm followed by 100 pairs. The final two rows restricted both processes to logical CPUs 2 and 3. These processors were shared with the host.

| Input | Control ms, p50 / p95 | Trial ms, p50 / p95 | CPU ms, p50 | Trial wins |
| --- | ---: | ---: | ---: | ---: |
| [128 KiB, inactive](pipe-r12-128.jsonl) | 4.60 / 12.89 | 4.31 / 9.50 | 3.79 → 3.58 | 61 |
| [2 MiB, inactive](pipe-r12-2048.jsonl) | 9.83 / 19.58 | 9.93 / 16.34 | 9.24 → 9.35 | 50 |
| [4 MiB](pipe-r12-4096.jsonl) | 18.33 / 41.77 | 26.12 / 55.21 | 17.41 → 19.85 | 17 |
| [8 MiB](pipe-r12-8192.jsonl) | 32.07 / 51.06 | 44.35 / 75.19 | 31.68 → 35.02 | 15 |
| [32 MiB](pipe-r12-32768.jsonl) | 102.03 / 130.51 | 140.36 / 174.88 | 101.37 → 109.71 | 4 |
| [4 MiB, fixed](pipe2-r12-4096.jsonl) | 14.74 / 18.89 | 20.27 / 27.92 | 14.06 → 15.45 | 17 |
| [32 MiB, fixed](pipe2-r12-32768.jsonl) | 108.17 / 176.69 | 153.65 / 281.37 | 107.73 → 112.92 | 6 |

Median Linux child peak RSS was 5,820 KiB for the control and 5,796–5,800 KiB for the trial. That counter includes code and stacks. It does not establish an allocation saving. The additional buffer cost 64 KiB of capacity, and the executable grew by 46,464 bytes.

## Reads and search on different contents

[A separate 700 pairs](bulk-pipe-r12-8.jsonl) used approximately 8 MiB of Python, TypeScript, mixed Unicode, punctuation, CJK and two sets of near matches for protected text. The worker won 159 pairs. All seven median wall times increased. Python rose from 28.57 to 40.26 ms and TypeScript search rose from 28.83 to 39.04 ms. These timings include the whole local command. They omit model, guest and reviewer time.

The [bounded handoff model](../../../formal/OrderedPages.tla) checks ordering, overlap, errors and release. It makes no scheduling or performance prediction. All recorded trials completed with identical results between arms.

```sh
for f in evidence/development/page-worker/pipe*.jsonl; do
    python3 -EsB scripts/bench_ranges.py --audit "$f"
done
python3 -EsB scripts/audit_reader.py evidence/development/page-worker/bulk-pipe-r12-8.jsonl
```
