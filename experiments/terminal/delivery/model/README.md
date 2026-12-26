# When the subscriber stops reading

A controller can record cancellation and still return the wrong exit code. An observed Linux run of Bolt 5.0.0-alpha.8 filled a 4 KiB pipe while delivering a grouped read. Ctrl-C left an intact cancelled receipt. A subsequent output failure replaced exit 130 with exit 5. No terminal event reached the waiting client.

This bounded TLA+ model starts with the strongest task outcome already chosen. It considers the ten statuses from `crates/bolt-core/src/problem.rs`, one successful receipt commit, one JSON output attempt and a single subscriber. Process exit and client observation can finish in either order. The existing `BoltAgent`, `GroupRead` and `Flush` models cover the task verdict, delivery of required pages and receipt persistence separately.

## Four distinct observations

- A stored receipt stays unchanged after delivery.
- A process exit accounts for the receipt and the local output barrier. A failed barrier turns an otherwise successful command into exit 5. An unresolved effect keeps exit 6, cancellation keeps 130 and a required failure keeps 1.
- The subscriber knows the task verdict only after receiving a complete terminal event. Missing output means unknown regardless of the exit code. A later review can recover the saved verdict.
- Output acknowledgement and subscriber observation can differ. The controller can acknowledge a complete terminal that a subscriber never reads. A writer can also complete a frame after the controller stops waiting.

| Route | Complete terminal frames | Writer acknowledged | Subscriber's verdict |
| --- | ---: | --- | --- |
| read | 1 | Yes | Stored task outcome |
| closed | 0 | No | Unknown |
| stalled | 0 | No | Unknown |
| detached | 1 | Yes | Unknown |
| late | 1 | No | Stored task outcome |

The last two rows are modeled possibilities. The six Linux scenarios exercise the first three rows only. A prefix in the pipe does not count as a terminal frame. The model abstracts both an earlier failed page barrier and a newly failed terminal barrier as lack of confirmation. The earlier failure can affect the task before commit.

## Reproduce

From the repository root, set `D` to the directory containing this guide. Use the project's pinned formal dependencies. Each invocation checks the unchanged model first. Mutations must then violate their named invariants. Each reachability probe adds an invariant that denies a desired state and requires a counterexample.

```sh
D=experiments/terminal/delivery/model
python3 -ISB "$D/verify.py" --static
python3 -ISB "$D/verify.py"
python3 -ISB "$D/verify.py" --tlc-jar /path/to/tla2tools.jar
```

There are 220 distinct states by construction. Each of ten verdicts contributes two states before writing, then five routes with four combinations of process completion and client observation. Expect 320 generated states including the two paths to each final state and its self-loop, depth five, 14 mutations and 13 reachability probes.

Check a complete saved Linux pipe series separately. The command compares all six durable outcomes, terminal observations and actual exits with the corresponding reachability cases. It does not launch Bolt. A mismatch returns a nonzero status. The older capture should show `interrupt-pages` as expected 130 and actual 5.

```sh
python3 -ISB "$D/verify.py" --observations experiments/terminal/delivery/candidate.jsonl
```

The observation check relies on the pipe driver for receipt integrity and file preservation. A local digest identifies the selected input without authenticating its origin. The model excludes volatile lookups, commit failures, renderer errors other than partial delivery, wall-clock delays and operating-system scheduling. Weak fairness makes completion a logical property. The model cannot establish responsiveness, timing bounds or correctness of the Rust implementation.
