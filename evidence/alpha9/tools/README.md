# Does grouping four searches help?

Bolt 5.0.0-alpha.9 · Linux 6.18.64 x86-64 · Intel Xeon Platinum 8573C · CPUs 2 and 3

Each pair launches the same executable twice. One Code Mode program makes four independent single-literal searches. The other supplies the same four literals in one `tools.search({queries})` request. Both then read the first match of the first query and return one cited answer. They each use five charged tool calls and two scripted decisions. No live inference, repository code or network is involved.

The [driver](../../../experiments/addons/grouped-search/bench_grouped.py) verifies exact counts, hit positions, ordering, snippets, evidence keys, citations, source identity and charge counts. The [59 functional cases](../offline/groups.json) also exercise independent limits, grant boundaries and invalid requests. See [Code Mode](../../../docs/CODE_MODE.md) for supported arguments.

## Results

Each time shows the median and 95th percentile across 100 pairs after one excluded warm-up. Each order ran first 50 times. Tool time runs from the first decision prompt until the client receives the complete observation and next prompt. Process timing also covers opening, finishing and exit. PSS is the highest sampled controller PSS in each run, excluding the client.

| Selection | Program | Tool ms | Process ms | Median PSS KiB | Exchange bytes |
| --- | --- | ---: | ---: | ---: | ---: |
| [1 file, 521 bytes](narrow.jsonl) | Separate | 1.765 / 3.996 | 13.324 / 19.665 | 4,656 | 1,946 |
| 1 file | Grouped | 1.476 / 4.300 | 12.979 / 18.811 | 4,648 | 1,874 |
| [56 files, 180,633 bytes](wide.jsonl) | Separate | 7.478 / 11.401 | 27.979 / 38.750 | 4,936 | 1,954 |
| 56 files | Grouped | 4.334 / 7.598 | 23.913 / 38.593 | 4,928 | 1,882 |

On the wider selection, grouped tool time was lower in 91 pairs and full process time in 72. The median grouped-to-separate ratios within pairs were 0.571 and 0.889, respectively. On one file, only 57 process pairs favored grouping, with a median ratio of 0.936. The one-file tool p95 increased.

Grouping stays opt-in. A later query that depends on a previous answer cannot be grouped. The 72-byte difference counts the local request and reply. These trials provide no provider token or billing data.

## Reproduce the table offline

```sh
for shape in narrow wide; do
  python3 -ISB experiments/addons/grouped-search/bench_grouped.py \
    --historical --audit "evidence/alpha9/tools/$shape.jsonl" \
    --sha256 32743f7a5543e86037a1ee50c8d85c852771524986ae86a5d9d402ec4fc8451c
done
```

[Earlier development trials](../../../experiments/addons/grouped-search/README.md) used a different executable and remain separate.
