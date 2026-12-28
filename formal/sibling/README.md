# A private draft in two guest layouts

[Sibling.tla](Sibling.tla) checks the layout decision at `f598db8`. A script can use
the project's own folders and a neighboring library, or the copy names returned
by inspection. The controller chooses one layout for the entire launch. The edit
and the next draft keep their original copy names in either case.

The first turn opens a bill and its fee module. It changes the fee from 550 to
585, with an optional change to the bill in the same batch. After a successful
finish, the next turn restores the edited copies with no files marked open. Five
commands each try all 16 subsets of the bill, fee, label and values files. Another
26 cases check nested directories, ambiguous requests and inputs that cannot
fit together. Each of the two initial edits has 106 possible continuations.

## Connection to the implementation

The [terminal fixture](../../scripts/check_sandbox_layout.py) calls the project
`project`. The model calls it `shop` to distinguish its real directory from the
stable `project/` prefix. Each tree row identifies the inspected slot, guest path
and complete contents. The command expectations in the invariants are separate
from the directory selection and tree construction in the actions.

| Model case | Concrete check |
| --- | --- |
| `Bill` | The fixture's `BILL` runs from `.` and imports the edited `../Cart Library/fees.mjs`. Its patch still names `folder1/fees.mjs`. |
| `Other` | `OTHER` runs from `../Cart Library` and imports the project values. The prior draft exists, but the bill and fee are absent from the new tree. |
| `Report` | `REPORT` uses `./rates` with `print.py` and the sibling `other/rate.py`. |
| `Ambiguous`, `Explicit` | The clashing entry in `DENY` and `an_ambiguous_script_never_selects_a_different_copy` in the [layout tests](../../src/sandbox/layout.rs) exercise `.` and `./`. Both interpretations require opened files. |
| `missing`, `wrong`, `above`, `argument` | The other four `DENY` requests use a missing script, the wrong directory, an extra parent or a parent component in the entry. Each leaves the source tree empty. |
| `Outside`, `OutsideCopy` | `disallow_missing_inputs_partial_layouts_and_directory_conflicts` rejects a file outside the shared parent. Its explicit copy can still participate in the flat layout. |
| `BothEdits` | This additional model case joins [Private::change and Draft::restore](../../src/sandbox.rs) with `existing_copy_calls_retain_their_single_flat_layout`. A new launch sees both edits under the original private names. |
| Slots 8–14 and the five-file case | The layout tests and [runner tests](../../src/sandbox/runner.rs) cover unrepresentable paths, directory case, file prefixes, duplicate inputs, the reserved driver, packed size and source count. Some deliberately inconsistent maps enter at the layout boundary. |

## Evidence and scope

[TLC 1.8.0 and tla-ts 0.0.24](Sibling.report.json) each generated **858 states**,
reached **646 distinct states** at depth **8** and checked eight invariants plus
termination under weak fairness. Both detected 14 single changes and reached
eight witnesses. The driver checks the named rule and shortest trace length
including the initial state. Examples include retaining an old open flag,
preferring a copy in an ambiguous request, mixing the two layouts, silently
dropping a helper and restoring disk bytes over an edit.

The model stops when preparation returns a complete tree or refuses the
request. An unopened import can still cause the interpreter to fail. The model
assumes valid inspection and edit operations, current originals and authority,
a successful first finish, and fixed copy assignments. [SandboxDraft](../SandboxDraft.md)
covers draft eligibility and [Selected](../selected/README.md) covers selection.
Paths are component sequences with one case-folding example. Four sources
stand for the runtime limit of 64, and one slot represents a packed-size
overflow. The model omits the driver body, byte accounting, interpreter and
filesystem operations. The links map cases to tests. Running those tests
and proving Rust refinement are outside this check.

## Reproduce

From a checkout containing `f598db8`, run the first command to audit the saved
hashes, engine versions and results. The second command checks four corrupt
reports. For fresh runs, use the [pinned local
checkers](../README.md#run-locally) and set `TLC` to the JAR path. The driver
uses one worker at a time, a 128 MiB Java heap and 160 MiB for Node's old
generation. The full run compares its output with the committed report.
Use `--record NEW_PATH` for a separate capture.

```sh
taskset -c 4 python3 -ISB formal/sibling/check_sibling.py --audit
taskset -c 4 python3 -ISB formal/sibling/test_evidence.py
taskset -c 4 python3 -ISB formal/sibling/check_sibling.py --tlc-jar "$TLC"
taskset -c 4 python3 -ISB formal/sibling/check_sibling.py --tlc-jar "$TLC" --replay prefer_alias
```
