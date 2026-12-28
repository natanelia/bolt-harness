# Ordered reader with a shared writer

[CompactReader.tla](CompactReader.tla) checks the scheduling protocol in
[reader.patch](../reader.patch) and the existing helper loop in
[readers.rs](../../../../src/source/scan/readers.rs). The prior
[ReaderLanes](../../dispatch/model/ReaderLanes.tla) experiment places a shared
writer first. Here the writer reads the last group of each complete wave
and holds its outcome until the earlier replies are consumed in order.

## Checked result

[TLC 1.8.0 and tla-ts 0.0.24](CompactReader.report.json) each explored
38,984 generated states, 19,510 distinct states and a maximum depth of 35.
Both completed the safety and termination checks, detected all 14 mutations
and reached all 14 witness schedules at matching depths. These results cover
the finite scheduling model under the assumptions below.

## Scope

A group is a bounded batch of files. The model covers one observe or recheck
pass. Groups are zero based. Each helper owns one or two frames and a FIFO
of equal capacity. The writer keeps one reusable frame. The 22 configurations
cover these group counts for both buffer depths.

| Readers including writer | Groups | Experimental builds |
| --- | --- | --- |
| 2 | 0, 1, 3, 4, 5 | `pair` with one frame per helper |
| 3 | 0, 1, 5, 6, 7, 8 | `compact` with one, `buffered` with two |

The two-reader, two-frame case is a model control.
[prepare.py](../prepare.py) defines the three builds.

- `issued` identifies the next group and the only permit. Metadata lookups
  can run concurrently. `Take` records their decision when the permit arrives.
  `Issue` requires a successful decision and a free frame. It advances
  the permit before the body read finishes. The final group retires it.
- `Read` resolves a body in either order relative to other lanes. A frame
  reserves its reply slot. A helper rejecting preflight waits for reply
  space without taking a frame. `written` advances the committed prefix and
  recycles one frame at a time. A short final wave waits only for its helpers.
- `lost` models an endpoint disappearing before a read. `DropAfterWrap`
  exercises a disconnect when the permit returns to a failed helper's
  lane after its earlier handoff. `Outcome` and `Ordered` require an earlier
  failed group to win over a later fallback or disconnect.
- `Cancel` means an observed stop at a guard. Already started reads may
  settle. A read error alone leaves the clock live. After the writer stops
  committing, a queued permit and available frames can still admit helpers
  up to the next writer slot. `ClosingReads` exercises groups 3 and 4 after
  the writer's group 2 fails. The committed prefix stays at two. `Join`
  covers dropping remaining channels and waiting for active reads.
- `Progress` checks for an available step even without cancellation.
  `Terminates` assumes weak fairness of the whole step relation. I/O,
  metadata and disconnect notification must eventually return.

Channel operations, frame recycling and guard checks are abstract events.
The model bounds group frames and reply slots. It leaves byte accounting,
filesystem behavior, arbitrary Rust interleavings and timing to other tests.

## Reproduce offline

Use the pinned dependencies from [formal](../../../../formal) and set
`TLC_JAR` to the local TLC 1.8.0 jar. From the repository root run

```sh
model=experiments/search/compact/model
python3 -ISB "$model/test_check_compact.py"
python3 -ISB "$model/check_compact.py" --audit
python3 -ISB "$model/check_compact.py" --tlc-jar "$TLC_JAR"
```

The last command runs both checkers and compares their combined output
byte for byte with the saved record. Append `--record NEW_PATH` to create
a separate record at an unused path or `--replay graph` to check only the
11 invariants and termination. A full run also checks 14 injected faults
and 14 reachable schedules at the pinned trace depths.
Depth includes the initial state. A witness negates one schedule predicate
in the original model. For example, `--replay extra_frame` removes the
frame check and must violate `Bounded` in eight states. `--replay TwoPages`
demonstrates legal overlap of the next wave with the current writer.

`--audit` checks inputs, checker versions, graph sizes and trace summaries
without running the engines. It assumes a trusted record. Independent
reproduction requires the full run.
