# What it costs to confirm the guest engine

Bolt now checks the Linux engine identity through one fixed, read-only request to the pinned local Unix socket. The earlier controller launched `docker info` on each probe. Both builds require a rootless Linux x86-64 engine with seccomp, the pinned image and matching user. Both use the Docker CLI for all image and container operations. The [new probe](../../../src/guest/info.rs) requires API v1.47 and a peer UID matching the socket owner. See the [profile restrictions](../../../docs/RUNNER.md).

## Local readiness on 26 December 2026

The median time for `bh --json --bare doctor --live` fell from 195.43 to 64.17 ms. The controller asks the local engine for its profile and inspects the installed image. No VM started. The driver used a clean environment, no implicit account lookup and no remote service. Offline `doctor` makes neither call and showed no consistent gain.

| Mode | Wall ms, p50 / p95 | CPU ms, p50 / p95 | Median peak RSS, KiB | Faster trials |
| --- | --- | --- | --- | --- |
| Offline | 3.68 / 7.34 → 3.99 / 6.58 | 2.88 / 6.48 → 2.94 / 6.17 | 5,512 → 5,528 | 48 of 100 |
| Live | 195.43 / 320.48 → 64.17 / 103.01 | 278.36 / 437.53 → 55.93 / 85.96 | 27,392 → 16,384 | 99 of 100 |

[Raw observations](readiness.jsonl) include one warm-up pair per condition, every timed sample and surrounding host counters. Each cycle shuffled both the probe order and the arm order with a fixed seed. A fresh process executed every command against warm filesystem caches. The Linux [wait4 launcher](../../../scripts/measure_child.cpp) includes child process CPU. Its high-water mark can come from a Docker client descendant. It does not measure simultaneous aggregate use or the Docker daemon.

The [control](17821ce.jsonl) and [trial](00b09f3.jsonl) are static x86-64 musl checkpoint releases from Rust 1.100.1. The executable grew from 7,020,360 to 7,035,720 bytes. Both had 93 LLVM modules verified. The host ran Linux 6.18.64 with an Intel Xeon Platinum 8573C, a four-CPU quota, 16 GiB and rootless Docker 29.9.2. Other developer sessions may have been idle or active. These timings describe one installation. No comparison of agent speed, human review time or model performance follows from them.

The release input audit stopped an earlier build before compilation because the new module was missing from the checker fingerprint. The corrected revision includes the module and a regression test. The first driver smoke test expected an agent task ID on a standalone readiness event and stopped before collecting any timed pairs. The [current driver](../../../scripts/bench_engine_probe.py) checks the single terminal event and rejects a task-bound result.

```sh
python3 -EsB scripts/bench_engine_probe.py --audit evidence/development/engine/readiness.jsonl
python3 -EsB scripts/bench_engine_probe.py --live --control /path/to/old/bh --trial /path/to/new/bh --cycles 100 --out samples.jsonl
```
