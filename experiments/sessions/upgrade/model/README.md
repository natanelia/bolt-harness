# Does a verified patch survive a checker upgrade?

An alpha.8 developer first tries `Grey → Red`. The repair `Grey → Gray` passes three checks on the original file and three on the candidate. The developer exports the patch. Alpha.9 can still show that alpha.8 recorded a verified result. With a new checker, the six old contract claims become stale. A fresh assessment of the same external patch gets its own task and contract.

[ReceiptUpgrade](ReceiptUpgrade.tla) models this case from the [offline upgrade exercise](../../../../scripts/check_cross_journal.py). Its three rows count the old spelling, the new spelling and the surviving comment, in that order.

| Revision | Grey | Gray | Comment | Role |
| --- | ---: | ---: | ---: | --- |
| Grey | 1 | 0 | 1 | Required baseline |
| Red | 0 | 0 | 1 | Wrong answer, even though Grey is gone |
| Gray | 0 | 1 | 1 | Required candidate |

## Boundaries

- Recovery preserves the old verdict and both private journal references. It never marks those records current, restores context, restores grants or repeats effects. A separate review checks freshness. The same-checker branch keeps all six claims when the other inputs remain fixed.
- Under the changed checker, exporting from the old task and checking the retained candidate return stale. Continuing the earlier failed task with `--from` would change its frozen contract and is blocked.
- The external route supplies the original diff, the same file selection and a full `--expected-revision`. Both accepted observations must identify the new contract and correct revision. Each must include all three expected rows. A changed source, a revoked grant or an unconfirmed durability barrier withholds the positive result. Certification records a new task without modifying the original.
- A separately authorized read can extend the session. Its historical references then cover the failed attempt, the verified alpha.8 repair and the alpha.9 answer. The independent patch check runs outside that session. A full audit checks each referenced journal in order, stopping at the first torn or unsettled one.

The [session model](../../../../formal/Session.tla) covers one turn and its durable attachment. [Regrade](../../../../formal/Regrade.tla) covers eligible stored candidates and expanded contracts. This model focuses on what changes when a completed check belongs to an older checker.

## Replay

From a trusted Bolt source root, use Python 3.11 or later. Install the locked `tla-ts` dependency in `formal`. The TLC run also requires Java and the pinned TLC 1.8.0 JAR.

```sh
LAB=experiments/sessions/upgrade/model
python3 -ISB "$LAB/verify.py" --static
python3 -ISB "$LAB/verify.py" > "$LAB/report.json"
python3 -ISB "$LAB/verify.py" --tlc-jar /absolute/path/to/tla2tools.jar > "$LAB/report-tlc.json"
```

The static check validates the mutation sites, the probe definitions and the expected graph size without launching a checker. The full driver requires the [invariants and termination property](ReceiptUpgrade.cfg), 40 separate mutation counterexamples and 15 reachability traces. Each mutation must violate the intended invariant. Each witness must violate a temporary assertion that its terminal state is unreachable. A syntax error or timeout fails the run. Use `--model-only` to inspect the unmodified graph without the mutation or witness suites.

The independent path count predicts **40 distinct states**, **63 generated states** and **depth 12**. There are four states through review, three historical responses and four import outcomes. Two groups of five observations precede four delivery outcomes. The session adds two selection outcomes, four audit scenarios and nine journal visits. Each of the 23 terminal paths adds a self-loop. Two engines exploring the graph count the same states.

## Scope of the result

The model fixes the project, policy, age, approved bytes and three examples. Checker and contract names stand for full identities. The expected revision check pins the postimage. The offline exercise separately compares the actual base, candidate, patch digest and byte count across receipts. A caller checking an arbitrary diff cannot infer historical equality from the candidate ID alone.

The modeled damage affects a copy after a new turn. Only `bh session ID --audit` replays the entire history. Ordinary attachment checks the latest task. The read denial and several evidence faults are separate branches. The model abstracts the exact unsuccessful status of a failed grade or final barrier. It assumes trustworthy input capture, effect reconciliation and durability signals and checks termination under weak fairness. It cannot establish actual filesystem safety, model behavior, native platform compatibility, checker completeness or correctness of the executable.
