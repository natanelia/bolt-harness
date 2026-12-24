# A second repair on a private branch

On 24 December 2026, release build `f75b113` replayed the [initial actions](../../../tests/fixtures/camelcase/actions.jsonl) for [camelcase issue 119](../camelcase). Its private patch passed all 22 original examples. A new repair forked from that revision using the original cases and ten further development examples. It reproduced all ten failures before sending the first decision request to the attached client.

The client applied the public project's version 10.0.1 source using two exact private spans. The [script](../../../scripts/check_fork_repair.py) reconstructs the bytes from the reviewed upstream patch and splits them at the exported function. The resulting diff matches Bolt's canonical form of that release. The [fixture test](../../../scripts/test_camelcase.py) checks the canonical and submitted diffs against the same Git blob. The release includes changes beyond this issue.

| Receipt | Decisions | Fresh guests | Passing examples in order | First eligible | Total |
| --- | ---: | ---: | --- | ---: | ---: |
| [Initial task](fix.jsonl) | 3 | 2 | 22 / 22 baseline, 22 / 22 edit | 28.904 s | 28.913 s |
| [New branch](fork.jsonl) | 4 | 3 | 32 / 32 baseline, 22 / 32 restored, 32 / 32 replacement | 27.055 s | 27.069 s |

The baseline is correct if it shows the agreed original values, including the defect. After the final check, the remaining decision cited the new code. The [trace](fork-explain.jsonl) attributes 27.013 s to guest and launcher work. The driver compared both reviews with the original terminal records and compared the source tree and parent journal before and after the fork. Private journals stay out of the public evidence.

This is one pair on shared Linux x86-64 with the musl checkpoint profile and task launchers. All five guests started cold from the pinned input-free checkpoint. This demonstrates branch isolation and repair under added checks. Reusing the upstream release does not measure generalization, human acceptance, independent model performance or cost. These cases were visible to the client and are unsuitable for blind grading.

```sh
python3 scripts/check_fork_repair.py --replay --out evidence/development/extended-fork
python3 -m unittest discover -s scripts -p test_camelcase.py
# Requires the pinned launcher and a new directory outside the project
python3 scripts/check_fork_repair.py ./bh --out /tmp/bolt-fork-test
```
