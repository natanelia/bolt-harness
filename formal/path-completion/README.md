# Sandboxed Tab completion

A file name in the composer is text. Pressing Tab can look up names in one
eligible directory. Picking a result changes the draft. A later, separate
Enter on `/view` must check the current grant and file before showing bytes.

The [model](PathCompletion.tla) checks three points where the timing matters.

| Event | Before | Fixed |
| --- | --- | --- |
| A user picks a directory, then presses Tab before the first worker exits | `4c62d9b` reported “Lookup busy” | `6392dce` accepts the next lookup |
| A reply arrives between Tab and Enter in the same read | `e1cbe25` could fill a name before showing it | `fdd4308` consumes Enter and keeps the draft |
| The terminal shrinks while a lookup is pending or visible | `e1cbe25` could submit the partial path on Enter | `fdd4308` removes choices and absorbs the selection key |

**Why two owners matter.** The [picker](../../src/chat/completion.rs) tracks
a weak reference. A pending receiver and the worker's clock each keep it
alive. Dropping the receiver cancels the lookup. A worker still in a read
retains the slot, even if the filesystem stalls. The worker drops its clock
before posting. Consuming a reply therefore frees the slot without waiting
for thread exit. An old sender cannot reach the next lookup's receiver.

## What was checked

[Both engines](PathCompletion.report.json) explored 1,061 generated states,
880 distinct states and depth 12. TLC 1.8.0 and tla-ts 0.0.24 checked 12
invariants and conditional termination. Each rejected 30 single mutations
at the specified depth, reproduced four pairs of outcomes above (one for
each resize state), and found 12 other witnesses. Each historical probe
changes the one branch at issue. A witness violates a temporary “never”
invariant at the requested state. The report counts states including the
initial state. The general `join_thread` mutant fails in the gap before a
send at step 7. The specific `beforeHandoff` witness reaches a visible
choice followed by a busy retry at step 8.

| Scenarios | Coverage |
| ---: | --- |
| 42 | Enter, Tab, typing, erase, Escape or Ctrl+C at seven points from a queued read through thread exit |
| 4 | Enter or Tab after a shrink while waiting or after display |
| 7 | Rejected Tab during paste, away from the end, in a tiny window or with unsuitable syntax, scope, permission or grant |
| 9 | Retry during cancellation, after read completion, while exiting or while stalled |
| 16 | Two fill keys across stable access, grant loss or renewal, and a rejected file |
| 5 | Disconnection, read failure, timeout, unsafe text or too large a reply |

The [editor](../../crates/nymcode-core/src/editor/completion.rs) handles a
key ready alongside the notification before refreshing. The `QueuedEnter`
probe keeps the original draft. `EscReply` lets a reply arrive during the
single-Escape timeout. Both discard the reply. A selection key is consumed
once. A further key follows normal editor rules.

**Limits.** This is a finite control model of one lookup, one subsequent
key and at most one retry or explicit preview. The retry abstracts a
successful second read. A menu frame stands for the editor offering a
choice, without proving that a person saw it. After the worker's last
check a grant can change before display. The `Late` witness allows this
name to be shown and selected, then denies access on use. This assumes
the [preview gate](../../src/chat.rs) receives an accurate current ticket.
Path validation, clock checks, file eligibility and reply validation are
abstract decisions. The model does not prove their implementations,
memory ordering, actual terminal rendering, system call time bounds,
other input sequences or subsequent model requests. Weak fairness covers
enabled steps. The stalled case ends with the editor responsive and the
worker still holding its slot.

## Independent terminal observations

The [Linux PTY experiments](../../experiments/terminal/path-menu/README.md)
delayed thread exit by three seconds in two disposable builds. The retry
was busy before the fix and succeeded afterwards within that delay. The
resize exercise used a visible menu at 114×5 and 21×28. Enter submitted
the unfinished draft on both old runs. Both Enter and Tab preserved the
draft on both new runs. Immediate delivery and pending resize also have
[Rust unit tests](../../crates/nymcode-core/src/editor/completion.rs).
The separate [file-open exercise](../../scripts/check_sandbox_tab.py)
recorded no source opens during suggestions, three previews, one explicit
request to a fake service and no further request after revocation. The
tests here read the archived observations without starting a terminal.

## Reproduce

From the repository root, the first two commands work from an archive
without Git, Java, Node or network access. Audit checks digests and the
expected report. A fresh run reads eleven local files per pinned Git
revision using `--no-lazy-fetch` and requires the
[offline engines](../README.md#run-locally) and `TLC` set to the pinned JAR.
The source digests establish which revisions were examined. They do not
prove the Rust implementation refines the model.

```sh
D=formal/path-completion
python3 -ISB "$D/verify_completion.py" --audit
python3 -ISB "$D/test_evidence.py"
python3 -ISB "$D/verify_completion.py" --tlc-jar "$TLC"
python3 -ISB "$D/verify_completion.py" --tlc-jar "$TLC" --replay beforeHandoff
python3 -ISB "$D/verify_completion.py" --tlc-jar "$TLC" --replay fixedHandoff
```
