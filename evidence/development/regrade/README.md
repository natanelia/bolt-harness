# Fresh checks on three private revisions

On 24 December 2026 Bolt rechecked two attempts at [CPython issue 59250](../../../tests/fixtures/cpython) and one at [camelcase issue 119](../camelcase). This test replayed public repair actions to create **new** tasks under the same build as the checker. The original live conversation did not repeat. Each subsequent `bh check --candidate` used a new task, no provider, its own launcher and two cold guest starts. The host measured the complete check in each receipt. Times come from one run per case on shared x86-64 Linux with a musl checkpoint build of `3928f2c`. These are diagnostics.

| Task | Original grade | Fresh check | Check elapsed | Remaining after launcher and guest intervals |
| --- | ---: | ---: | ---: | ---: |
| [Python, first attempt](python/check1.jsonl) | 11 / 17 | 13 / 19 failed | 14.01 s | 0.33 s |
| [Python, second attempt](python/check2.jsonl) | 17 / 17 | 19 / 19 verified | 13.14 s | 0.49 s |
| [JavaScript, last patch](javascript/check1.jsonl) | 22 / 22 | 22 / 32 failed | 23.45 s | 0.38 s |

The [Python repair](python/fix.jsonl) took 23.18 s and the [JavaScript repair](javascript/fix.jsonl) took 21.35 s. No live inference, monetary charges or independent human reviews were measured. Initial eligibility under a narrower contract is historical evidence. The JavaScript patch does not satisfy the broader request.

The Python case selects each attempt by its full revision ID. The [original plan](python/original.json) protects the public signature. The [expanded plan](python/extended.json) inserts a new guest result before this host-computed count and adds another count. All earlier results must still match. The JavaScript case uses the default latest revision and all ten additional [development examples](../../../tests/fixtures/camelcase/extended.json). The same ten cases failed as in the separate diff experiment.

The driver compared the parent journal digest and the checkout's bytes and file modes before and after each check, then reviewed the parent again. The eleven starts across the five tasks each have distinct effects within their task and a completed recovery record. Committed data includes the public event streams and recorded digest comparisons. Private journals are omitted. An offline audit checks event consistency and fixture identities. Reproducing the underlying file comparisons requires the live arm.

```sh
python3 scripts/check_regrade.py --replay --out evidence/development/regrade
python3 -m unittest discover -s scripts -p test_regrade.py
# Requires the pinned offline guest and an unused output directory
python3 scripts/check_regrade.py ./bh --out /tmp/bolt-regrade-run
```
