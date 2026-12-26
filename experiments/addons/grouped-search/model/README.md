# Can a group of searches share one check?

An extension asks for `["aba", "missing", "ba"]` on a selected file with 25 lines of `ababa` and one occurrence of `one`. Another file contains `missing` and is outside the selection. A valid result has three ordered rows.

| Literal | Non-overlapping matches | Hits shown | Truncated |
| --- | ---: | ---: | --- |
| `aba` | 25 | 24 | Yes |
| `missing` | 0 | 0 | No |
| `ba` | 50 | 24 | Yes |

The first literal cannot spend the last literal’s preview allowance. The negative result depends on the whole selection and must retain evidence too.

## What the model checks

[SearchGroup](SearchGroup.tla) models one explicit `tools.search({queries})` in an agent program against an already selected workspace. It checks these properties.

- The group has two to four distinct permitted literals and no mixed selector. Validate every member and reserve the full cost before entering the host callback. A decoded prefix alone cannot enter it.
- The program has eight shared calls. A group of four spends four. Calling it through `tools.extension` inside a program spends five including the wrapper. A direct named tool has no such wrapper charge. With only four calls left, the nested attempt spends its wrapper call and stops with three left.
- An initial guard must pass before the first lookup. Each completed lookup records its own literal, count and sealed revision. Interruption can leave private evidence for the completed prefix. The client receives no partial group.
- The final guard must pass before releasing the result. A changed source, changed pack or revoked authority suppresses the reply. A current and complete group must be delivered. The model checks eventual termination under weak fairness.

The oracles use a separate list of eligible shapes and an explicit result table. The driver requires a counterexample for each of 20 deliberate changes and a concrete trace into each of ten intended outcomes. These include a group fitting exactly, an unaffordable nested request, an invalid last member and a changed pack after the last lookup.

## Replay

Use Python 3.11 or later from a trusted Bolt source root with the locked `tla-ts` package installed in `formal`. Set `LAB` to the directory containing this guide. The TLC run also needs Java and the pinned TLC 1.8.0 JAR.

```sh
python3 -ISB "$LAB/verify.py" --static
python3 -ISB "$LAB/verify.py" > "$LAB/report.json"
python3 -ISB "$LAB/verify.py" --tlc-jar /absolute/path/to/tla2tools.jar > "$LAB/report-tlc.json"
```

The first command checks the mutation sites and independently counts the finite paths. It runs neither model checker. A full check uses the [same configuration](SearchGroup.cfg) with each engine. The driver rejects coverage different from 1,457 generated states, 1,050 distinct states and depth ten. Only count the distinct states once across engines.

The count follows from ten input shapes, direct and nested entry, and zero through eight calls remaining. Each of the 180 initial states has a rejection or pre-guard denial. All but ten reach the plan. Thirty-three can reserve a valid group. Each of these adds a precheck, a full result, four final guard states and four terminations, plus one read state and one possible interruption per literal. Their 95 reads give 1,050 distinct states in total. Each of the 407 terminal states adds a self-loop.

Both [tla-ts](report.json) and [TLC](report-tlc.json) reached 1,050 distinct states and agreed on all 20 mutation rejections and 10 positive examples.

## Limits

The model assumes the host’s guard detects changes and the selected bytes stay fixed during the grouped scan. It samples the effective change at the final guard. It does not establish filesystem consistency, actual provider transport, timing, caller identity, parser correctness, evidence deduplication across operations or disclosure safety after that guard. Invalid literals and malformed arguments are abstract cases. The table represents counts and hit limits. Concrete spans, bytes, ordering within each hit list, output-size limits and the compiled Rust behavior require the independent CLI tests. The standalone `bh code` command uses separate authorization and source confirmation and stores no task receipt.
