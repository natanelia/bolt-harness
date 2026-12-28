# Sandboxed chat on Linux x86-64

A single chat can inspect source in neighboring folders, keep edits in a private draft and run supported files in the [offline Linux guest](../../../docs/TERMINAL_GOALS.md#work-across-folders). Original files stay on disk. Export is an explicit operation. Full access can execute host commands and has different risks.

The following checks used the release controller from `364f5ec` on Linux 6.18.64 with actual terminal input, temporary source and a scripted local peer. No live account was used. This is behavior evidence. It does not test model quality or the speed of a provider.

| Check | Observed result |
| --- | --- |
| [Host](host.json) | 18 local CLI and text checks |
| [Permission changes](permissions.json) | All 16 ordered pairs in one chat, one stable request envelope. A late reply was withheld. No provider cache measurement. |
| [Private workspace](sandbox.json) | 42 tasks including 16 answered, 11 blocked and 15 partial. Four tasks made five guest attempts. A two-file export preserved originals. |
| [Missing guest](absence.json) | No execution or host fallback. The draft remained available. |
| [Checkpoints](session.json) | Five tasks replayed after the first chat and six after reopening. Export denied without a new grant. Fresh access started from disk. |
| [Marked files](refs.json) and [local views](preview.json) | One private edit, 13 refusals, one stale selection, 23 local previews. |
| [Search and citations](search.json) | 11 scripted cases. Exact hits supplied citations. Ambiguous and oversized hits still required an explicit read. |
| [Named folders](folders.json) | 18 local commands and six agent tasks. Searching a path alone did not authorize it for execution. |
| [Observed file opens](walks.json) | 17 local commands. A repeat search still read current eligible bytes. Protected files stayed closed. |
| [Moving matches](moves.json) | Four deliberate changes between file reads. Each comparison was refused. The next search found the new location. |
| [Sibling imports](layout.json) | Eight cases, including JavaScript, TypeScript and Python scripts in fresh guests. Three ran successfully and remained unverified. |
| [Output on two pipes](streams.json) | Nine scripts in one conversation. Four produced a visible result, two exceeded the limit and three had both streams withheld. None verified a change. |

Each output pipe has its own 4,096-byte limit. A Python script filling both buffers still returned its actual exit of 7. A multi-byte character crossing two writes was preserved. The next request never received partial output from an oversize script. A malformed byte, a terminal escape and a synthetic restricted marker split across two writes each suppressed both streams. The last script still ran with the same scope and printed 42. The [driver](../../../scripts/check_sandbox_streams.py) checks what reached the next model decision, as well as terminal output, history and the original files.

Two setup runs stopped on mistakes in the test driver. A single file arrives as one observation, while a multi-file selection has a list of ranges. An attempted script with no observed exit records one null item in the receipt. A denied dispatch has no such item. The complete run above used the corrected driver without changing the executable or the guest.

The [checkpoint failure in the older binary](../../development/sandbox11/checkpoint/README.md) affected chats using `--session`. The corrected version validates the checkpoint reference for each task. It never transfers the previous grant or automatically reapplies the draft. See the separate [upgrade and rollback trial](../upgrade/README.md).

The moving-match result is a live check. Linux file notifications can miss writes, and another process can write after the final poll. Repeat important negative searches when writers are quiet. The [TLA+ and tla-ts model](../../../formal/observed-folder/README.md) records the limits of this check.

## Repeat the observations

Use a trusted Linux x86-64 release, a configured guest, Python 3.11 or later, a terminal and permission to create local test sockets. Start in the source root with `BH` set to the executable path. Each driver creates temporary fixtures. For offline replay the archived reports suffice.

```sh
set -eu
out=$(mktemp -d)
python3 -EsB scripts/check_host.py "$BH" --out "$out/host.json"
python3 -EsB formal/check_permissions_runtime.py "$BH" > "$out/permissions.json"
python3 -EsB scripts/check_sandbox.py "$BH" --guest > "$out/sandbox.json"
python3 -EsB scripts/check_sandbox_layout.py "$BH" --guest > "$out/layout.json"
python3 -EsB scripts/check_sandbox_streams.py "$BH" --guest > "$out/streams.json"
for check in absence session refs preview search folders walks moves
do
    python3 -EsB "scripts/check_sandbox_$check.py" "$BH" > "$out/$check.json"
done
python3 -EsB scripts/check_release11.py --runtime "$out" --binary "$BH"
```

The [offline audit](../../../scripts/audit_sandbox11.py) checks this exact controller, kernel, guest profile and fixture set. It compares the stored reports with explicit expectations and four frozen case lists. The audit never runs the executable or the guest. Retain independent observations on other hosts separately.
