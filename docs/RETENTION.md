# Local history and recovery holds

Bolt writes private task journals by default. They can contain source excerpts, private patches and answers. Protect the whole state directory. Store it outside every selected project and use a local filesystem. Do not share a state directory with older Bolt builds during maintenance. The new reader lock coordinates cooperating builds on Unix. It does not constrain arbitrary processes running as the same user.

## Preview first

- `bh gc` lists at most 32 task IDs in lexical order. Use `--after TASK_ID` for the next page.
- `bh gc --task TASK_ID` previews one task. Add `--forget` to request early removal. These commands never apply changes without `--confirm`.
- `bh pin TASK_ID` protects the journal and its review. `bh unpin TASK_ID` removes the hold. Neither renews evidence or permits export of a stale result.
- Review the operation, task and feedback before using the displayed `--confirm DIGEST` command. A change to the journal, review, operation or policy requires a new preview. The digest compares exact inputs. It is neither a password nor authority to work outside this store.

The default windows are measured from the recorded end of the task. Beginning at seven days the preview proposes `redact`. Confirmation installs a minimal historical summary before removing the journal and review. The summary retains the task ID, timestamp, status, decision count, reported spend when known and integrity and policy digests. It has no prompt, answer, project path, patch or evidence body. It cannot supply a review, continuation or export. Beginning at 30 days the preview proposes `purge`. Early removal also uses `purge`. Expiry is eligibility for maintenance. No idle job deletes history.

## What stays

- A Trusted save keeps an ordered backup of original file bytes in `TASK_ID-original/`. Save records are part of the task journal. Older versions also used separate installation markers. Maintenance shows a **project save and private originals** hold while these recovery files exist. They can outlive the ordinary evidence window. An interrupted installation gets an unresolved effect hold. Inspect the task with `bh recover TASK_ID` and keep the records together. Ordinary history cleanup cannot discard this backup or resolve the installation.

- An optional [session checkpoint](SESSIONS.md) holds its latest task. Preview `bh session SESSION_ID --forget` to remove the list separately. An inconsistent checkpoint prevents deletion until recovery is understood.

- Accounting ledgers, provider accounts, external copies and user exports have separate lifetimes. An unresolved charge remains reserved. Local deletion cannot recall remote content or guarantee erasure from backups or storage media.
- Active readers and writers prevent destructive maintenance. A parent with live children, a pending effect, guest recovery data, a pin or an inconsistent timestamp prevents that task's removal. An unreadable journal may have a parent, so cleanup of other journals waits for investigation. Keep the original files and inspect `bh recover TASK_ID`.
- Freshness is enforced separately, including the seven-day check from the task start. A reduced record never establishes current verification. A crash during cleanup can leave a valid replacement alongside its original. Preview again. Conflicting bytes or unsupported links block removal.
- On platforms without the Unix store lease only the preview is available. Managed launchers must allow `retain`. A policy change cannot unlock an older protected history.

For a local read without a Bolt journal use `bh files`, `bh read`, `bh search`, `bh witness` or `bh ask --provider session --no-history` with explicit file permissions. The terminal and client may keep their own history.
