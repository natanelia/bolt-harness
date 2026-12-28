# Keep working imports when two folders are open

**All three programs read the intended private files.** The original source bytes, file IDs, mode bits and modification times in the fixture stayed unchanged. Five invalid commands stopped before guest startup. A scripted local peer drove a real terminal. No inference or account was involved.

The Linux x86-64 GNU debug executable was built with the checkpoint feature at `f598db8`. Its SHA-256 is `4e8ab91493b28837a4ee9411addc82c3e8d1f97524ed706e1d44278378093741`. The controller tests below ran on that same binary.

| Exercise | Evidence |
| --- | --- |
| [Sibling imports](imports.json) | Eight tasks and 14 decisions. One private edit, three guest launches, zero verified claims. |
| [Original virtual names and permissions](sandbox.json) | 42 tasks and 113 decisions. Five guest launches. Includes a deliberate script failure, draft recovery, review and export. |
| [Exact references](sandbox_refs.json) | 13 refusals, one source change, one private edit and no host changes. |
| [Local previews](sandbox_preview.json) | 23 previews across three permission grants. Four scripted model decisions elsewhere in the session. |

In the [layout exercise](../../../../scripts/check_sandbox_layout.py), JavaScript imported `../Cart Library/fees.mjs`. A private edit changed the fee from 550 to 585. The program printed 2985 after adding 2400. The next turn started TypeScript in the neighboring folder, imported a project file and printed 840. It also checked that neither the previously opened script nor the retained fee edit appeared in its guest. A Python script started in a nested project directory, imported from the sibling and printed 40.

The missing script and wrong directory tests each exercise the same rejected action twice. Both ended incomplete. A path above the common parent, a parent step inside the script argument and a name that selects two different scripts stopped with a denial. The earlier virtual layout remains available explicitly. An unrepresentable input must never disappear silently to make a launch fit.

The controller observed three clean script exits and returned **partial** for each program. A script can print a plausible value even when its result is wrong. This experiment checks layout, continuity and recorded output. It does not establish application correctness or qualify another host.

## Repeat on Linux x86-64

Use the [offline test guest](../../../../docs/RUNNER.md) and a checkpoint build. The first two drivers run their generated scripts in separate guests.

```sh
cargo build --offline --locked --features checkpoint --bin bh
BH="$(realpath target/debug/bh)"
python3 -ISB scripts/check_sandbox_layout.py "$BH" --guest
python3 -ISB scripts/check_sandbox.py "$BH" --guest
python3 -ISB scripts/check_sandbox_refs.py "$BH"
python3 -ISB scripts/check_sandbox_preview.py "$BH"
```
