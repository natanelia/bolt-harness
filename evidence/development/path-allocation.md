# Removing redundant work from a tree search

Many directory entries already use lowercase ASCII. In that case, a single sort gives both the revision order and the order needed to detect aliases. Mixed-case names keep the separate case-folded ordering. The walker also reuses one path buffer at each directory depth and avoids temporary uppercase strings when checking device names. The two full reads, membership rules, permissions, content screening and object identity checks are unchanged.

The new reader won **338 of 600 pairs** on these synthetic trees. All six median times went down. One p95 went up by more than 5%. The same pair of executables on a single logical CPU showed the opposite p95 movement on that fixture. These are modest, noisy development results. The cost of the larger file safety checks still dominates. This does not establish a release-level improvement across repositories.

| Allowed CPUs | Files × bytes | Before p50 / p95 ms | After p50 / p95 ms | CPU p50 ms, before → after | Wins |
| --- | --- | ---: | ---: | ---: | ---: |
| 0–4 | [1,024 × 512](path-alloc-1024-512.jsonl) | 43.40 / 81.38 | 40.56 / 72.55 | 41.14 → 39.18 | 56 |
| 0–4 | [1,024 × 8,192](path-alloc-1024-8192.jsonl) | 75.29 / 95.25 | 70.89 / 117.68 | 73.44 → 69.74 | 58 |
| 0–4 | [8,192 × 512](path-alloc-8192-512.jsonl) | 257.53 / 542.28 | 251.10 / 543.08 | 257.23 → 252.77 | 60 |
| 2 | [1,024 × 512](one-path-1024-512.jsonl) | 42.80 / 80.32 | 42.09 / 81.21 | 42.99 → 41.51 | 49 |
| 2 | [1,024 × 8,192](one-path-1024-8192.jsonl) | 120.29 / 213.45 | 118.11 / 175.21 | 120.11 → 117.31 | 55 |
| 2 | [8,192 × 512](one-path-8192-512.jsonl) | 251.09 / 429.48 | 243.68 / 389.69 | 250.96 → 241.67 | 60 |

Each row used 100 randomized pairs after one warm-up pair on a Linux x86-64 Xeon Platinum 8573C host with four CPUs of quota. Each arm launched a new process. The files had just been written and remained in place. Maximum resident size reported by `wait4` had an identical median for both executables within each row, 3,788 KiB in the first series and 3,916 KiB in the second. Host contention varied. Two low-rate terminal retention experiments remained active. The raw data includes the processor affinity, machine load, counters and ordered matches.

The measured Linux musl release binaries with feature `checkpoint` contained the expected source identities from `84d58e5` (before) and `f5899dd` (after). Build each in a separate target directory. Use the same dimensions above for a full run, substituting paths to those executables.

```sh
python3 -EsB scripts/bench_tree.py "$AFTER" --control "$BEFORE" \
  --files 1024 --width 512 --cycles 100 --counters --out default.jsonl
taskset -c 2 python3 -EsB scripts/bench_tree.py "$AFTER" --control "$BEFORE" \
  --files 1024 --width 512 --cycles 100 --counters --out fixed.jsonl
python3 -EsB scripts/audit_reader.py default.jsonl fixed.jsonl
python3 -EsB scripts/audit_reader.py evidence/development/path-alloc-*.jsonl \
  evidence/development/one-path-*.jsonl
```
