# Bolt 5.0.0-alpha.10 measurements

28 December 2026 · [Controller build](platforms/README.md) `d893691` · [Installed app](downloads/README.md) · [Terminal](interactive/README.md) · [File tools](files/README.md) · [Permissions](runtime/README.md) · [Checkout repair](pricing/README.md) · [Stale links](lanes/README.md) · [How to replay](../../docs/RELEASE10_CHECKS.md)

On one Linux x86-64 host, Bolt returned an answer to the scripted file question in **9.6 ms** at the median. A scripted edit response took **13.3 ms**. Collecting the checked private patch and its inverse took **22.2 ms** from launch. These times exclude inference and human review. The large directory test exposed a slower path in Bolt.

**What happens with a real model?** In a [separate CPU trial](transfer/README.md), a 1.5B local coding model delivered one exact cited answer and no correct saves across 40 attempts through Bolt, Pi, Codex and Claude Code. These small offline adapter trials cannot predict performance with hosted frontier models.

## From a fresh launch to a result

[Raw series](cli/) · [Measurement plan](cli/plan.json) · [Completion receipt](cli/receipt.json) · [Method](../../docs/CLI_LAB10.md)

Each cell is the median and p95 in milliseconds. One warm-up per condition preceded 100 measured launches. Four eligible clients completed all 100 exact reads and all 100 independently graded edits. The model service provided fixed actions and answers. The timing includes real client startup, tool work and communication with that local fixture.

| Endpoint | Bolt | Codex | Claude Code | Pi |
| --- | ---: | ---: | ---: | ---: |
| Read evidence | 7.92 / 28.57 | 261.87 / 455.60 | 188.13 / 293.01 | 872.85 / 1,116.76 |
| Read answer | 9.60 / 31.27 | 264.52 / 457.63 | 192.77 / 301.62 | 877.53 / 1,120.99 |
| Edit response | 13.29 / 35.90 | 352.16 / 499.67 | 225.70 / 355.66 | 918.11 / 1,406.20 |
| Edit artifact, including exit | 22.24 / 52.70 | 5,411.44 / 5,587.28 | 237.16 / 364.90 | 1,054.04 / 1,541.62 |

**Why the last row differs.** Bolt took two decisions, ran the protected comparison and exported a private patch. Peers took three decisions and saved a disposable file. The final row includes client shutdown, with about five seconds between Codex’s final message and exit on this fixture. Codex also reported fallback model metadata for every read and edit. Use the response row for the time to see the answer. Native tool schemas, transports and amounts of work differ.

All five clients completed 200 command checks each. Only two reached an editor under the signed-out controls. Memory is proportional set size (PSS) sampled on a separate run at the same screen. The initial screen is a PTY observation. It does not measure display paint.

| CLI | Observed screen | Editor median / p95 in ms | PSS at that screen, median / p95 in MiB |
| --- | --- | ---: | ---: |
| Bolt 5.0.0-alpha.10 | Editor | 1.03 / 2.94 | 1.72 / 1.73 |
| Pi 1.12.0 | Editor | 726.47 / 981.87 | 105.47 / 107.11 |
| Codex 0.172.0-alpha.2 | Sign-in | — | 122.87 / 124.15 |
| Claude Code 2.1.358 | Offline warning | — | 112.49 / 112.90 |
| Antigravity 1.6.4 | Sign-in | — | 299.10 / 308.26 |

There was no matching offline task route for Antigravity or unambiguous registered FX client. No signed-in account, entitlement, cache-hit rate, model quality or cost claim follows from these results. The Pi modules were restaged for this run. Earlier timings belong to their original builds.

## Typing on a busy terminal

During [100 consecutive 500 MiB floods](interactive/README.md#typing-under-output-pressure), the first key appeared at the PTY reader in **1.223 ms at p95**. With output deliberately stopped, cancellation reached the scripted peer in 18.120 ms at p95. After output resumed, the editable draft returned in 2.485 ms at p95. Another process wrote the flood directly to the terminal. These observations exclude processing that amount of model or tool output inside Bolt.

## Existing sessions and file tools

The separate warm-launch trial measured the complete default composer in **0.79 ms** at the median and **1.565 ms** at p95, with median PSS of **1,780 KiB**. The screen study above uses different startup conditions. The [memory trace](interactive/README.md) attributes most of the change since alpha.9 to executable pages.

[Opening an existing session](interactive/README.md#reopen-an-existing-chat) took 6.13 ms at p95 to an editable prompt with a 5,000-turn checkpoint. Browsing the first ten rows of 10,000 sessions took 33.37 ms at p95. Full replay took 684.73 ms at p95.

In a warm terminal, Bolt grouped four literals faster at the median than Codex with four ripgrep workers on five of six selected workloads. On **8,192 files**, the default took 117.35 ms against Codex’s 66.79 ms. Opting into three readers brought the median to 65.52 ms. Its 96.20 ms p95 was higher than Codex’s 88.25 ms. Direct four-worker ripgrep was faster than either at 32.40 ms. [All workloads and the independent large-read test](files/README.md) include measurements that favored each control.

## Where changing permissions preserved the cache

[One local CPU replay](prefix/README.md) reused prior input after all 12 permission changes. Across 36 requests the backend skipped 9,280 of 12,936 input tokens (71.7%). It hit on 34 of 34 eligible requests. The first request and the first one after `/forget` were cold. Tool choices were scripted. This test measures local prefix reuse only.

## Scope and replay

Intel Xeon Platinum 8573C, Linux 6.18.64 x86-64, CPU affinity 0–3 for the CLI trial, four CPUs of quota, 16 GiB cgroup limit and Python 3.12.14. Caches could remain warm. A concurrent retention test woke ten idle terminals every two minutes. It used a separate copy of the executable. No claim of a dedicated machine or statistical superiority is made.

Run from the matching checkout or extracted source ZIP with Python 3.11 or newer on Linux. Both commands replay the evidence without starting any coding client.

```sh
./compare.sh --recorded
python3 -EsB scripts/report_files10.py
```

Later development checkouts can also replay these two reports. The [release reader](../../scripts/check_release10.py) verifies the compressed [controller inputs](inputs.json.gz), their Git revision and the Linux build identity. The [driver list](../../scripts/archived10.py) binds the earlier recorders to specific reviewed readers. New captures still record the drivers that actually ran. To repeat the original experiments, use the matching source distribution and tools. An offline replay only checks the saved observations.
