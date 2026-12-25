# Rechecking the next terminal page

25 December 2026 · Linux x86-64 · 300 paired three-page reads

Run `/view events.ts` and then `/more` twice in a live terminal with one approved file. The old release build (`4b740ae`) reopened and read the whole file twice on every command. The follow-up build (`c015f2c`) did the same for the first page. For each continuation it reopened and screened the whole file once, compared that input against the trusted revision from the previous command and checked permission before display. No file content survives in the cursor. CLI revision arguments cannot enable this path.

## Results

Each column of times shows baseline / follow-up, in milliseconds. A cycle total sums three sequential command intervals within a single terminal. The ratio is the median within-cycle follow-up time divided by baseline time, with one ratio per pair.

| Source and raw samples | First page p50 | Second p50 | Third p50 | Total p50 | Total p95 | Total ratio | Faster cycles |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [128 KiB](more-128.jsonl) | 3.23 / 2.93 | 3.07 / 2.46 | 2.98 / 2.50 | 9.82 / 8.75 | 16.35 / 14.89 | 0.878 | 64/100 |
| [8 MiB](more-8192.jsonl) | 41.49 / 42.88 | 39.16 / 26.03 | 38.75 / 25.49 | 123.67 / 95.44 | 166.09 / 139.20 | 0.783 | 90/100 |
| [32 MiB](more-32768.jsonl) | 152.84 / 161.95 | 139.40 / 93.65 | 139.45 / 91.70 | 440.41 / 354.46 | 591.38 / 428.04 | 0.792 | 93/100 |

For the two later commands together the median paired ratios were 0.922, 0.663 and 0.653. For the first command they were 0.957, 1.004 and 1.048. **A first-page speedup has not been established.** The larger single-file cases still require a complete recheck on each new request. If several ranges are known in advance, [requesting them together](range-reads.md) avoids those extra rounds.

| Source | Median bytes read per cycle | Median prompt PSS KiB | Highest sampled prompt PSS KiB |
| --- | ---: | ---: | ---: |
| 128 KiB | 799,771 / 537,627 | 3,742 / 3,748 | 3,764 / 3,760 |
| 8 MiB | 50,344,987 / 33,567,771 | 3,742 / 3,756 | 3,764 / 3,768 |
| 32 MiB | 201,339,931 / 134,231,067 | 3,738 / 3,752 | 3,760 / 3,764 |

The Linux `rchar` counter covers all descriptors, including terminal input and admission checks. The median difference is exactly two file lengths. These are process reads from a warm filesystem. Physical storage traffic was not measured. PSS was sampled at the prompt after page three, with one process of each build present. This can miss transient peaks. Each prompt sample had three open descriptors.

## Method and limits

The [driver](../../scripts/bench_more.py) opened two independent plain-mode pseudoterminals for each size. It generated a fixed-width TypeScript file, checked all three 12 KiB excerpts against independently calculated source positions, and required equal hashes of the complete terminal replies across builds and cycles. Each command interval begins at submission and ends on receipt of the next prompt. The driver sampled process counters outside those intervals. Each size used one excluded warm-up and 100 measured cycles in randomized order, on a shared Intel Xeon Platinum 8573C with a four-core quota. Release executables were built for x86-64 musl with `checkpoint`. Binaries, source digests, kernel, startup and initial/final host counters are in each log.

The experiment used no provider, guest, paid decisions, real project or editing. It excludes terminal emulator painting and human reading time. A [bounded TLA+ model](live-page.json) and the separate CLI and terminal tests exercise identity drift, disclosure and lost authority. These measurements alone cannot establish safety.

```sh
python3 scripts/bench_more.py "$BASELINE" "$CANDIDATE" --kib 8192 --cycles 100 --out pages.jsonl
python3 scripts/bench_more.py --audit pages.jsonl
```
