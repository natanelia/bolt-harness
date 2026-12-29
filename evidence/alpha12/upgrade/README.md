# Reopen a chat without reviving its permissions

This Linux x86-64 exercise uses the packaged alpha.11 app, the alpha.12 controller, a disposable dirty checkout and scripted replies. The upgrade and return trip ran against separate copies. It measures compatibility with these releases only.

- 78 command outcomes and four exports were checked. Six previously verified claims became stale in each direction when the checker changed.
- Two standalone private drafts were reviewed. Neither direction restored the original grant.
- A named chat crossed both versions over four turns. Alpha.12 reopened the older chat by number. Alpha.11 then opened the newer history by session ID on a copy. Each reader could recover the prior private diff. Reading outside the project and exporting were blocked until the user chose Sandboxed again. Reopening made no model request and replayed no external action.
- The original journals and checkout stayed unchanged. No model weights, paid service or guest were involved.

[Report](report.json) · [Runner](../../../scripts/check_upgrade12.py) · [Test cases](../../../scripts/upgrade_profile.py)

Run `python3 -EsB scripts/check_upgrade12.py audit` from the source root. Replay checks the frozen release identities, typed outcomes, ordered checkpoint contents and journal references without running either executable. The report omits private journal bodies. Its digest detects changes and cannot authenticate its author.
