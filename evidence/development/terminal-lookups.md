# Rechecking the last live observation

For 8,192 files, the same three pages of names and four literal searches took 666 ms at the median, down from 1,031 ms. Four lookups in a single 32 MiB file took 411 ms, down from 552 ms. The small file showed a regression. The 128 KiB sequence took 11.30 ms at the median and 18.00 ms at p95, compared to 10.65 ms and 15.36 ms before. These local results cover a terminal command workload. They do not establish total agent speed or acceptance quality.

## Measured times

The left number is the baseline at `962e769`. The right number is `8c7e4d5`. Times are milliseconds. The first three time columns are medians for the first content lookup, the remaining three together and the last two pages of names together. Whole times include all commands, including the initial page in tree trials. The PSS column gives median Linux proportional set size in KiB at the next prompt in each process.

| Total input · files | First | Next three | Later name pages | Whole p50 | Whole p95 | Faster of 100 | PSS |
|---|---:|---:|---:|---:|---:|---:|---:|
| [128 KiB · 1](lookup-128-1.jsonl) | 2.23 / 2.68 | 8.35 / 8.04 | — | 10.65 / 11.30 | 15.36 / 18.00 | 44 | 3936 / 3816 |
| [8,192 KiB · 1](lookup-8192-1.jsonl) | 40.61 / 42.05 | 107.78 / 75.86 | — | 148.01 / 118.72 | 193.97 / 163.06 | 92 | 3936 / 3822 |
| [32,768 KiB · 1](lookup-32768-1.jsonl) | 149.53 / 148.59 | 399.06 / 261.93 | — | 552.46 / 411.40 | 643.57 / 518.38 | 98 | 3932 / 3818 |
| [512 KiB · 1,024](lookup-512-1024.jsonl) | 30.45 / 30.97 | 83.48 / 47.88 | 18.98 / 11.42 | 143.80 / 99.63 | 197.36 / 127.90 | 97 | 3920 / 3868 |
| [8,192 KiB · 1,024](lookup-8192-1024.jsonl) | 63.63 / 64.76 | 179.62 / 107.60 | 18.20 / 12.00 | 275.96 / 195.67 | 355.50 / 255.94 | 93 | 3918 / 3868 |
| [4,096 KiB · 8,192](lookup-4096-8192.jsonl) | 204.60 / 204.69 | 623.24 / 319.43 | 121.80 / 67.00 | 1031.02 / 666.28 | 1286.10 / 834.23 | 99 | 3920 / 3888 |

## What changed

The first query still reads the complete selection twice. A subsequent lookup reads and screens every byte again. If the resulting identity matches the immediately preceding complete observation under the same rights, the terminal can release that result. A changed input needs a second confirming read. A continuation through names stops on a changed selection. It never supplies content evidence. Four content requests on stable inputs now read five copies of the source through the file descriptors, down from eight. The Linux `rchar` checks include incidental non-source reads and enforce a separate tolerance below one input.

[Terminal checks](lookup-reuse.json) exercise changes with restored timestamps, identical replacements, membership changes, a new filter, screen failure and the user's original explicit revision requirement. The [bounded model](../../formal/RecentLookup.tla) checks the distinction between continuation, fresh lookup and an externally supplied revision.

## How to reproduce

Linux x86-64, shared Xeon Platinum 8573C, four CPU equivalents, 16 GiB memory limit, static musl checkpoint builds. Both terminals stayed open in plain mode. Each size used a fresh synthetic fixture, one warm-up pair and 100 randomized pairs. The driver cleared and reselected the scope before each series outside timing. Measured intervals span submission through the next prompt. They exclude time between commands, command construction, inspection of process counters and human review. A single file uses queries at the beginning, end, an absent term and an exact middle line. A tree uses three name pages, then the same query shapes with a middle literal. The driver compares the exact displayed bytes across builds, accounts for read volume and checks input and executable identities. Prompt memory includes shared-page attribution and can change with the set of processes present. It is a sample after each sequence. The two builds include other changes since the control, including the export prompt.

```sh
python3 -EsB scripts/bench_lookups.py CONTROL CANDIDATE --files 8192 --kib 4096 --cycles 100 --out trial.jsonl
python3 -EsB scripts/bench_lookups.py --audit evidence/development/lookup-4096-8192.jsonl
python3 -EsB scripts/check_lookup_reuse.py CANDIDATE
```
