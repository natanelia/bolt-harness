# When a repeated folder search needs a second walk

[ObservedFolder.tla](ObservedFolder.tla) checks the live comparison at
`37d41ade39b95a1834e5cc1597a10ba4acad5f3d`. The [earlier model](../folder/README.md)
shows a moving match that a repeat search could miss. Here the first walk
still reads every eligible file. **A reported write, an overflow or missing
watch coverage prevents the search from relying on that walk alone.**

## What happens to a moving match

An earlier search saw `(41, 7)`. During the repeat for 43, the disk goes from
`(41, 43)` to `(43, 43)` to `(43, 7)`. The search reads the first file before
the writes and the second file afterwards. The observed `(41, 7)` matches the
earlier comparison. Assume the files stay at `(43, 7)` for any second walk.

| Watch outcome | Unchanged folder | Moving match |
| --- | --- | --- |
| Write reported in the root or a nested directory | Recheck, then return the result | Recheck, then refuse the disagreement |
| No monitor or incomplete coverage | Recheck, then return the result | Recheck, then refuse the disagreement |
| Queue overflow, lost watch or read error | Recheck, then return the result | Recheck, then refuse the disagreement |
| A covered monitor returns no events | Return after one matching walk | If both writes went unreported, the search can return zero |

The [Linux fixture](../../scripts/check_sandbox_moves.py) exercises the
reported-write schedule for project and Sandboxed searches in flat and nested
trees. The model uses the same order of reads and writes. The `old_shortcut`
control ignores the monitor and lets the moving miss through again.

## What the four operations check

| Operation | Behavior in this model |
| --- | --- |
| `project` | [Scan::run](../../src/source/scan.rs) with a recent content search needs a matching path, policy and revision to omit verification. A new stable revision can succeed after a second walk. |
| `folder` | [folder::find](../../src/source/scan/folder.rs) starts watching only for a previously searched path. The proof binds the path, complete originals and grant token. The `NewGrant` case deliberately supplies an older proof to this helper, independently of the terminal's reset. |
| `guard` | [Proof::check](../../src/source/scan/folder.rs) rejects a mismatch against an existing private pin immediately. A matching comparison with activity or unavailable coverage gets one more walk. This case includes a final caller permission check. |
| `tree` | [Scan::verify_tree](../../src/source/scan.rs) checks that any second walk agrees and returns the observed identity for its caller to compare. It receives no old pin. |

[Activity](../../src/source/scan/activity.rs) represents one Linux monitor
per watched walk. Registration precedes reading. The model covers failure to
start, unsupported storage, a failed child registration, crossing a device
and exceeding the 256-directory allowance. The limit case compresses the
first 256 registrations. Only a would-block read on a covered monitor counts
as quiet. The monitor is consumed at the poll. Verification collects no hits.

## Bounds and evidence

There are 134 scenarios. Each starts at one comparison against a known prior
tree or at a fresh search. Two tokens stand for all eligible bytes with
other metadata fixed. The model varies path, grant or policy and includes a
nonmatching file changing from 7 to 8. It assumes stable individual reads,
distinct identities, and a stable disk during the fallback walk. It samples
permission loss at entry, during walks, before fallback and at final release.

**No atomic snapshot is guaranteed.** `MissedWrite` models a single change
to the first file after its read with no corresponding notification. The
guard can accept the old identity. `SilentMove` models both moving writes
going unreported. `AfterPoll` allows a write just after the last poll. These
cases bound what a quiet result establishes. They do not measure event loss.
The model assumes the given monitor outcomes and does not verify the
kernel, the Rust implementation, caller delivery or arbitrary write schedules.

[The paired report](ObservedFolder.report.json) records 1,104 generated states,
970 distinct states and depth 8 on each checker. Both check eight safety
invariants and termination under weak fairness, detect 25 single changes and
reach 18 witnesses. Each control must violate its named invariant at the
expected shortest trace length, counting the initial state. Witnesses
negate a reachable condition on the unchanged model.

Run from the repository root with the revision available locally. The audit
checks historical source and fixture hashes, local model and driver hashes,
checker versions and every recorded result. Fresh runs require the
[pinned offline tools](../README.md#run-locally) and `TLC` set to the local
1.8.0 JAR. The driver runs tla-ts 0.0.24 and TLC with one worker, 160 MiB of
Node old space and a 128 MiB Java heap. A full run compares its report byte for byte. Add `--record NEW_PATH`
for a separate capture. These commands run no Rust fixtures.

```sh
taskset -c 4 python3 -ISB formal/observed-folder/check_observed.py --audit
taskset -c 4 python3 -ISB formal/observed-folder/test_evidence.py
taskset -c 4 python3 -ISB formal/observed-folder/check_observed.py --tlc-jar "$TLC"
taskset -c 4 python3 -ISB formal/observed-folder/check_observed.py --tlc-jar "$TLC" --replay SilentMove
```
