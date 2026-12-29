# NymCode alpha.10 session recovery benchmark

This Linux experiment times four separate operations on two disposable histories. Use the **prompt** measurement for the time to resume typing. A successful recovery gives you historical task references. The next task still needs a fresh selection and authorization. See [session behavior](SESSIONS.md).

| Report key | Work per fresh NymCode process | End of wall interval | Warm p95 target |
| --- | --- | --- | --- |
| **page** | List the newest ten historical rows among 10,000 one-turn sessions in one project. Check the IDs, ordering, statuses and completeness flag. | All JSON received and process reaped | Under 50 ms |
| **prompt** | Reopen a 5,000-turn checkpoint in a 90 × 24 Linux pseudo-terminal. Match the session, turn, latest task, permissions, entire composer and final cursor position. | Complete ready frame received | Under 150 ms |
| **query** | Validate the checkpoint and latest journal. Return the exact last twelve references and a latest-only replay count of one. | All JSON received and process reaped | Report separately |
| **audit** | Replay all 5,000 journals in order and require the full replay count and the same references. | All JSON received and process reaped | Report separately |

## Recorded preview

[Raw recovery report](../evidence/alpha10/interactive/recovery.json) · [Measured endpoints](../evidence/alpha10/interactive/README.md#reopen-an-existing-chat)

Recheck the completed 100-trial recording from the source tree. This offline command recomputes all four summaries and both target comparisons.

```sh
python3 -ISB scripts/bench_recovery10.py --audit evidence/alpha10/interactive/recovery.json
```

## Run

Use a dedicated Linux x86-64 machine with Python 3.11 or later, cgroup v2 counters, a working PTY and an executable temporary filesystem at /tmp. The capture refuses a managed-policy environment. Leave other benchmarks stopped during this run. The script checks a private copy of the frozen controller before launch.

| Identity | Required value |
| --- | --- |
| Controller | nymcode 5.0.0-alpha.10 |
| Source revision | d893691cdd8aa414b46f7cd577969747e1479185 |
| Linux SHA-256 | 486de4243c45810ce29954e9798472a3587e0a36422ce394c6a37d27fae2ff10 |

From the repository root, point NYMCODE at that build and choose a fresh output directory.

~~~sh
NYMCODE=/path/to/release10/nymcode
run=$(mktemp -d /tmp/nymcode-recovery.XXXXXXXX)
python3 -ISB scripts/test_recovery10.py
python3 -ISB scripts/bench_recovery10.py --binary "$NYMCODE" --out "$run/smoke.json" --smoke
python3 -ISB scripts/bench_recovery10.py --audit "$run/smoke.json" --smoke
~~~

The smoke profile uses 12 sessions, 13 turns and four measured trials per operation. It exercises all controls and never qualifies for the performance targets. Use the following commands for the full condition and its independent offline validation.

~~~sh
python3 -ISB scripts/bench_recovery10.py --binary "$NYMCODE" --out "$run/recovery10.json"
python3 -ISB scripts/bench_recovery10.py --audit "$run/recovery10.json"
~~~

The full run creates 15,000 synthetic tasks with 25,001 setup launches and 25,001 state files. Three workers build the short sessions by default. The optional --workers flag accepts one through eight during capture. Long-session appends and all timed launches are sequential. The report is created with owner-only permissions and an existing path is refused. Keep the raw report alongside any published results.

## What the clock includes

There is one excluded warm-up per operation followed by 100 measured trials per operation. Every four trials use a seeded random order and its three rotations, giving each operation 25 appearances in each position. The host cache stays warm. Each wall interval uses a monotonic clock starting immediately before process launch. JSON intervals include client launch, pipe collection and waiting for exit. Parsing and verification follow the timed interval.

The interactive clock starts after allocating the PTY. It includes reopening the checkpoint and receiving the complete terminal frame down to the insertion cursor. Enabling bracketed paste or printing a header is insufficient. After stopping the clock the driver types one character, verifies its echo, clears it with Ctrl+U, checks the empty editor, exits and checks terminal restoration. No chat request is submitted. Physical display latency and terminal emulator paint time are outside this measurement.

The report includes raw observations, kernel, CPU model, affinity, quota, Python version, load, pressure and cgroup snapshots. The summary uses nearest ranks 50 and 95 of 100, excluding warm-up. Divide wall_ns by 1,000,000 for milliseconds. Child CPU counters are in microseconds and cover the entire reaped child lifetime, including the interactive edit and exit. The setup time, individual long-session append intervals and total measured interval are separate. A slow target produces a false entry under p95_below_target and retains the evidence. A timeout, invalid output or failed control aborts capture without retrying the sample.

## Evidence and failure controls

Both histories use real CLI-created checkpoints and task journals. Each task reads a synthetic file through the scripted session provider, cites one reference and finishes in two decisions. The child receives an isolated home and state, with no provider credentials, remote model call or project execution. The original file moves outside each project before timing. Every page checkpoint and journal receives a distinct submission rank, shared by its pair. The driver verifies task order, checkpoint lengths and digests, and checks the store inventories before timing, after timing and after the fault tests.

The 13 untimed controls cover these cases.

* A foreign root sees an incomplete empty page and cannot open the long session. Disabling history blocks listing.
* A damaged newest checkpoint is withheld. The next ten valid rows must appear with the incomplete flag.
* Flipping the earliest checkpoint entry blocks JSON and interactive reopen. Removing a tail byte or one entire entry also blocks JSON reopen.
* A torn latest task blocks both JSON and chat. Substituting an intact earlier journal at the latest task path also blocks recovery.
* A torn earliest task leaves the latest-only query available. Full replay must stop on that task. Recovery errors must return exit 6 without a result or an interactive prompt.

Offline replay checks the report digest, driver identities, frozen build identity, ID uniqueness, inventory agreement, trial schedule, complete output fingerprints, control outcomes, counters and recomputed summaries. It runs no NymCode process. Keep the matching benchmark scripts with the report. The digest detects ordinary damage and cannot authenticate a self-reported measurement. The temporary journals are removed after capture, so replay validates the recorded evidence and cannot repeat the disk reads. Cold caches, crash durability, live providers and other operating systems need separate evidence.
