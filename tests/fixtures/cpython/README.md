# Preserving blank lines in CPython's textwrap.dedent

The [reported issue](https://github.com/python/cpython/issues/59250) includes blank Windows lines where an unrecognized carriage return prevents normalization. The issue was closed by reference to [CPython pull request 131919](https://github.com/python/cpython/pull/131919). It merged on 31 March 2025. The upstream change also optimized the routine. This exercise isolates its behavior on whitespace. It makes no assertion about the upstream performance changes.

- `Lib/textwrap.py` is unmodified from [the pull request base](https://github.com/python/cpython/blob/39fa19a4ccb4c75d2421187e5b8d83c73b48ca4d/Lib/textwrap.py), Git blob `1bf07aa46cad99f9e08e8618166469456ad5647c`. Original copyright notices are in the file. The accompanying [license](LICENSE) is from that same revision.
- `upstream.patch` is the file-only diff to [the merged version](https://github.com/python/cpython/blob/6aa88a2cb36240fe2b587f2e82043873270a27cf/Lib/textwrap.py), Git blob `bb6a1186316275073e5b0b098fe14eac278a9906`. It replaces the regular-expression implementation with line splitting and comparison of the first and last nonblank lines in lexical order.
- `codex.patch` is a focused one-line alternative authored by Codex during development of this harness. It matches whitespace other than LF on otherwise blank lines. `collapse.patch` models a tempting error where the match can consume the LF delimiters. Both patches retain CPython's notices and license.
- `acceptance.json` freezes 16 host-side examples. The first three and several preservation checks follow the upstream regression tests. Other examples expand the behavior to Unicode whitespace, mixed indentation and final-newline boundaries. Six require a changed output and ten require preservation. All are public development examples.

This is a retrospective exercise. The upstream implementation and tests were visible while creating the alternative. Do not count it as a blinded task, a live provider run or a human acceptance decision.

## Reproduce

From the NymCode checkout with the [pinned offline guest installed](../../../docs/RUNNER.md), select a new private destination outside this repository.

```sh
python3 scripts/check_dedent.py /absolute/path/nymcode --out /absolute/path/new-private-run
```

The script hashes the inputs without importing them. The project code runs only in the guest. It drives an attached client with four scripted decisions, including a failed edit, correction and cited explanation. It runs the same checker on the exported alternative, the wrong change and the upstream version. It checks stale-revision rejection before guest launch, reopens receipts and compares an inert export byte for byte. Allow space for the guest and private state. The output folder contains private journals even on a failed run. No provider or repository publication is involved.

The [recorded development run](../../../evidence/development/cpython/README.md) includes only public fixture results. The full upstream test suite, independent human review and grading on unseen tasks remain separate.
