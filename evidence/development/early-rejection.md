# Rejecting an impossible edit before a guest starts

On 25 December 2026, two Linux x86-64 checkpoint builds ran [the same scripted cases](../../scripts/check_early.py). The controller at `a4f0f92` started a fresh VM to observe the function on every revision. The controller at `13e8399` used the [source rejection rule](../../docs/CONTRACTS.md). Both used the opt-in task launcher and a network-disabled guest. Each pair shared the same source path and bytes, edits, rights and limit on actions. The synthetic client and both model-free check commands made zero model requests. No human graded the edits.

| Case | Guests per language, earlier → revised | Python seconds, earlier → revised | TypeScript seconds, earlier → revised |
| --- | ---: | ---: | ---: |
| Wrong count on the unmodified source | 1 → 0 | 7.859 → 0.024 | 19.796 → 0.022 |
| Incorrect edit, then a correction | 3 → 2 | 22.459 → 18.978 | 52.888 → 30.161 |
| Recheck rejected edit with one extra call and count | 2 → 1 | 15.970 → 9.457 | 34.077 → 18.437 |
| Recheck accepted edit with the same additions | 2 → 2 | 14.244 → 13.335 | 30.287 → 31.383 |

The stale baseline said `x + x` appeared twice. It appeared once. No patch was produced. The repair first proposed `(x + x)`, which preserves the answers but violates both required source changes. The second edit, `x * 2`, met all five requirements. A later contract included a fourth function call and the deliberately contradictory “no star” rule. The original complete result required the full expanded inventory, including the extra call, on the final row. The earlier rejected edit had only source observations to reproduce. Every omitted function is listed in the revised receipts. No omitted case contributes a pass or an evidence reference.

The [raw record](early-rejection.jsonl) includes all 16 commands, input and binary identities, grades, host spans, replay summaries and the paired candidate identities. Every verdict, patch digest and selected revision matched. There were 10 guest starts versus 16, and summed command times of 121.798 versus 197.581 seconds. Time starts around the child command and includes capturing its event stream to a local file. Subsequent review, recovery and audit are separate. The source project and parent journals did not change.

[Eight independent patch checks](function-checks.json) exercised the default per-check launchers with [check_equivalence.py](../../scripts/check_equivalence.py). For each language the approved refactor and new feature passed. Changing the negative result failed its behavior example after two starts. Leaving the original expression in parentheses failed both source conditions after only the baseline start. Review, explanation, export policy, changed-contract invalidation and original file bytes were checked in each case. These are additional correctness controls outside the timing comparison.

One trial per cell, same shared machine, both revised arms first under the seeded order. Cold cache state, contention and VM latency were uncontrolled. The TypeScript full recheck took longer. This measures the effect of a known rejection on this workload. The frequency of such rejections in developer tasks remains unknown.

```sh
python3 scripts/check_early.py --audit evidence/development/early-rejection.jsonl
python3 scripts/check_early.py ./revised/bh --control ./previous/bh --out sample.jsonl
```
