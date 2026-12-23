# Optimization pilots

These are calibration runs. The [main results](../RESULTS.md) use a separate set of attempts against the packaged builds. The pilot filenames identify the comparisons. Each JSON Lines header contains the two executable hashes. The final statistical comparisons never combine timings from these different experiments.

| Files | What changed | Observation |
| --- | --- | --- |
| `opta-*.jsonl` | Compare newly read bytes to the approved originals during a live task. | Across 100 pairs on 61 files the median was 385.785 ms in the control and 92.480 ms with revalidation. Median sampled controller PSS rose from 3,756 to 3,892 KiB. |
| `optb-*.jsonl` | Share unchanged file bodies across private revisions. Assemble edits once and use a cursor when reading a patch. | A new 100-pair comparison against the release showed 3,756 and 3,372 KiB respectively on 61 files. It cannot isolate the effect of each individual change. |
| `initial-*.jsonl` | First alpha.4 build, including shared syncs for pure checks. | Two 100-pair text comparisons and the original six platform build records. The controller subsequently changed. |
| `opt-compact-*.jsonl` | Hash the trusted source manifest at build time. | On 40 pairs of the one-file task, median sampled PSS fell from 2,848 to 2,588 KiB. p95 time was higher in this pilot. |
| `opt-lean-*.jsonl` | Give session observations to the attached client without retaining a duplicate history. | In 60 pairs of nine large reads, median sampled PSS fell by 108 KiB. On the tiny repair the new median was slower. A further 300 pairs found a lower median and a 3.5% higher p95. Both experiments are retained. |
| `optest-*.jsonl` and `opt-agent-pilot-agent.jsonl` | One warm-up pair and one measured pair with the guest. | A TypeScript warm-up on the control stopped with an invalid supervisor result. The other warm-up and trial records remain alongside it. No reliability estimate follows from these pilots. |
| `opt-portable-*.jsonl` and `opt-codex-*.jsonl` | Check the measurement code during compilation. | The first readiness capture stopped because the test incorrectly expected a task ID on a utility command. No task was opened. The protocol check was fixed. Compilation competes with these trials. |

The warm-up is pair 0. Read-only successes use `answered`. A zero count for `verified` on those rows is correct. Some earlier records omit newer measurement fields. The pilot programs and debug builds were not packaged as releases.

During development a reduced-machine boot trial timed out twice without a complete response and a single translation thread showed no clear advantage. An early checkpoint experiment lost a TypeScript worker. An interrupted image build ran out of temporary storage. The build was repeated after reclaiming generated build intermediates. Those were development failures, outside the final fixed protocol. They are reasons to keep guest restore experimental. No external model requests were made by these experiments.
