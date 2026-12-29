# What a chat can learn from a repeated question

NymCode may remember which lines to open or which whole-project search to repeat.
It must inspect the current source and ask for a new answer under the current
grant. Even a perfectly matching old answer has no evidentiary value.

[Learning.tla](Learning.tla) and [Learning.cfg](Learning.cfg) describe the
session learner as of `c4ed126`, including the two delivery checks from
`ae8aff7`. The experiments are offline. They use no account, project data or
provider. The [paired report](Learning.report.json) records 1,912 generated
states, 956 distinct states and a maximum BFS depth of 14 for each engine.
Both TLC 1.8.0 and tla-ts 0.0.24 check 31 invariants, eventual completion
under weak fairness, 183 negative controls and 42 reachability witnesses.

## Runtime map

| Properties | Implementation and expected behavior |
| --- | --- |
| `Switches`, `Erase` | [Learner::command and forget](../src/chat/learning.rs), [chat controls](../src/chat.rs). Session learning starts in auto. Turning learning off discards its state. Reset, rejection, revision feedback, help changes and forgetting preserve the off preference. Re-enabling cannot resurrect an example. |
| `Generation`, `Prefix` | [Memory::observe and forget](../src/chat/memory.rs), [Session::project_access](../src/chat/start.rs), [Access::inspect and save](../src/store/trust.rs). Intentional renewal in this chat drops the learner even if permissions stay the same. It can preserve the cache namespace. External renewal, revocation, a different account session or a changed project binding drops both. A hook or advice cannot grant access. |
| `CompleteReports`, `Usage` | [cited_reads, token_cost and uncached](../src/chat/learning.rs). Both arms of a selector trial need token reports and explicit cache counts for every decision. The cost comparison includes output, even for fully cached input. |
| `Receipt`, `Ranges`, `Effort`, `Completeness`, `Minimized` | [Learner::settle](../src/chat/learning.rs), [Lookup::fresh_range](../src/obligation.rs), [validate_ranges](../src/edit.rs). Learn from a clean, answered project question with 1–3 disjoint cited ranges, at most 100 lines each and 4,096 bytes combined. Retain selectors, digests and counters. Reject incomplete, edited, coached or redundant work. |
| `Literal` | [identifier and cited_reads](../src/chat/learning.rs), [Lookup::fresh_literal](../src/obligation.rs), [Workspace::search_limited](../src/edit.rs), [Agent::note_search](../src/agent.rs). The optional alternative requires a single explicit identifier in backticks, the matching whole-revision search and one exact line citation. A path-scoped lookup cannot qualify. |
| `Scope`, `Expiry`, `Selection` | [Agent setup](../src/agent.rs) and [Learner::prepare](../src/chat/learning.rs). Only a self-contained, read-only project question with automatic help can reuse the selector. In particular, check raw restore, focus and session arguments before receipt fields are populated. An interrupted read or control retires before another attempt. |
| `FixedRights`, `OpeningRead`, `Dispatch`, `ReplyGuard` | [Agent::guard, learned_read.take and intent](../src/agent.rs). A permitted opening runs once. A named search takes the identifier from the current goal and reruns against the entire sealed scope. Only the ordinary requested decision can send data. A lost response remains pending. |
| `Precommit`, `Settlement`, `Evidence` | [Receipt::prepare_delivery and Journal::commit](../src/store.rs). Prepared data is insufficient. Require fresh evidence, a new decision and successful checks on both sides of durable Delivery. A later failure can produce Withheld. |
| `LateRevocation`, `RetireOnChange` | [Agent terminal delivery](../src/agent.rs) and [Access::guard](../src/store/trust.rs). A late policy or saved grant change can suppress terminal content after settlement. A different, independently cited current answer can be displayed while the routine retires. |
| `Cadence`, `Baseline`, `Regression`, `Credit`, `Bound` | [Learner::prepare and settle](../src/chat/learning.rs). After three wins deliberately omit the opening once. Update the comparison only on an eligible control. Preserve prior credit on failure and stop retrying the retired routine. |
| `SingleUse`, `CurrentOnly` | [Learner::consume_difficulty](../src/chat/learning.rs), [recovered_operation and project](../src/guidance.rs). A separate recovery timestamp is consumed by the next matching task. A hint can use a current file or span within available space on an already requested turn. |

## Finite experiments

The initial state selects one of seven experiments. Each begins with a valid
local precondition unless the chosen case explicitly breaks one. Their union
does not explore arbitrary interleavings of every task in a real session.

1. **Controls.** Start from an enabled, populated learner or a disabled empty
   learner. Exercise one command or external event. The old grant denotes the
   binding held in memory. A restart loses it and returns to automatic help.
   A saved project permission may still exist. The chat command `/forget`
   clears conversation history, prefix and learner while preserving permission.
   `/learning reset` only clears learner state. Neither erases task receipts.
   `/forget ID` for a separately reviewed suggestion is outside this model.
2. **Usage.** Enumerate 1–4 decisions, that many attempts or one more, every
   possible report count up to the number of decisions, and every number of
   cache observations up to the report count. Aggregate input is 0 or 8,
   output 0 or 2 and cached input 0, 4 or 8. Counts obey the input bound.
   Unknown coverage has no usable cost. An explicit zero is known.
