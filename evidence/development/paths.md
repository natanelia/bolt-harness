# File discovery on a live directory

25 December 2026 · Linux x86-64 · Development build · No model requests

A developer wants the paths matching `focus*` before opening any source. We generated a mixture of Python and TypeScript in directories of 64 files each. Each answer had to include every matching path in order. We checked a separate reference list, measured the cost of every page, rechecked all file contents outside the timed regions and rejected a change of executable or path identity.

## When a second page is needed

These [runs](../../scripts/bench_paths.py) used `bh` from `29aee92`, a static musl checkpoint release with a 64-name maximum. Each condition used a separate Codex server with one excluded warm-up and 100 randomized cycles. Times are p50 / p95 milliseconds. The ratio is the median of the 100 same-cycle Bolt / Codex times. A win counts the cycles where Bolt finished first against Codex.

| Files · matches | Bolt | Direct rg | Warm Codex running rg | Ratio | Wins |
| --- | ---: | ---: | ---: | ---: | ---: |
| [128 · 32](paths-128-32.jsonl) | 6.72 / 11.53 | 5.04 / 9.68 | 80.04 / 120.09 | 0.083 | 100 |
| [1,024 · 32](paths-1024-32.jsonl) | 8.13 / 13.05 | 7.06 / 12.20 | 85.20 / 143.50 | 0.089 | 100 |
| [8,192 · 64](paths-8192-64.jsonl) | 25.16 / 46.70 | 22.17 / 37.20 | 108.29 / 202.86 | 0.239 | 100 |
| [8,192 · 0](paths-8192-0.jsonl) | 24.83 / 43.20 | 23.12 / 36.33 | 116.80 / 167.85 | 0.216 | 100 |
| [8,192 · 256](paths-8192-256.jsonl) | 120.10 / 165.62 | 25.38 / 40.52 | 119.19 / 197.02 | 0.987 | 53 |

Returning 256 names took **four Bolt processes**. Each page rechecked the full selection against the original path revision. The other tools supplied all the names with one request. The paired ratio and win count show no clear advantage at this size. Direct ripgrep had the lowest median in every condition.

## One larger bounded page

In a [fresh comparison](wide-8192-256.jsonl), we varied the page limit on a single build from `4b740ae`. All 256 names from 8,192 files fit the 32 KiB path budget. Each cycle produced the same ordered answer four times. The driver checked every page, revalidated the full revision and charged each process from invocation through reply decoding.

| Request | p50 ms | p95 ms |
| --- | ---: | ---: |
| Bolt, `--limit 256` | 22.18 | 31.44 |
| Bolt, four pages of 64 | 90.04 | 108.84 |
| Codex command using ripgrep | 89.77 | 140.69 |
| Direct ripgrep | 17.62 | 21.93 |

The one-page call finished first against the four-page control and Codex in all 100 cycles. The median paired time ratios were 0.249 and 0.246 respectively. Direct ripgrep won 89/100 against the single page. Server startup took 475 ms separately. The comparison establishes a benefit for a bounded batch of short paths on this fixture. Longer names can require additional pages. The 32-name default is unchanged.

```sh
python3 scripts/bench_paths.py "$BH" --files 8192 --matches 256 --cycles 100 \
  --codex "$CODEX" --page 256 --control-page 64 --out results.jsonl
python3 scripts/bench_paths.py --audit results.jsonl
```

## Interpretation

Bolt did two directory walks with path, identity, mode, filter and omission checks on every request. No file contents were read by `bh files`. A live listing cannot serve as a content pin or a point-in-time snapshot. Both ripgrep controls used the same version 15.2.0 executable, one thread, no ignore processing, hidden entries included and a single positive glob. They returned the selected names without a revision. The script normalized the leading `./` and sorted the ripgrep answers. Each measurement includes decoding and assembling the result. The empty control required ripgrep's no-match status.

The Codex CLI 0.172.0-alpha.2 app server used a disposable profile, local `command/exec` and a read-only command policy with networking disabled. Startup times were 601, 650, 432, 466 and 620 ms respectively, charged separately in the raw data. This measures one supported local command path. Authentication, planning, provider time and patch quality are outside these samples. The warmed machine was a shared Intel Xeon Platinum 8573C under a four-core quota. The logs include host pressure, workload identity and executable digests. Use `python3 scripts/bench_paths.py --audit FILE` to validate order, results and summary arithmetic. The original measurement driver is at `7aeb9a7`.
