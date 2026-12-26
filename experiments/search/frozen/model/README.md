# Can an old search answer a new question?

Suppose a search found no callers of a function. A developer then adds one. A historical answer can still say there were no callers **in the captured revision**. To make that claim about the working tree again, Bolt would need to check the entire selection, including files that had no matches. A new caller invalidates the claim.

[The model](FrozenSelection.tla) follows one explicit capture and one follow-up. It requires a screened first walk, an independent matching second walk and a fresh permission check before showing any result. A match covers membership, bytes, file identities and omissions. The authorization scope includes the principal, project and filters. Policy is checked separately, including the omission rules.

A later question needs current authority for the same scope, policy and revision. An invalid seal, cancellation, revocation or restart prevents disclosure. A historical read stays labeled historical and requires no further walk. A separate currency check needs a third matching walk and no known change before release. Neither path grants a right to edit, narrow scope, contact a provider or certify a test.

## Run the bounded checks

Use the source root, Python 3.11+, Node and the locked `tla-ts` dependency already installed under `formal`. Set `LAB` to the directory containing this guide.

```sh
python3 -ISB "$LAB/verify.py"
python3 -ISB "$LAB/verify.py" --tlc-jar /absolute/path/to/tla2tools.jar
```

The [configuration](FrozenSelection.cfg) checks eight safety invariants and termination under weak fairness. The [driver](verify.py) runs the model in isolation and then checks deliberate mistakes. The [saved report](report.json) includes 241 distinct states at depth seven, 19 rejected mutations and five reachable examples. For each example, the driver asks the checker to prove the example unreachable. A counterexample confirms the path actually exists.

The optional second command uses the [TLC installation from the release checks](../../../../formal/README.md#run-locally). The [TLC report](report-tlc.json) from 1.8.0 and the tla-ts 0.0.24 report agree on all counts, counterexamples, trace lengths and witness labels.

This research exercise is separate from the release suite. It abstracts comparison, screening and seal verification as outcomes. It cannot establish the Rust implementation, simultaneous filesystem consistency, actual memory use or speed.
