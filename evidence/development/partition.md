# Splitting one search across processes

The four-process prototype took 204.90 ms at the median, down from 292.62 ms. Its median CPU cost more than doubled. Each child issued a separate source identity. The results agreed on this fixed tree, but no child could check the whole tree's membership. Bolt keeps the ordinary single search for this case.

| Processes | Median wall ms | p95 wall ms | Median CPU ms | p95 CPU ms | Faster than one process |
|---:|---:|---:|---:|---:|---:|
| 1 | 292.62 | 371.88 | 291.67 | 370.06 | — |
| 2 | 224.51 | 362.26 | 385.06 | 678.53 | 15 of 20 |
| 4 | 204.90 | 323.90 | 633.35 | 887.11 | 18 of 20 |

This short scheduling diagnostic used Linux x86-64, release build `883684c` and a warm filesystem cache. The generator placed 8,192 files of 512 bytes each under four disjoint roots. Eight independent literals yielded seven hits. Each command ran with no history or provider. A trial started all its processes and read their pipes. The recorded interval includes startup and receipt delivery. It excludes parent-side parsing, merging and validation. CPU is the sum across waited-for children. The table uses the nearest-rank p95. Twenty observations give a coarse estimate and fall short of release conditions.

The [driver](../../experiments/search/partition.py) checked each path, line, byte offset and count against generator expectations. It checked the source identity for each root and the final tree fingerprint. The [raw observations](avx7-partition.jsonl) contain one warm-up for each arm, the random interleaving and child counters. To replay on an idle host, use the original dimensions and keep Python assertions enabled.

```sh
PYTHONPATH=scripts python3 -B experiments/search/partition.py BH 8192 512 20 sample.jsonl
```

A useful next comparison would share validation within a single task and charge extra scratch memory and contention to the search. It would need to detect changes in either half before disclosing any hit.
