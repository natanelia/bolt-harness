# Finding a task and reopening a session in alpha.7

A developer who knows the session ID can return to a 5,000-turn session in a few milliseconds on this machine. Finding that ID takes longer. Alpha.7 lists tasks. In our fixture each task belongs to a different session. Looking up all ten session IDs from the first task page required ten additional reviews.

| Warm operation, ms | Median | p95 |
| --- | ---: | ---: |
| First ten tasks, 10,000 task journals alone | 24.17 | 29.92 |
| First ten tasks, 10,000 one-turn sessions | 29.98 | 38.45 |
| Through identifying all ten session IDs, 11 launches | 76.42 | 93.61 |
| Through reopening all ten checkpoints, 21 launches | 120.04 | 137.17 |
| Known 5,000-turn session, launch to interactive prompt | 3.30 | 6.80 |
| Same session, JSON checkpoint page through exit | 4.97 | 10.34 |
| Same session, full audit of all 5,000 journals through exit | 573.34 | 703.01 |

## What the trials measured

- **Task page.** The [journal-only run](history-tasks-a7.json) prepared 10,000 real task journals in 60.79 s. The task selection controls cover insertion, a torn task, restoration, changed ranking, ties and removal. The output is historical. Listing ten tasks takes one launch. The recorded host digest identifies the executable. This driver records no digest for its own source.
- **Discovery.** The [named-store run](history-named-a7.json) took 129.75 s to prepare 10,000 checkpoints and their 10,000 task journals. The driver checked each 120-byte checkpoint against its one task. It then moved the single source file and checked that review reported stale evidence while the store stayed unchanged in size and modification time. Rows two through four are cumulative times within each trial, including the intermediate client work. Review checks freshness as well as identifying a session. Task and session order can differ in real stores. A first page of tasks cannot generally stand in for a first page of sessions.
- **Resume.** The [long-session run](history-session-a7.json) prepared a fresh 240,072-byte checkpoint and 5,000 real task journals in 70.40 s. Each ordinary launch checked the entire checkpoint and replayed its latest task. The historical page contained the last twelve references. Each full audit replayed all 5,000 journals. All five damage cases were rejected, including an early task alteration specifically checked by full replay. The moved source stayed unavailable. No grants, context or effects were replayed. The JSON commands' median peak RSS was 5,536 KiB for the ordinary page and 5,532 KiB for the full audit. These are separate per-process high-water measurements. See the [checkpoint contract](../../../docs/SESSIONS.md).

All conditions use fresh processes with warm storage, one excluded warm-up and 100 measured trials. Prompt and JSON checkpoint trials alternated order. Full audits ran separately afterward. Prompt timing ends when the driver receives the expected terminal bytes. None measures screen painting, cold storage, model latency or human review. The values above exclude corpus preparation. The data are synthetic. No service or account was involved.

Linux 6.18.64 x86-64, Xeon Platinum 8573C, four CPUs of quota, 16 GiB cgroup limit, release build with the checkpoint feature. Pressure files were unavailable. The reports contain the observed CPU and memory counters. Concurrent periodic retention work and other tasks may add noise. These results establish neither cross-platform performance nor production readiness.

## Recheck

Run from the repository root with Python 3.11 or newer. The offline audit checks input identities, controls, complete trial sequences, cumulative order and distributions against the archived Linux executable identity. It accepts `--binary PATH` for an additional byte comparison. Local digests cannot authenticate authorship.

```sh
python3 -ISB scripts/audit_resume.py
(cd scripts && python3 -EsB -m unittest test_audit_resume)
```

To run new trials, set `bh` to the Linux x86-64 alpha.7 release executable. The last driver uses a C++23 compiler to measure child resource use. Choose fresh output files.

```sh
python3 -EsB scripts/bench_history.py "$bh" --sessions 10000 --workers 3 --cycles 100 --page 10 --out tasks.json
python3 -ISB scripts/bench_named_history.py "$bh" --out named.json
python3 -EsB scripts/bench_session.py "$bh" --turns 5000 --samples 100 --audit-samples 100 --out session.json
python3 -ISB scripts/audit_resume.py --history tasks.json --named named.json --session session.json --binary "$bh"
```
