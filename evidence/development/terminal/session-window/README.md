# Finding a session by project

The experiment asks how long it takes to find ten historical session IDs and verify their latest recorded task. This is narrower than reviewing current source or restoring a conversation. A task review includes freshness checks that a historical list never promises.

## One launch instead of twenty-one

The [pilot](pilot.json) used the alpha.7 Linux x86-64 checkpoint binary and the development build at `c6b0941`. The latter contains the session command and extension calls by name. It predates the later MCP and directory changes in the downloadable release. The [driver](../../../../scripts/bench_session_window.py) created 10,000 named one-turn sessions through the alpha.7 CLI, including a separate task journal for each. Setup took 120.71 s and the store occupied 87,975,317 bytes. It then assigned each task and checkpoint a shared, unique modification rank so both methods would find the same ten pairs. It moved the source out of the project before timing.

| Historical operation | Launches | Median wall, ms | p95 wall, ms | Median child CPU, ms | Output bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| List ten tasks, review each for its session ID, reopen each session | 21 | 114.77 | 153.75 | 109.49 | 57,691 |
| `bh sessions --limit 10` | 1 | 31.98 | 44.41 | 45.40 | 1,501 |
| `bh tasks --limit 10` on the development build | 1 | 31.06 | 43.08 | 42.70 | 2,291 |

The order of the three arms was randomized for each of 100 trials after one excluded warm-up. Wall time spans the first launch through collection of the last process output, including intermediate client work. CPU time is the sum of reaped children's user and system time. The historical session command finished first against the 21-launch path in 100 of 100 trials. The median paired elapsed ratio was 0.279. Each review in the original path also correctly marked the moved source stale. The driver checked that another root revealed no IDs, no-history refused and the private files did not change. A single task listing on alpha.7 by itself took 28.82 ms at the median and 40.99 ms at p95, so the pilot did not establish an improvement for that command.

A real session may have many tasks. Task order and checkpoint order need not coincide. The direct page checks the newest 50 checkpoint candidates in the store, skips unavailable and out-of-scope entries, and stops once the page fills. It cannot prove that a different project, an older session, or another caller does not exist. For a current result review the task against its present inputs.

All trials used warm storage with fresh processes on Linux 6.18.64 x86-64, Intel Xeon Platinum 8573C, four CPUs of quota. The controller was built with a checkpoint guest profile. No project code ran. The trials used no account, provider, guest or network and measured no human review. The machine also ran periodic retention tests. These are observations for a specific local shape. They cannot establish an end-to-end speedup on different tasks.

## Directory reader

The [follow-up measurements](reader.md) compare two alternative Linux readers over 3,000 paired trials. Both remain experimental.

## Recheck

```sh
python3 -ISB scripts/bench_session_window.py --audit evidence/development/terminal/session-window/pilot.json
python3 -ISB scripts/bench_history_candidates.py --audit evidence/development/terminal/session-window/cursor-10k.json
(cd scripts && python3 -EsB -m unittest test_history_candidates)
```

The digests detect ordinary drift. The offline checks recompute distributions from observed launches. Add `--control PATH --candidate PATH` to compare executable bytes with the recorded files. Use `--out FRESH.json` in place of `--audit FILE` to generate a new trial. The original driver requires the registered alpha.7 control and an alpha.8 candidate. The directory comparison accepts two alpha.8 binaries.
