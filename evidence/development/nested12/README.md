# Running a private change across nested folders

The alpha.11 terminal could read and edit these files, but its guest refused to preserve any of the three directory layouts. The development controller uses only inspected files to choose their closest shared parent and constructs the private tree in memory. The command cannot introduce an additional folder.

[Released Linux x86-64 executable](previous.json) · [Development build with checkpoint guest](development.json) · [Terminal driver](../../../scripts/check_sandbox_nested.py)

| Question | alpha.11 | Development build |
| --- | --- | --- |
| Can the store import a fee from `../../packages/Core Kit/fees.mjs`? | No launch | Node returned 2950 |
| Can Bolt raise the fee by 35 in private and run it? | Skipped | Node returned 2985 |
| Can a TypeScript file in the library import store values? | No launch | Node returned 840. The previous fee and store script were absent |
| Can Python run from `../../../other` with an inspected rate? | No launch | It returned 41 without the adjacent rate file, environment file or library |
| Does the first script still see the private change? | Skipped | Node returned 2985 |

Each build also handled five invalid commands with zero guest launches. These covered an unopened dependency, a request above the computed parent, backtracking inside a named directory, an invalid script argument and an existing but unopened script. Every request checked the fixture's original contents, inode, permissions and modification time. The controller reported no unresolved effects and no host changes.

These observations come from the actual terminal, scripted decisions and five separate runs in the offline Linux guest. Exit 5 with a script result means partial. These examples do not establish a verified patch, a model's ability to request the right files or availability on a different OS.

[The matching TLA+ study](../../../formal/common-layout/README.md) exercises 176 choices of files, working directory and access changes under both TLC and tla-ts.

## Repeat

Use a Linux x86-64 machine with the [checkpoint guest profile](../../../docs/RUNNER.md) already installed. Set `PREVIOUS` to the absolute path of the trusted alpha.11 controller. The first command checks that the three previously unsupported launches still fail on that build. To run only the five negative cases on a new build omit `--guest`.

```sh
python3 -EsB scripts/check_sandbox_nested.py "$PREVIOUS" --prior
cargo build --offline --locked --bin bh --features checkpoint
python3 -EsB scripts/check_sandbox_nested.py target/debug/bh --guest
```
