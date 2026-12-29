# Which folders belong in one offline run?

The developer asks the store to calculate a total using a private change in
`../../lib/Core Kit/fee.mjs`. Opening the store script alone puts the script
under `store/`. Opening both files lets NymCode preserve the import by adding
`apps/` above `store/` and placing `lib/` next to it. A request to start in
`../../apps/store` cannot force that larger tree when only the script is open.

[CommonLayout.tla](CommonLayout.tla) models this decision at `96d1f95`. The
[earlier model](../sibling/README.md) had one shared parent. This one computes
the closest common directory of the project parent and all opened file parents.
It refuses a jump to the volume root, a mixture of volumes, or a projected
file with no enclosing directory below the common root. Explicit copy
directories such as `project` and `folder1` remain available.

## What gets checked

The initial draft changes two values from 10 and 20 to 11 and 22. The next
turn starts with no open files. It selects a command, a set of files and a grant
event. An explicit regrant uses disk values. A replacement between inspection
and dispatch must stop the launch even if both grants say Sandboxed. A failed
layout contributes no files to the guest. Guest output never changes the
draft or the originals.

| Property | Concrete example |
| --- | --- |
| Closest directory | With just the store and a sibling open, the image omits their parent name. A library two levels away adds it. A third branch adds one more level. |
| Relative imports | The store reads the edited fee. In the other direction the library reads the edited store value. Starting farther away still resolves the same bytes. |
| Missing input | Missing the script stops execution. Missing a helper can still start the script. The import has no value and cannot add an uninspected file. |
| One spelling per file | A unique `project/main.mjs` alias works. With a clashing real subfolder, `.` must refuse the ambiguous script. Explicit `./` selects the project path. |
| Whole batch | Duplicate names, a file used as a directory, a case clash, a reserved driver name, an invalid part, a fifth file or an oversized input can deny the entire launch. |

The [ten invariants](CommonLayout.cfg) compare computed paths and observations
with a separate table of expected names, targets and values. The model starts
with 96 choices covering all 16 subsets of the four ordinary files for six
commands. Another 56 cases cover distant branches, aliases, malformed paths,
faults and capacity. The final 24 cases change the grant. Each of the 176
cases adds five states after the shared first edit and has one terminal
self-loop.

[Paired results](CommonLayout.report.json) record **1,058 generated states,
882 distinct states and depth 7** on TLC 1.8.0 and tla-ts 0.0.24. Both
checked termination under weak fairness. All 36 isolated changes violated
their named invariants at the expected depth, counting the initial state.
Each of 18 witnesses negated a specific outcome on the unchanged model.
Both checkers found the expected counterexample for every witness.

## Scope and implementation

The [Rust layout](../../src/sandbox/layout.rs) walks immutable selected names.
The [runner](../../src/sandbox/runner.rs) validates the complete image. The
[dispatcher](../../src/agent/sandbox.rs) checks the grant again for execution.
The [terminal exercise](../../evidence/development/nested12/README.md)
uses different file contents and runs real JavaScript, TypeScript and Python
programs. The formal checks and the runtime observations are separate.

The finite model represents file contents by integers, imports by relative
lookups and paths by component sequences on two volumes. The project sits
below three possible common directories. Four input slots and one oversized
marker stand in for the actual file and byte limits. Some fixtures inject
inconsistent maps at the projection boundary. They do not authorize reading
an invalid host path. The model assumes complete, immutable approved inputs.
It cannot establish behavior on all filesystems, the Rust parser, arbitrary
imports, changes during host reads, kernel isolation or runtime teardown.

## Recheck

Use a trusted source checkout. The audit checks the model, drivers, graph,
controls and exact implementation file hashes. If an implementation file
has since changed, the original Git revision must be available locally.
The audit and tests do not launch either checker. The last two commands
require the [offline tools](../README.md#run-locally) with `TLC` set to the
pinned 1.8.0 JAR. A complete run compares its report byte for byte. Add
`--record NEW_PATH` to save a separate result. Both engines run serially
with one worker, 160 MiB of Node old space and a 128 MiB Java heap.

```sh
D=formal/common-layout
python3 -ISB "$D/verify_layout.py" --audit
python3 -ISB "$D/test_evidence.py"
python3 -ISB "$D/verify_layout.py" --tlc-jar "$TLC"
python3 -ISB "$D/verify_layout.py" --tlc-jar "$TLC" --replay Reverse
```
