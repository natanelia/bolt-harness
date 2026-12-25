# Human decisions and interrupted saves

A second process could previously read a new acceptance while the writer was waiting for storage. The same note was retrievable after a failed file or directory sync. The original task verdict and source were unchanged. A note can close a proposed repair or inform an opt-in local suggestion, so premature visibility matters.

## What the storage test observed

[Raw storage observations](feedback-release.json) from Linux x86-64, musl release binaries `20e25c5` and `84d58e5` with checkpoint support. Each test generated a private repair, supplied a synthetic decision and reopened the result in another process. Linux `strace` delayed or failed specific calls in the process recording the decision. This experiment makes no latency claim.

| Condition | Earlier build | Revised build |
|---|---|---|
| Normal save | Exact decision reopened | Exact decision reopened |
| Reader during first sync | Saw acceptance | Blocked with exit 6 until completion |
| Reader during final sync | No separate final sync | Blocked with exit 6 until completion |
| Source edit during save | Untested | Stale, exit 5. Preserved the edit and withdrew the note |
| First or second sync failure | Save blocked but review still visible | Unresolved, exit 6. Reopening found no note |
| Disk full on write | Empty review prevented normal inspection | Both writes tested separately. No note survived |
| Last sync or either readback fails | No separate operation | Three single faults. No note survived |
| Process killed during first sync | Untested | No terminal event. The incomplete object was unusable on restart |

The revised writer holds a lock, syncs the contents except the final JSON delimiter and the directory entry, reads back the prefix, checks the source and receipt again, then writes and syncs the delimiter and reads back the final object. A failed save attempts to clear the new file under the lock. The single-failure checks assume that recovery writes succeed. A second error, a process killed during withdrawal or a filesystem with different guarantees can require inspection. A complete record may survive a lost acknowledgement. These local checks do not authenticate a human reviewer.

## Terminal behavior

The [review checks](notes-release-review.json) cover 19 cases through the plain and interactive terminals. The [export checks](notes-release-export.json) cover 27 cases on the same build. The input drivers were scripted. Prompt times include the test driver's keystrokes and have no meaning as human review estimates. The [TLA+ model](../../formal/ReviewNote.tla) makes a failed verdict independent of human feedback and withholds publication rights.

```sh
python3 -EsB scripts/check_chat_review.py "$BH" --out review.json
python3 -EsB scripts/check_chat_export.py "$BH" --out export.json
python3 -EsB scripts/check_review_barriers.py "$BH" --baseline "$OLD" --out storage.json
```

Use a Linux host where tracing one's own test processes is allowed. Omit `--baseline` to check a new binary alone.