3. **Observation.** Enumerate 0–4 reference counts and 1–5 decisions around
   the enrollment rule of 2 through one plus the number of cited ranges.
   Model the boundary sizes and one receipt, selector or lookup fault at a
   time. The named search path has exactly one reference. The implementation
   requires a single unescaped ASCII identifier up to 64 bytes, a unique
   literal hit and a line of at most 1,024 bytes. [Citation.tla](Citation.tla)
   covers why a nonoverlapping count alone is insufficient.
4. **Selection.** Evaluate one eligible old selector of each kind just before
   or at the control threshold. The twelfth subsequent preparation can still
   use the selector. A skipped preparation also consumes lifetime. The next
   one expires it. Time advances from creation at millisecond 1 to age
   1,799,999 or 1,800,000 ms, or runs backwards. Revision changes force a new
   observation. A different exact goal cannot use the previous opening.
5. **Use and delivery.** Run one representative repeat through opening,
   dispatch, reply, pre-delivery and post-delivery checks and terminal output.
   A fault can arrive at any one barrier. An observed revocation, renewed
   generation, changed account, policy, source, budget or I/O failure stops
   the affected path. At the last UI boundary the model samples policy and
   the saved grant, as the code does. A settled answer can exist without
   being displayed. If the final display is withheld, the next observation of
   a changed binding clears the learner before it can be used. `recorded` means an accepted answer after both barriers.
   A failed or pending receipt can still exist. `calls` counts the single
   normal decision in this experiment. Multi-decision failures are tested in
   the separate cost experiment.
6. **Removal.** Run the full 12-turn cycle for a two-range example with the
   synthetic counts below. Inject disagreements, incomplete reports and
   interruption on a trial or a control. Change the costs immediately after
   a control to distinguish a comparison with an obsolete baseline.
7. **Coaching.** Cross ten prior outcomes with twelve next-task conditions.
   A recovery signal carries only time and work family. After a source change
   it can still trigger help built entirely from current inputs. A different
   family leaves it pending. An eligible task consumes it even if the example
   does not fit. Turning session learning off leaves independent within-task
   guidance subject to the selected help level.

| Synthetic path | Decisions | Input | Output | Cached input | Total | Uncached plus output | Context bytes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Observation | 3 | 100 | 20 | 50 | 120 | 70 | 100 |
| Successful shortcut | 1 | 60 | 10 | 20 | 70 | 50 | 60 |
| Later control | 2 | 80 | 10 | 40 | 90 | 50 | 75 |

With three wins before the first control and six afterward, the synthetic
ledger credits 12 decisions and 270 reported tokens. Total tokens and prompt
bytes must fall strictly. Uncached plus output may stay equal. A subsequent
shortcut with 60 uncached plus output would beat the original 70 but exceed
the new 50. The `UncachedRise` witness shows retirement with no credit for that
attempt. These are arithmetic examples. No inference cost, effective hit rate,
wall time, user benefit or answer quality was measured.

## Verification boundaries

- Identity and digest checks are modeled as exact equality. The project seal,
  the trusted UI, receipt derivation, parser, inventory, grant generation,
  per-turn accounting and storage primitives are assumed correct. A changed
  credential session means a changed registration identity. Routine refresh
  of a token in the same session is distinct. The prefix field denotes the
  local namespace only. Providers control their actual caches.
- A stop represents a failure observed at a named guard. This model cannot
  guarantee detection of a change between checks. The temporal property
  requires eventual progress of enabled steps, including completion of each
  opaque operation. It proves termination of these finite experiments under
  that assumption. It gives no real-time bound.
- The model covers an ephemeral read selector and generic coaching only.
  The learner cannot persist a selector, install a tool, run model-authored
  code or transfer authority. Equal text and citations are a regression check. Human judgment
  is still needed to assess correctness. See [ChatPermissions](ChatPermissions.tla)
  for grant lifecycle and [Guidance](Guidance.tla) for within-task help.
- This is a model of the Rust protocol. The report fingerprints its formal
  inputs. It does not certify a binary. The separate
  [conversation harness](../scripts/check_conversation.py) exercises the Rust
  path with a synthetic local endpoint, including source changes, incomplete
  counters, named searches, negative examples and explicit controls.

## Reproduce offline

From the repository root, use the already installed engines and the pinned
TLC jar described in [formal setup](README.md). The output path must be new.

```sh
python3 -ISB formal/check_learning.py --tlc-jar "$TLC_JAR" --jobs 1 --out /tmp/Learning.new.json
python3 -ISB formal/check_learning.py --audit /tmp/Learning.new.json
python3 -ISB formal/check_learning.py --audit
python3 -ISB formal/test_learning.py
```

Each mutation alters exactly one source site and must violate its named
property at the specified shortest trace length, counting the initial state.
Witnesses assert the complement of a reachable condition on the unchanged
actions. Checker errors and incomplete searches fail the run. The offline
audit compares versions, graph counts, all traces and source digests. It
cannot establish independent authorship of a local report.
