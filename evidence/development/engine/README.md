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

## Checking the same patches after the probe change

Each of the three launcher modes ran two Python and two JavaScript tasks with the [same executable](00b09f3.jsonl). The targeted patch removed AB and kept AC. The other patch removed both. The checker verified all six targeted patches and rejected all six clear-all patches on the preservation test. Each of the 48 test processes created the same temporary name exclusively, one observation of fresh scratch on both revisions. Each review matched the original check and reported stale evidence after an edit to the protected test. No checkout changes, unresolved effects or model charges appeared in the receipts. Human review remains pending.

| Raw records | Guest starts | Restarts of the outer launcher | Distinct member effect IDs |
| --- | ---: | ---: | ---: |
| [Default](groups-default.json) | 16 | 0 | 16 |
| [Per group](groups-group.json) | 16 | 8 | 8 |
| [Per task](groups-task.json) | 16 | 12 | 16 |

The task launcher holds one physical lease per task in addition to its member IDs. Each guest starts from the clean checkpoint, including on restart of the outer launcher. The [driver](../../../scripts/check_groups.py) inspected recovery, teardown and project bytes during the run. The [offline audit](../../../scripts/test_launcher_matrix.py) compares the saved identities, outcomes and interval accounting. The tests use in-process reports inside the guest. A concurrent release build affected timings, so these records support correctness checks only.

```sh
(cd scripts && python3 -EsB -m unittest test_launcher_matrix)
```

## Time from launch to a checked patch

The local probe got faster in every measured pair. The complete job sometimes got slower. For TypeScript, the new build spent about 31 seconds in the two virtual machines and won only one of three pairs. The largest remaining interval was guest work. Controller memory increased on each of these jobs.

The [paired driver](../../../scripts/compare.py) launched the same two Rust builds in fresh processes with fresh state and warm filesystem caches. The Python case uses three scripted agent decisions. JavaScript and TypeScript check supplied diffs. Each result includes both a failing baseline and the same passing candidate in separate guests. The timer ends at process exit and includes the receipt. No model inference, account, spend or human review was involved.

| Case | Pairs | Process s | Two engine checks s | Two QEMU runs s | Controller PSS KiB | New build faster overall |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [Python agent](agent.jsonl) | 5 | 14.172 → 10.698 | 0.832 → 0.074 | 8.293 → 7.269 | 4,948 → 5,664 | 3 of 5 |
| [JavaScript](javascript.jsonl) | 3 | 21.988 → 22.335 | 0.695 → 0.076 | 16.102 → 18.443 | 4,784 → 5,564 | 1 of 3 |
| [TypeScript](typescript.jsonl) | 3 | 34.562 → 34.241 | 0.731 → 0.071 | 29.990 → 30.925 | 4,784 → 5,560 | 1 of 3 |
| [JavaScript, overlapping build](javascript-overlap.jsonl) | 3 | 27.804 → 21.866 | 0.842 → 0.102 | 21.213 → 17.199 | 4,912 → 5,564 | 2 of 3 |

Entries are medians after one warm-up pair per row. Engine and VM times sum both sequential spans within each task before taking medians. PSS is the peak controller sample, excluding guests. Arm order was randomized with seed 5164. A separate Zig compilation ran during the second JavaScript pair, so we retained the complete series and repeated it without that build. Small samples and variable guest runtime limit conclusions. The data cannot isolate the probe’s effect on total wall time.

The driver required exact agreement on delivered bytes and observed behavior, a clean checkout comparison, current evidence and a verified result. The saved records include warm-ups. The offline audit recomputes their summaries, checks the references against the original fixtures, and rejects duplicate task and guest effect identities. Each build has its own checker and contract fingerprints.

```sh
python3 -EsB scripts/compare.py /path/to/old/bh /path/to/new/bh --case agent --pairs 5 --out agent.jsonl
(cd scripts && python3 -EsB -m unittest test_launcher_matrix)
```
