# Linux x86-64 history upgrade

Keep a private pre-upgrade backup. Close other clients, settle incomplete actions, then preserve the store, project including staged and untracked work, and original executable together. Export any wanted patches under the checker that created them. Inspect the upgraded history with `bh session SESSION_ID --audit`. A successful audit establishes the recorded history. A fresh check against the expected revision and contract is still required to certify a change under the new checker.

Use a separate, consistent backup for any rollback. Keep all newer state, including records of external effects. Never mix individual journals from different stores. A rollback of local files cannot undo an external action.

## Repeat the check

Use Linux x86-64, Python 3.11 or later, Git, a private executable temporary directory under `/tmp`, a PTY and local Unix sockets. Use an unmanaged test environment. Set `BH` to the reviewed alpha.11 Linux controller. Start in the repository root and choose a new report path.

```sh
python3 -EsB scripts/check_upgrade11.py run "$BH" --out trial.json
python3 -EsB scripts/check_upgrade11.py audit trial.json
python3 -EsB scripts/check_upgrade11.py audit
python3 -EsB -m unittest discover -s scripts -p test_check_upgrade11.py
```

The first command runs both executables in temporary workspaces. The second checks that trial without launching either executable. The third checks the release capture at `evidence/alpha11/upgrade/report.json`. Pass `--builds PATH` to `run` or `audit` to select the reviewed alpha.11 build log. Only the header and Linux x86-64 row are bound here. The platform release gate checks the full target inventory. An absent release report cannot pass the audit.

To test the trial itself before publishing the release records, run `python3 -EsB scripts/test_check_upgrade11.py --report trial.json --builds PATH`. The mutation tests require a capture. Discovery skips those tests when both the release report and build log are absent.

The old app defaults to `website/downloads/Bolt-5.0.0-alpha.10-preview-app-linux-x86_64.tar.gz`. Use `--archive PATH` with `run` if the original app is stored elsewhere. The recorder checks the compressed bytes before opening the archive and reads only the controller and build metadata. The executable must match the previous release’s measured build and upgrade records.

| Pinned alpha.10 artifact | SHA-256 |
| --- | --- |
| App archive | `291f83f69c2d5ba7f02a08bb43bdcaf7faac68e5c8feda4f2bcb1e0a100ddc06` |
| Executable | `486de4243c45810ce29954e9798472a3587e0a36422ce394c6a37d27fae2ff10` |

The alpha.11 executable and revision must match the [release pins](../../../scripts/check_release11.py). The audit derives the expected checker and contract from the pinned source archive. A trial against a superseded controller cannot pass replay against new pins.

## Evidence and limits

- The [driver](../../../scripts/check_upgrade11.py) checks 78 command outcomes using explicit JSON actions. The Git fixture has distinct committed, staged and CRLF working bytes plus an untracked file. The old controller rejects Red, repairs it to Gray and leaves Silver unverified. The new one reopens the same three-turn session, requires a new read grant and appends three turns. Only a private copy receives the older writer’s seventh turn. Torn and substituted journals are tested on other disposable copies.
- A replay checks the actual BHS1 checkpoint bytes, task order, prior bindings, journal digest continuity and session audit results. The four synthetic public receipts reconstruct the export seals. The verifier counts the three literals on the base and candidate, checks six stale contract claims per direction and requires fresh regrades to accept Gray and reject Silver.
- Two separate terminal trials use a canned local peer and a fresh disposable socket key. In each direction, one private edit changes two files across folders. Lowering access to Read only blocks the sibling preview and private export. The other version reads a copy of the journal and must preserve the exact unverified diff, mark the evidence stale, refuse ordinary export and report all five local requests settled without replay. No host project command, guest, real model or service account participates.
- The capture includes synthetic paths, checkpoint bytes, public receipts and selected observations. It omits private journal bodies and socket keys. Its checksum detects accidental changes. It cannot authenticate the recorder or independently reconstruct omitted journal bytes. Fresh runs have new task IDs and timings. The check does not qualify an in-place downgrade, provider continuity, direct saves, crash durability, guest isolation, other hosts or production readiness.

## Separate named-session regression

The alpha.10 app and development controller `37d41ade39b95a1834e5cc1597a10ba4acad5f3d` accepted a Sandboxed action in a named checkpoint and withheld its delivery. The terminal displayed “Delivery could not be persisted.” See the [recorded failure](../../development/sandbox11/checkpoint/README.md) and [recovery guidance](../../../docs/SESSIONS.md).

To reproduce with either affected executable, run `python3 -ISB scripts/check_sandbox_session.py /path/to/bh --control`. Omit `--control` for the corrected build. This [separate test](../../../scripts/check_sandbox_session.py) exercises a checkpointed chat across permission changes and restart. The two private upgrade trials above exercise standalone task journals. They make no claim that an older executable can read a newer Sandboxed checkpoint.
