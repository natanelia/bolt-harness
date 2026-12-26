# When an interrupted reader never drains

Measure how quickly an attached Linux client sees the end of a Bolt process after sending SIGINT during a blocked grouped read. Compare a reference build and a maintenance build on exactly the same synthetic source. An exit code of 130 is required for cancellation. A process without a terminal event still needs independent review of its local receipt.

## Reproduce on Linux

Use the trusted Bolt repository root with Python 3.11 or later, a 4 KiB page size and Linux pidfd support. The run uses two trusted local executables. It makes no provider calls, opens no network socket and executes no guest or project code. It declines a managed session. Keep existing policy intact. Select a private output location with a fresh name. Run the two-pair pilot separately before the 100-pair campaign. Use an available CPU set and keep the affinity unchanged.

```sh
D=experiments/terminal/paired-output
CONTROL=/path/to/alpha8/bh
CANDIDATE=/path/to/maintenance/bh
python3 -ISB "$D/test_paired.py"
taskset -c 0-3 python3 -ISB "$D/paired.py" --control "$CONTROL" --candidate "$CANDIDATE" \
  --pairs 2 --out pilot.jsonl
taskset -c 0-3 python3 -ISB "$D/paired.py" --control "$CONTROL" --candidate "$CANDIDATE" \
  --pairs 100 --out pairs.jsonl
python3 -ISB "$D/paired.py" --audit pairs.jsonl --control "$CONTROL" --candidate "$CANDIDATE"
```

For a records-only replay, omit both binary paths. The replay validates the stored identities and exact study and fixture drivers. Providing both paths additionally compares executable size and SHA-256 without invoking either. The closing digest detects accidental corruption. It cannot attest to the host, processes or authorship.

## What happens in each trial

1. Start a fresh `bh ask --provider session` in a temporary home, project and state directory. Give it read-only access to the [regression fixture](../../../scripts/check_client_output.py). The only input file is a generated TypeScript file. Read the plan and initial decision prompt.
2. Queue a grouped inspection and a complete finish action together. Keep stdin open and stop consuming stdout. Check the kernel's pipe capacity and unread byte count. Both must be 4,096. Check that the process is still alive. The output reader will never drain the pipe to let the process exit.
3. Read the monotonic clock immediately before `pidfd_send_signal(SIGINT)`. Use an already registered `poll` on the pidfd. Read the clock again as soon as it returns and require `POLLIN`. Capture the process status afterward. The result includes signal dispatch, controller work, shutdown and observer wakeup. It excludes setup, pipe filling, status collection, review and recovery. No timed `wait()` polling controls the measurement.
4. Compare the surviving pipe prefix with the expected first 4,096 bytes of the first source page. The queued finish must never complete. A complete terminal event is impossible in that prefix.
5. Reopen the local journal in fresh `bh review` and `bh recover` processes. Require a cancelled receipt, one decision, unchanged source metadata and bytes, an unchanged journal and no answer, effects, replay or restored grant. Check the base revision against the fixture, the checker against the initial plan and other launches of the same build, and all three recovery records against the same task and revision.

## Interpret the report

Pair zero is an excluded warm-up with its own summary. A deterministic shuffle puts each build first in half of the measured pairs. Each result includes the count and nearest-rank p50 and p95 times in nanoseconds. The paired difference is computed as candidate minus control in each pair before sorting. Negative values mean the candidate exited earlier. Exit counts and wrong-exit counts are independent of speed. Every measured exit contributes to the timing distribution, including an erroneous exit of 5. A wrong candidate exit returns failure after the report is printed.

A missed watchdog, unexpected scope, incomplete receipt or invalid delivery condition stops collection. The driver preserves the failure row and rejects the incomplete series. Preserve that file and its error output. A new attempt uses a new path. This narrowly tests one local pipe and a single task shape. File caches may be warm, and the first observed full pipe does not locate a controller thread or prove it reached a particular barrier. The result says nothing about network cancellation or guest teardown.
