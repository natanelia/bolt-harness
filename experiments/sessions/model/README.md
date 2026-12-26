# Which sessions may a project show?

Suppose Bolt opens directory A, reads the newest checkpoint, then briefly finds directory B at the same path. The next checkpoint belongs to B. By the time Bolt returns its answer, A is back. Looking up the path afresh for every row could leak B’s session ID even if the last directory check passes.

[SessionPage](SessionPage.tla) binds both rows to A before enumeration. If the second checkpoint belongs to B, the page contains only the first ID and marks the result incomplete. If both belong to A, both can appear in order. A final directory mismatch, policy change, revocation or cancellation withholds the entire response, including the indication that a row was skipped.

## Bounds

- The [Rust viewer](../../../src/store/session.rs) ranks up to 50 checkpoint candidates. The model starts after ranking with two candidate IDs and a requested limit of one or two. The newest candidate is either valid or outside the project. Only the second read can overlap the transient replacement. The model tests ten possible outcomes for that candidate.
- A valid empty checkpoint has no latest task. A nonempty checkpoint with a missing task, wrong anchor, denied receipt, outstanding effect or unresolved outcome is withheld. A damaged checkpoint or a different project or policy also fails the row check.
- A hidden row consumes no space on the page. A full page stops the scan. `incomplete` records at least one withheld candidate **actually inspected**. A false value cannot establish that every matching session was found.
- The answer is historical. Listing never restores context or grants, replays effects or claims current evidence.

The [configuration](SessionPage.cfg) checks eight safety invariants and termination under weak fairness. An independent rule computes the expected ordered list of public IDs from the input statuses. The [driver](verify.py) also introduces faulty decisions and tests reachable examples by asking the checker to reject claims that each example is impossible. The `SwapRestored` and `HeldPair` cases distinguish the two outcomes above.

This model treats checkpoint integrity, journal checks, directory identity and authority as supplied observations. It does not verify OS-level identity, ranking, the contents of the Rust executable or a consistent filesystem snapshot. The [CLI checks](../../../scripts/check_sessions.py) and [terminal tests](../../../scripts/check_sessions_tty.py) exercise the implementation separately.

## Recheck from the repository root

Use Python 3.11+, Node and the [locked formal tools](../../../formal/README.md#run-locally). The second command requires the pinned TLC 1.8.0 JAR.

```sh
python3 -ISB experiments/sessions/model/verify.py
python3 -ISB experiments/sessions/model/verify.py --tlc-jar /absolute/path/to/tla2tools.jar
```

The [tla-ts run](report.json) and [TLC run](report-tlc.json) each covered 557 distinct states at depth five, rejected all 25 mutations and reached seven examples. The reports agree on every tested outcome and counterexample length. The viewer experiment runs separately from the archived release suite.
