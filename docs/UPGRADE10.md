# Upgrading from Bolt 5.0.0-alpha.8 to alpha.10

> **Legacy release guide.** These instructions use the original Bolt downloads and commands. To install NymCode, follow the [source build and migration guide](BASH_INSTALL.md).

**Keep a private pre-upgrade backup.** Ordinary private patches and their history can cross this checker change. Older releases cannot read every record that alpha.10 can write.

## Before changing versions

1. Stop active tasks and close every client using the store. Resolve unfinished saves and uncertain external actions with the version that created them. With exclusive access, preserve a consistent private copy of the store, the project including staged and untracked work, and the old executable. Protect the backup like the original data.
2. Review and export each patch you want to keep while its original checker is available. Use a fresh directory outside your checkout. Keep the full base and candidate IDs, patch digest, contract and export seal with the package. An incomplete proposal requires an explicit `--unverified` export. Treat it as unverified throughout review.
3. After upgrading, use `bh session SESSION_ID --audit` for a complete [history check](SESSIONS.md#check-the-full-history). Ordinary session opening only validates the latest journal against the checkpoint. If an audit fails, inspect the named task with `bh recover TASK_ID` and preserve both copies.

An old verified patch may now report **stale** with exit 5. An old partial patch can retain **partial** with a stale reason. The recorded result remains visible. Neither authorizes another export. A fresh check against the original working bytes and contract can establish a new grade. For the synthetic one-file example, use the full saved candidate ID.

```sh
bh check --file names.ts --contract ../checks.json \
  --patch ../reviewed/change.patch --expected-revision FULL_CANDIDATE_ID --json
```

Compare the new receipt's base, candidate and patch digest with the saved values. If any differ, review again. [Export inspection](CONTRACTS.md#inspecting-a-package) checks local package integrity. It runs zero acceptance checks.

## Downgrading

**Keep the original alpha.10 state intact.** Trusted direct saves can append `installing` and `installed` records after delivery. Earlier readers cannot interpret these records. A shared session containing such a task can fail full audit or reopening under an earlier release. [Large project journals](LARGE_JOURNAL.md) also use pages absent from alpha.8.

Use the older binary with a separate, consistent pre-upgrade backup. Preserve newer code, receipts and any unsettled effects. Never splice journals together or use an earlier checkpoint as proof that later actions did not occur. Reconcile later writes and charges before retrying anything. Project identity and policy still apply, even when two directories have identical files. A copied state directory cannot give another checkout the original project's identity.

## Reproducing the Linux compatibility check

The [driver](../scripts/check_upgrade10.py) requires Linux x86-64, Python 3.11 or newer, Git, an executable private temporary filesystem and a trusted alpha.10 binary. Use an unmanaged test environment. It runs synthetic attached-client actions over standard input with an empty home, a separate state directory and no model, guest, project commands or service credentials. It creates a real Git fixture with different committed, staged and working bytes, CRLF lines and an untracked file.

The original distribution archive is a separate release artifact. The default location is `website/downloads/Bolt-5.0.0-alpha.8-preview-linux-x86_64.tar.gz`. Pass `--archive PATH` if you saved it elsewhere. The driver checks the archive against the original download checksum before opening the tar stream, then checks its build metadata and controller against the [alpha.8 measurements](../evidence/alpha8/platforms/builds.jsonl) and [alpha.9 upgrade receipt](../evidence/alpha9/offline/upgrade.json) before execution.

| Pinned input | SHA-256 |
| --- | --- |
| Compressed alpha.8 Linux x86-64 archive | `e0c82fb52068102487787658c2885e1b7a31b63bcaf2dda9e016c65eaa52a67c` |
| Packaged alpha.8 executable | `ebd4969983dbe97f950e5fa88b96e35671a4c417b6f7290eb1f7d41b236260f8` |

Set `BH` to the Linux alpha.10 controller and `BUILDS` to its independently reviewed platform build receipt. Use a fresh output path. Run from the repository root.

```sh
python3 -EsB scripts/check_upgrade10.py run "$BH" --builds "$BUILDS" --out upgrade.json
python3 -EsB scripts/check_upgrade10.py audit upgrade.json --builds "$BUILDS"
python3 -EsB -m unittest discover -s scripts -p test_check_upgrade10.py
```

For a development trial, replace `--builds "$BUILDS"` in both commands with `--development`. The resulting report records `release_manifest_checked: false` and cannot pass release replay. The unit tests require neither binary.

### What the 78 command outcomes cover

- Alpha.8 rejects `Red`, repairs it to `Gray` in a second turn, and leaves a separate `Silver` proposal partial. Alpha.10 reopens that session and appends a cited read, a partial proposal and a verified repair. Both readers check the six-turn history. Only a disposable copy receives a seventh turn from alpha.8, then both readers audit that copy.
- In each direction both checkers agree on the historical recovery ledger. All six supported literal-count claims become stale after the checker changes. The new reader independently checks the exact exported patch, accepts `Gray` and rejects `Silver` on the required spelling. The fixture tests exact text counts only.
- Four exports must match the independently reconstructed base manifest, byte-exact diff, original public receipt and completion seal. A wrong seal and a substituted diff carrying a recomputed seal must both fail. A stale candidate, wrong revision, missing file grant and different project identity cannot silently authorize work.
- Each command checks the Git index, refs, working tree, contract, private home and prior journals for changes. A torn earlier journal on a disposable copy allows latest-only inspection but stops full audit. Substituting another valid journal containing the same accepted diff for the latest task stops both readers before continuation. Both failures require exit 6.

The compact report keeps checksums and outcomes. It omits source bodies, private logs and raw receipts. Offline replay validates the driver, fixture, pins, exact expected revisions and outcome inventory without launching Bolt. The capture checksum detects accidental changes. It cannot establish authorship or reconstruct discarded raw evidence. Rerun the driver for a fresh observation. The separate [save check](../scripts/check_saved.py) exercises direct writes. This gate does not qualify native macOS or Windows, provider continuity, crash durability, or arbitrary downgrades.
