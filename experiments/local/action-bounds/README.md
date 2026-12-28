# Local action bounds

The alpha.10 guided decoder can advertise two edits in a change that also
finishes the task. Rust advertises exactly one for that branch and only
accepts it on an explicit offer. `peer.patch` is an isolated proposal.
`candidate.py` checks the source and result digests and applies the patch
to a disposable copy. The shipping peer and release remain unchanged.

The proposal intersects item counts, revisions and handle lists with
the controller's constraints. Empty intersections remove a choice.
A combined change needs the exact top-level cue from `src/guidance.rs`
and a single fresh, editable line from a direct project inspection.
This conservative rule can require another decision for a nested result.
A read or search remains available. Known cross-folder frames lose only
the combined branch. Opaque tools, unsupported grammars and continuations
retain the original grammar. Rust still validates every action and grant.

## Observed with the Linux x86-64 alpha.10 controller

Each cell gives the maximum edit count for **combined / ordinary**.
A dash means the branch is absent. An asterisk means no upper bound was
declared in the grammar. All five cases retained inspection and answer.

| Guided chat | Released peer | Proposed peer |
| --- | --- | --- |
| Read only, one line | – / – | – / – |
| Trusted, one line with offer | 1 / 1 | 1 / 1 |
| Trusted, two lines | 1 / 1 | – / 1 |
| Trusted, two separate ranges | 2 / 2 | – / 2 |
| Sandboxed, question | 1 / * | – / * |

`controller.json` holds only the observed response schema. The scripted
terminal run checks it on every request in a disposable project. It sends
only inspect and finish replies over a local Unix socket. No model,
external endpoint, speed or inference quality measurement is involved.

## Reproduce from the repository root

Use Python 3.11+, GNU patch and a writable experiment directory.

```sh
git apply --check experiments/local/action-bounds/peer.patch
python3 -ISB -m unittest discover -s experiments/local/action-bounds
# Optional Linux terminal check with the pinned alpha.10 executable
taskset -c 4 python3 -ISB experiments/local/action-bounds/observe.py "$BH"
```

The tests cover the controller's positive, reference-free schema fragment
and reuse six existing fake-CPU tests. Full access and malformed frames
are synthetic. For a new release, review the cue, schema and binary pins
before rerunning and retain this baseline for comparison.
