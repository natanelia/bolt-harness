# Can a model use the first useful observation?

This offline development experiment begins with a normal message in project chat. Each project has three synthetic files, an exact answer, one permitted correction and unrelated values that must survive. Reuse the four exposed projects in the [transfer pilot](../local-transfer/README.md) and add two cases involving a locale and a retry count. These six small projects do not represent a distribution of real repositories.

**Count a delivery only after reading it back.** Questions require the exact unquoted value and a matching current citation. Changes require the exact patch, preserved adjacent values, a confirmed save in the temporary project and consistent evidence. The project has no registered behavior test, so even a correct saved edit is partial. A private candidate does not count as a save.

## Controls

Two pinned binaries use the same projects, budgets and CPU-only peer. The opening protocol uses Bolt `aba1158` on CPUs 0 and 1. The finish protocol uses `2982e84` on CPUs 2 and 3. Both are checkpoint development builds for Linux x86-64 with release optimization, LTO off and 16 codegen units. The latter binary can accept an explicit completion summary attached to one exact edit when the task contract permits it. The compiler also includes intervening changes, including ChatGPT accounting. These are separate development observations. They do not isolate the cost of a single change.

Both [opening](opening-scripted.jsonl) and [finish](finish-scripted.jsonl) scripted controls correctly deliver six answers and six edits in 18 decisions. Both deliberately use two decisions per edit to test the ordinary fallback. The first prompt changes when the optional completion example is offered. Use equal initial bytes only when comparing decoding options on the same binary.

```sh
d=evidence/development/opening
python3 -IB scripts/bench_opening.py --audit "$d/opening-scripted.jsonl"
python3 -IB scripts/bench_finish.py --audit "$d/finish-scripted.jsonl"
python3 -IB scripts/test_bench_opening.py
```

Capture requires a private machine with enough headroom for the pinned [local model](../local/README.md), the matching interpreter and the exact development binary. Logs contain identities, counts, grades, timings and action labels. They omit model replies and private connection details. Replay uses Python only and rejects changed controls, substituted patches and missing rows. The local digest detects corruption. It cannot prove authorship.

## Local inference, 28 December

Each row includes all twelve attempted tasks with Qwen2.5-Coder-1.5B-Instruct Q4_K_M, llama-cpp-python 0.3.19 and two CPU threads. The deadline was 240 seconds per task with at most four decisions and two changes. No remote model or paid endpoint was used. Prompt bytes include all decisions. Private patches are exact matches to the expected file changes, including the preservation examples. A qualified save also requires the agent to finish and the controller to confirm installation.

| Development condition | Exact answers / 6 | Exact private patches / 6 | Exact saves / 6 | Requests | Input / output tokens | Prompt bytes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [Ordinary](opening-ordinary.jsonl) | 0 | 0 | 0 | 27 | 11,824 / 1,535* | 49,345 |
| [Guided first observation](opening-guided.jsonl) | 2 | 6 | 0 | 25 | 26,218 / 1,161 | 116,568 |
| [Same opening and filtered actions](opening-choices.jsonl) | 2 | 6 | 0 | 26 | 27,296 / 1,031 | 121,238 |
| [Optional combined finish](finish-choices.jsonl) | 2 | 2 | 0 | 20 | 20,449 / 837 | 91,832 |
| [Shorter instructions and combined finish](guided-choices.jsonl) | 2 | 0 | 0 | 18 | 13,658 / 977 | 60,283 |

\* One ordinary request failed at the provider boundary. Its usage is unknown. The row includes 26 reports. Comparing token cost per delivery for an arm with zero deliveries is undefined. Other processes shared the host. Task order differed and cases were exposed during development. The raw wall times are useful diagnostics and cannot support a timing ranking.

The two guided opening runs produced the right private bytes on all six repairs, then stopped without a confirmed save. The filtered run recorded three consecutive change decisions for each repair. The harness kept the originals intact and withheld a successful verdict. A separate model decision still controls completion of an unchecked task.

The [shorter reference](brief.patch) on top of `2982e84` reduced total prompt bytes by 34.4% relative to the combined-finish condition. It lost both exact candidates without improving delivered results. We removed this variant. Its [scripted control](guided-scripted.jsonl) passed all twelve tasks. The identical initial prompts in the first guided pair isolate one decoding choice. Prompt and binary changes make the other rows separate observations. A single small checkpoint and six exposed examples cannot establish a default for other models.

```sh
d=evidence/development/opening
python3 -IB scripts/bench_opening.py --audit "$d/opening-ordinary.jsonl"
python3 -IB scripts/bench_opening.py --audit "$d/opening-choices.jsonl" --pair "$d/opening-guided.jsonl"
python3 -IB scripts/bench_finish.py --audit "$d/finish-choices.jsonl"
python3 -IB scripts/bench_guided.py --audit "$d/guided-choices.jsonl"
python3 -IB scripts/test_bench_opening.py
```

## Follow-up experiment with an interrupted series

