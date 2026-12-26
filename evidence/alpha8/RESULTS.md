# Bolt 5.0.0-alpha.8 measurement guide

26 December 2026 · [Released controller](platforms/README.md) `0fe0e4b` · Linux x86-64 · Development preview

**Bolt kept the developer’s checkout intact and exported a patch that passed 18 additional cases.** Both the agent’s patch and a plausible alternative passed four project tests. The alternative could leave a shopper with a negative bill. [See the two witnesses and both diffs](pricing/README.md).

## From a failure to a reviewable patch

The [local agent](offline/README.md) received scripted decisions. With the reviewed skill and extension selected, it could inspect the source and ask an MCP service for the voucher rule. A Code Mode program combined the observations. The agent reproduced a failure, changed one expression privately and ran the frozen tests again. The separate checker applied the exported diff to the same base. A provider cannot change the acceptance criteria.

| One checkout run per path | Receipt elapsed | Outcome |
| --- | ---: | --- |
| [Agent repair](offline/repair.json) | 16.581 s | First eligible patch at 16.577 s. All four project tests passed. |
| [Independent replay](pricing/README.md) | 11.461 s | Same candidate and outcomes with no inference. |
| [Additional cases](pricing/checkout-boundaries.jsonl) | 15.118 s | 18/18 passed. The [other patch](pricing/alternate-boundaries.jsonl) passed 16/18. |

Each interval ends at that task’s receipt. The agent time excludes later export, recheck, display and human review. The four Python tests ran in process inside each guest. The controller checked 18 previously known examples against typed outputs outside the guest. The host was also building other targets.

Guest stages took 16.516 seconds of the 16.581-second repair (99.61%). Scripted model requests occupied 4.772 milliseconds. During independent replay, guest stages took 11.445 seconds (99.86%). Real model latency would change that distribution.

A scripted readback inspected the receipt. Human acceptance is pending. The fixture made no metered model calls. The agent receipt leaves the bill unknown, and local compute cost was unmeasured. For the [stale-link case](lanes/README.md), the initial check including grading and recording took 12.803 seconds of a 30.593-second scripted task. The wrong first patch cost another 11.750 seconds. The [timing breakdown](lanes/carrier.json) separates container creation from VM execution. Nested intervals must be counted only once.

## Try the same tools

Run the [offline terminal tour](../../docs/QUICKSTART.md#try-the-terminal-ui), or use this signed-out walkthrough from a Linux or macOS package with Python 3.11 or later.

```sh
python3 -EsB scripts/check_agent_addons.py ./bh
```

| Capability | Tested behavior |
| --- | --- |
| [MCP](../../docs/MCP_CLIENT.md) | Bolt can make one pinned, read-only call through a trusted launcher on Linux or macOS. In the other direction, its [stdio server](../../docs/MCP_QUICKSTART.md) returned useful citations through Bolt, Codex, Claude Code and Pi. Antigravity exercised configuration only. |
| [Code Mode](../../docs/CODE_MODE.md) | A restricted JavaScript program can combine up to eight tool calls. It has no shell or writes. A paired TypeScript lookup used two decisions instead of three and exchanged 1,082 instead of 1,590 bytes during tool use. [Process latency](terminal/CALLS.md) varied. |
| [Extensions](../../docs/EXTENSIONS.md) | A reviewed read-only program can be invoked by name with `bh code --call`. On the [example](terminal/CALLS.md) the direct form saved one internal call. It finished sooner in 52 of 100 pairs. |
| [Skills](../../docs/SKILLS.md) | Explicitly selected `SKILL.md` text provides guidance. The [offline trials](offline/README.md) include revocation and interrupted requests. A skill cannot add authority. |

**Known cancellation defect.** An [interrupted JSON response](terminal/README.md#when-the-client-stops-reading) behind a full pipe saved a cancelled receipt, took 1.28 s to exit and returned 5 instead of 130. A client missing the terminal event must treat the outcome as unknown and check the saved receipt.

## Performance

Each row uses 100 warm observations on an Intel Xeon Platinum 8573C system with a four-CPU quota. Timing, resource limits and setup differ by experiment. See the same row’s source for the exact boundary.

| Action | Median | p95 |
| --- | ---: | ---: |
| [Launch to first complete prompt](terminal/README.md) | 0.55 ms | 2.38 ms |
| [Controller PSS at that prompt](terminal/start.jsonl) | 1,000 KiB | 1,004 KiB |
| [Terminal echo during a 500 MiB stream](terminal/flood.jsonl) | 0.134 ms | 0.734 ms |
| [First editor echo after that stream](terminal/flood.jsonl) | 0.096 ms | 1.313 ms |
| [First ten rows from 10,000 sessions](../../docs/SESSIONS.md#history-and-resume-in-alpha8) | 31.42 ms | 41.13 ms |
| [Resume a known 5,000-turn checkpoint to prompt](terminal/session.json) | 2.88 ms | 4.96 ms |
| [Read all 5,000 journals through process exit](terminal/session.json) | 520.00 ms | 643.80 ms |

The terminal echoes input during the stream while Bolt’s editor is suspended. A returned prompt measures a separate path. Median anonymous PSS remained 60 KiB between the alpha.7 and alpha.8 launch trials. File-backed PSS grew by 44 KiB. This memory figure excludes the guest, compiler, provider and terminal emulator.

- [Five CLI comparison](cli/README.md) covers local startup, help and terminal screens. Four clients completed offline read and edit scenarios. Each path has its own actions, completion event and memory scope.
- [File search and large reads](files/README.md) compare Bolt with Codex and direct command-line tools. Check the costs for many small files as well as one large file.
- [Recorded alpha.7 trials](../alpha7/RESULTS.md) are a separate study. No measurement here establishes live model speed, answer quality or typical human review time.

## Verify the measurements

From the complete source or Linux package with Python 3.11 or newer, run

```sh
python3 -EsB scripts/check_alpha8.py
./compare.sh --recorded
```

Add `--binary ./bh` to the Python command to compare the exact Linux x86-64 executable without starting it. Use `--capture DIRECTORY` for an original six-target build capture. The audit checks the observed files against a fixed list digest and reconstructs the reported outcomes, timing distributions and chart inputs. Optional paced retention data is checked separately if present. A local digest cannot establish who produced the records. Successful replay includes deliberate failures and incomplete observations.

The [bounded TLA+ checks](../../formal/README.md) cover 47 specifications in tla-ts and TLC. The [audit](../../scripts/audit_formal8.py) counts 15,114 states, 575 mutations and 324 witnesses, with a separate research experiment. Finite models cover selected rules and scenarios. The [platform report](platforms/README.md) distinguishes a native Linux x86-64 run, emulation and binary inspection. [Release gates](../../docs/STATUS.md) still include native Mac and Windows validation, the complete retention exercise, approved real-provider trials and independent review.
