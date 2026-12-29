# Can a model finish one small edit safely?

A developer asks to change `Grey` to `Gray` on one line. The model can
send an exact replacement and a closing summary together when that turn
offers both. In Trusted project chat this saves a second call. The model
might say “All required tests passed.” The controller records **Unverified
patch** and a partial verdict. The text cannot select or satisfy a test.
A request with a selected contract must take the ordinary checked path.

[GuidedFinish.tla](GuidedFinish.tla) models the shortcut introduced in
`2982e84`. [ChatPermissions](ChatPermissions.tla) covers the underlying
grant and [TrustedSave](TrustedSave.tla) covers multi-file installation,
replay, backup retention and review. This model checks the handoff from
a single model response through those boundaries.

## Implementation map

| Rules | What must hold |
| --- | --- |
| `Shape` | [Action::parse and explicit_summary](../src/provider.rs) distinguish omission from null or malformed completion. An explicit pair requires one exact edit, one nonempty old string, a replacement with no CR or LF and a nonblank screened summary. |
| `Unique`, `Preserve` | [Workspace::change](../src/edit.rs) searches again one scalar past the first start. A second overlapping match rejects the edit. An accepted edit preserves the complete prefix and suffix. |
| `Offered`, `Stable` | [guidance::project](../src/guidance.rs) tailors the current example. The [provider schema](../src/provider.rs) can advertise the same structure in Read only, Trusted and Full access. Its presence grants no authority. |
| `Current`, `Blocked`, `NoEffect` | [paired_finish](../src/guidance.rs) and [Agent::agent_loop](../src/agent.rs) require Trusted project access, the current decision's cue, a sole short editable span and a fresh grant after the wait. Lost provider acknowledgement stays unresolved. A forbidden pair cannot start even the baseline. |
| `Ordinary`, `Exact`, `PrivateFirst` | [Agent::chat_baseline, act and install_revision](../src/agent.rs) and [Workspace::install](../src/edit.rs) keep ordinary changes available. Reject a failed baseline, exhausted edit allowance, stale handle or mismatched bytes. Append a private revision before using the conclusion. |
| `Conclusion`, `NoPromotion`, `Calls` | [Agent::act and finish_unchecked](../src/agent.rs) require a fresh guard after sealing. Only the checked control can verify. An ordinary unchecked edit needs a separate finish. The [terminal heading](../src/ui/conversation.rs) uses the receipt status. |
| `Explicit`, `Accounted` | [Receipt::installable and Access::publish](../src/store/trust.rs) require durable private delivery, no outstanding effect and current authority over the selected revision and target. Partial installation eligibility requires exactly one problem, no selected contract and an explicit finish. |
| `Durable`, `Fresh`, `Lost` | [Access::publish](../src/store/trust.rs) preserves the original and records intent before [file exchange](../src/source.rs). Recheck the grant and both files before exchange. A post-exchange race or crash leaves an uncertain result. |
| `Acknowledged`, `Recovery`, `Stop`, `Verdict`, `Complete` | [Receipt::saved and Access::publish](../src/store/trust.rs) require matching postimages and a confirmed final frame before reporting saved. A late cancellation can coexist with saved files. Fault-free positive controls must actually finish. |

## Bounds

The [paired report](GuidedFinish.report.json) records 1,084 generated states,
619 distinct states and depth 10. Each engine checks 24 invariants and
eventual termination under weak fairness of the next step. The
[driver](check_guided_finish.py) also checks 111 deliberate mutations and
27 reachable witnesses. A mutation must violate the specified invariant at
the expected shortest depth. A witness adds the negation of the desired
state as a separate invariant and leaves the transitions intact.

- **Parsing** varies one invalid field at a time, with the valid summary at
  512 bytes and the valid replacement at 1,024 bytes. Other cases exceed the
  limits by one. Fields stand for the corresponding parser outcomes.
- **Text** covers all 196 combinations of a one-to-three scalar span and
  old text drawn from two symbols. The inserted token is distinct. An
  independent check reconstructs the original from every possible split.
  The response path uses one representative match, one miss and an overlap.
- **A task** starts just before the response, with one cue and one proposed
  change. Representative off-path contexts include an old cue, absent
  access, mismatched policy, a selected check and a renewed grant. Some
  combine a generic cue or schema with rights the normal UI would withhold.
  They challenge the executor independently of prompt generation.
  `calls` counts decisions starting at this boundary. `second` starts on
  decision two. The no-progress case groups two later fruitless decisions.
  A rejected combination ends this experiment at denial. A fresh
  subsequent request belongs to another decision.
- **Publication** models one file and one fault at a named boundary. A
  successful private append is distinct from durable delivery. The
  `swapped` field means exchange attempted. An interrupted exchange may
  have changed the checkout. `verified` records the independent grade,
  `saved` the acknowledged installation and `lateStop` the separate
  cancellation or deadline outcome. `deliveredVerified` is the specific
  claim that a verified candidate was successfully installed. An uncertain
  save cannot support that claim. `finished` records that the live controller
  accepted an explicit summary after a private edit. Restart recovery
  relies on the recorded install intent as modeled by TrustedSave.

The model assumes trustworthy byte comparisons, binding checks, serial
journal records and independent check results. It does not decide whether
an edit answers a developer's question, prove OS behavior between guards
or predict latency or cache reuse.

## Linux terminal regression

[check_guided_finish_runtime.py](check_guided_finish_runtime.py) used the
Linux x86-64 development executable from `2982e84`, SHA-256
`c5a2354b07bd4275fae22cdbb78679f9fc1c2041d4144dcbc3a905fed280a205`.
It ran 16 generated tasks and 21 scripted decisions over the local fixture
socket. No hosted inference, guest or project code execution was used.

Four saves stayed partial. They exercised an unsupported model claim, a
new cue on the second decision, a separate finish and the exact UTF-8
byte limits. A fifth private edit produced one partial issue after two
consecutive invalid decisions. It lacked an explicit finish and stayed
private. Eleven other cases produced no candidate and preserved the checkout
or a concurrent editor's change. They covered a stale cue on decision two,
revocation, renewal with identical rights, a same-size same-mtime rewrite,
an overlapping non-ASCII match, null, a no-op, an inserted line break and
each byte limit plus one.
The driver rereads every receipt and checks host status, check counts,
timing labels, the unchanged neighbor and original bytes for each save.
It rejects a conclusion adopted from a denied edit and a model claim
shown ahead of the unverified heading. The
[existing save regression](../scripts/check_saved.py) separately exercises
torn journal frames and backup damage.

## Reproduce

Use [the locked engines](README.md#run-locally) and a new report path.
The audit and unit tests run offline without either checker. The PTY
test needs Python 3.11 or later, Linux, local sockets and an existing
writable scratch directory. It removes the generated projects on exit.

```sh
python3 -ISB formal/check_guided_finish.py --tlc-jar "$TLC" --jobs 1 --out /tmp/GuidedFinish.new.json
python3 -ISB formal/check_guided_finish.py --audit /tmp/GuidedFinish.new.json
python3 -ISB formal/check_guided_finish.py --audit
python3 -ISB formal/test_guided_finish.py
python3 -ISB formal/check_guided_finish_runtime.py /absolute/path/to/nymcode --scratch /path/to/scratch
```
