# Removing lane B

Start with `AB, AC, BA`. Removing B must leave `AC` and preserve the caller's old map. The original implementation kept stale `AB`. These two conditions catch different mistakes.

| Input | Result | Guest runs |
| --- | --- | ---: |
| [Clear every connection](clear.jsonl) | Rejected, including loss of AC | 2 |
| [Change the caller's old map](mutate.jsonl) | Rejected, even with a correct returned list | 2 |
| [Scripted repair](scripted.jsonl) | First candidate rejected, second passed 6/6 | 3 |
| [External patch](correct.jsonl) | Same final candidate passed 6/6 | 2 |
| [Stale revision](stale.jsonl) | Rejected before running code | 0 |

The [checker](report.json) bound both successful paths and the [guest probe](../offline/doctor-guest.json) to the same private patch. Human review is open. No model service was involved.

## Timing on shared Linux x86-64

| Run | First eligible | Delivered | Guest stages | Longest stage |
| --- | ---: | ---: | ---: | --- |
| [Scripted](scripted.trace.jsonl) | 15.844 s | 15.849 s | 15.831 s | Candidate, 6.696 s |
| [External patch](correct.trace.jsonl) | 15.046 s | 15.048 s | 15.030 s | Candidate, 7.538 s |

One observation per path. These are overlapping descriptions of elapsed time. Guest attachment accounted for 12.229 s on the scripted path and 11.078 s on the external path. The scripted path spent 4.450 s checking the rejected candidate. Concurrent cross-compilation makes these timings unsuitable for ranking versions.

Run `python3 -EsB scripts/check_release12.py --witness evidence/alpha12 --require witness` to replay the records and [add-on checks](../offline/agent-addons.json) offline.