The [after-edit experiment](../../../scripts/bench_after_edit.py) keeps the existing guided model and original Rust controller. Immediately after a successful private change with fresh spans, the optional local decoder temporarily removes the next change action. The model can finish or inspect again. It still owns the choice. The filter never saves files or supplies an answer.

The [scripted control](after-edit-scripted.jsonl) passed all twelve cases. The [shared-peer inference series](after-edit-incomplete.jsonl) is **incomplete**. Seven tasks have receipts, including two exact saves and two repair timeouts. The next task had no recorded peer request. The driver stopped on that missing log and the remaining tasks did not run. Compilation shared the machine during this run. The record deliberately has no terminal summary or aggregate ranking. The next experiment must start a new peer per task, preserve missing observations and charge startup separately.

`python3 -IB scripts/test_bench_after_edit.py` checks the seven recorded rows, rejects the interrupted series as complete evidence and exercises the decoder boundary.

## Isolating the decoder comparison

Each case in the new protocol starts a fresh peer, terminal, project and private state. Both arms use operation-first local decoding and the same guided prompt. The filter can only suppress the change action for the next decision after a successful change. Each arm goes first for three questions and three repairs. A shared pair must have identical initial prompt digests. Report peer startup and total run time as well as task time. Each 240-second task allowance begins after the peer and terminal are ready. A launch failure or missing observation prevents an aggregate result.

The [opening controller](isolated-scripted.jsonl) and [Linux preview](preview-scripted.jsonl) passed both sets of 12 scripted controls. The scripted peer ignores decoder masks. This establishes the endpoint and grader for each case. The preview also accepts a combined edit and completion. Initial bytes differ across these builds. Compare arms within each binary only.

Use `scripts/bench_isolated_decodes.py` for the opening controller or `scripts/bench_release_decodes.py` for the preview. Audit without a model or binary. Capture only with the matching local CPU model and an isolated Python installation.

```sh
python3 -IB scripts/test_bench_isolated_decodes.py
python3 -IB scripts/bench_release_decodes.py --audit evidence/development/opening/preview-scripted.jsonl
taskset -c 0,1 "$PYTHON" -IB scripts/bench_release_decodes.py --capture "$WORK/check.jsonl" --binary "$BH"
taskset -c 0,1 "$PYTHON" -IB scripts/bench_release_decodes.py --capture "$WORK/paired.jsonl" --binary "$BH" --scripted "$WORK/check.jsonl" --gguf "$GGUF"
```

### Alpha.10 with the CPU model

[All 24 model attempts](preview-paired.jsonl) completed on 28 December. **No change was proposed in either arm.** The after-edit filter therefore never had a chance to intervene. The result says nothing about its effect once an edit is made.

| Qwen2.5-Coder 1.5B Q4_K_M | Exact answers | Exact saves | Reported input / output tokens | Peer startup | Entire trial arm |
| --- | ---: | ---: | ---: | ---: | ---: |
| Guided | 1/6 | 0/6 | 14,856 / 458 | 69.08 s | 637.25 s |
| Inspect again after editing | 1/6 | 0/6 | 14,856 / 458 | 75.89 s | 654.41 s |

Both arms had 15 reported decisions for 12 tasks. Five tasks stopped on an unrelated lookup, three repeated a read of the target and four ended with an answer. Only the integer question had both the correct value and citation. Three repairs received answers without edits. The trial used CPUs 0 and 1 on a shared Linux host while other local model trials used CPUs 2 and 3. The different launch times cannot establish a scheduling effect.

Use `python3 -ISB scripts/bench_release_decodes.py --audit evidence/development/opening/preview-paired.jsonl`. The next [line presentation](../../../experiments/local/line-tools/README.md) changes the first choice, where this loss occurred.

### Earlier opening controller with the CPU model

[All 24 fresh attempts](isolated-paired.jsonl) on the older opening build used the same synthetic cases. The model generated exact private patches on every repair in both arms. Delivery differed at the decision **after** the first change.

| Older controller only | Cited answers | Exact private results | Exact saves | Reports / calls | Reported input / output tokens | Total including peer setup |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Guided | 2/6 | 6/6 | 0/6 | 26/26 | 27,296 / 1,031 | 1,396.79 s |
| Inspect again after editing | 2/6 | 6/6 | 3/6 | 23/24 | 23,869 / 894 | 1,445.81 s |

In the second arm the model finished after changing the Python, backoff and locale files. These three saves matched the expected files. They still carry a **partial** verdict because no independent project checks were selected. Two other repairs reread the target and attempted another edit. The JavaScript repair lost the response after its first change. Its missing usage remains unknown and the attempt stays in the denominator.

The two builds put the bottleneck at different decisions. Reinspection only helped on the build that reached an edit. Alpha.10 never reached one in this trial. Retain both results and require a fresh evaluation on the intended controller before changing its defaults. Use `python3 -ISB scripts/bench_isolated_decodes.py --audit evidence/development/opening/isolated-paired.jsonl` to replay all pairs.
