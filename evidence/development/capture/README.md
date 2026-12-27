# Opening the project with the existing checked Linux file reader

Both arms enforce identical regular-file, link, path, content, UTF-8 and disclosure checks. The second build rejects hard links and special bits in the first metadata inspection, before opening. This brings capture onto the same implementation as the byte comparison in a later guard. Revalidation also pairs already sorted maps by key and avoids allocating a second spelling of flat names. A mismatched key fails the guard.

## Results

100 recorded rounds for each size with one warm-up and random order in each round. The development control (`replay`) is `c4ed126`. The treatment (`native`) adds this commit's changes to `src/source.rs`, `src/source/native.rs` and `src/source/selection.rs`. The [previous study](../guard2/README.md) explains the generated checkout, development build flags, peer, timing boundaries, evidence checks and replay protocol. This run pinned CPUs 0 and 1 and shared the host with other experiments on different CPUs. Read the distributions within this experiment only.

| Files | Build | First request p50 / p95 ms | Answer ready p50 / p95 ms | Sampled controller PSS p50 / p95 KiB |
| ---: | --- | ---: | ---: | ---: |
| 101 | replay | 4.39 / 5.53 | 10.69 / 14.11 | 6,796 / 6,984 |
| 101 | native | 4.33 / 5.75 | 10.60 / 14.39 | 6,852 / 6,988 |
| 1,024 | replay | 22.99 / 65.27 | 53.74 / 123.16 | 7,509 / 7,644 |
| 1,024 | native | 22.50 / 42.29 | 52.48 / 95.56 | 7,459 / 7,594 |
| 8,192 | replay | 188.02 / 306.52 | 435.43 / 688.26 | 14,368 / 14,500 |
| 8,192 | native | 182.58 / 321.38 | 422.03 / 663.81 | 14,304 / 14,436 |

On 8,192 files the median end-to-end difference was 3.1% and the first request p95 worsened by 4.8%. On 101 files both p95 values increased. Tail latency varied with host contention. Both arms performed the same number of read calls. We keep the shared reader for consistency, earlier rejection and fewer allocations. These data do not meet the gate for an efficiency claim.

The 600 answers came from an authenticated scripted local peer. They do not measure real model accuracy or latency. To validate a file, use `python3 -IB scripts/bench_project_chat.py --audit evidence/development/capture/source3-8192.jsonl`. The headers preserve the binary and script hashes, cgroup counters and environment.
