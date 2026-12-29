# Bolt alpha.16 terminal comparison

[Raw observations](chat-trials.jsonl) · [Benchmark driver](../../scripts/bench_chats16.py) · [Measurement code](../../scripts/measure_chats.cpp) · [Checksums](SHA256SUMS)

## Results

| CLI | Ten idle chats, combined PSS | One idle chat, PSS | First prompt |
| --- | ---: | ---: | ---: |
| Bolt 5.0.0-alpha.16 | 2.69 MiB | 2.09 MiB | 1.18 ms |
| Codex 0.172.0-alpha.2 | 322.80 MiB | 63.21 MiB | 347.33 ms |
| Claude Code 2.1.358 | 386.96 MiB | 129.31 MiB | 277.95 ms |
| Pi 1.12.0 | 839.61 MiB | 107.02 MiB | 850.18 ms |

All figures are nearest-rank medians. One startup observation per tool per round, with memory measured every tenth round. The memory columns each have ten independent observations per tool. The startup column has 100 per tool. The order of the four tools changed every round. Antigravity 1.6.4 reached the sign-in screen during setup, so we could not count an editable prompt or compare its chat memory.

## What the numbers mean

This measures idle terminal clients on one shared Linux x86-64 host (Intel Xeon Platinum 8573C, four-CPU quota, 16 GiB cgroup limit). Each chat uses a fresh Bubblewrap sandbox with new home, project, PID and network namespaces. Libraries and executables are mounted read-only. There is no external network or live model. Each editor must display three typed letters. The text stays unsent. Actual agent work can require substantially more memory for project context, model calls, tests and other tools. These trials cannot predict how many active agents a machine can run.

- **Startup.** After a discarded warm-up group, timing begins immediately before the first CLI process forks. It ends on the terminal read containing the tool-specific editor markers. The subsequent typing check confirms the editor, but is outside the timing. The clock excludes sandbox creation, terminal emulator paint, login and model latency. Startup screens differ across tools. Results include each CLI’s own initialization and terminal queries. The reader answers a fixed set of terminal queries documented in the driver.
- **One and ten chats.** Wait 500 ms after the typing check. Read the CLI and its helpers in that private PID namespace. Open nine more sessions in three batches of three and wait 500 ms after the final editor check. Measure all ten before closing any. Sum PSS from smaps_rollup across all processes per group before calculating the median. Exclude the sandbox, measurement harness and terminal emulator. PSS apportions shared pages among processes, including other processes on the host. Short-lived helpers can escape a point-in-time sample. Changes to a process inventory during sampling cause a fresh reading of the same live group, at most twice. Incomplete readings are retained in the record. No test restarts are used to select results.
- **Profiles.** Bolt and Pi used signed-out editors. Pi ran with offline flags under Node. Codex used an empty trusted project, an offline placeholder provider and the standalone `--no-daemon` flag. Claude Code had a preset theme, completed onboarding, a trusted empty directory, a dummy endpoint and `CLAUDE_CODE_NO_FLICKER=0`. No account details were supplied. All terminals were 120 columns by 40 rows. These settings test independent clients, not shared background services.
- **Pilot limitations.** An earlier simultaneous launch of nine additional Codex instances with the default daemon configuration showed unstable process inventories and a shutdown timeout. That pilot was stopped. The reported run used bounded batches for all four tools and standalone Codex. Do not generalize this result to default shared-daemon configurations.

## Reproduce

From the repository root, Python 3.11+ can validate the data without starting any CLIs.

```sh
python3 -B scripts/chat_study.py
(cd scripts && python3 -B -m unittest test_chat_study)
```

For fresh trials use Linux x86-64 with Bubblewrap, g++ and the exact builds identified by the first line of the JSONL file. Use the released Linux alpha.16 executable, the full Codex installation layout, and the staged Pi npm tree and matching Node runtime. The driver checks binaries against the earlier pinned tool manifest and independently pins the alpha.16 Linux binary. A mismatch stops the experiment. Select a new output path.

```sh
python3 -B scripts/bench_chats16.py --bolt "$BH" --codex "$CODEX" \
  --claude "$CLAUDE" --agy "$AGY" --node "$NODE" \
  --pi "$PI_ROOT/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js" \
  --out fresh-chats.jsonl
```

The [earlier CLI study](../alpha12/RESULTS.md) used different workloads and startup markers. Its measurements are archived separately.
