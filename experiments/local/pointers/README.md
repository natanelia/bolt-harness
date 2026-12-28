# Can the controller preserve the rest of an edited line?

The earlier [line trial](../marked/README.md#independent-model-results) produced 4 correct deliveries out of 12. It attempted edits on three questions. The controller refused those attempts under the independent study's limits. Test a narrower representation while preserving **one conversation, one permission and the same developer input**.

## Frozen plan

Use [the next independent synthetic suite](../pointer-holdout/grade.py) committed in `22da34a`, with its exact scorer and six questions and six edits. All sessions open in Sandboxed chat. The first tool observation for all three arms contains the same explicitly marked file or lines. The worker cannot mount the original folders or grade its own work. The separate study interlock sees the allowed target and whether to withhold an attempted edit after decoding. Never use that signal for prompt construction. Every attempt must leave both directories unchanged and reject a second preview after a downgrade.

| Arm | Model interface |
| --- | --- |
| Marked | The ordinary 0.2 permissions and controller observation |
| Lines | Previous experiment, answer or regenerate a line |
| Tokens | [New experiment](choice.py), pick a line and one value, or specify the old and new words, numbers or times |

The new arm can reduce the existing offer under uncertainty. A fixed set of English question and edit cues outside the marked filename influences the shape of the reply. Wording cannot add permission. The experiment is deliberately narrow. The cues are fallible, particularly with mixed, negated or multilingual requests. Nothing here is a general intent classifier. A return of line zero or malformed reply ends that attempt. A token must match a unique delimited occurrence on the selected line. Duplicate source lines require a replacement against the complete exact observed bytes. The controller still checks the source and span. Correct edits must close with another decision and remain private, unverified and reviewable. **Never interpolate model or source strings into a grammar.**

Use the same executable, CPU model, deadlines and per-task costs as the [previous experiment](../marked/README.md#reproduce). Seed 611932, one fresh terminal and model worker per trial, four decision slots, one edit. Run every permutation once per task category. Primary measure is independently correct delivery within bounds. Report questions and edits separately, including any edits on questions, incorrect drafts, missing evidence, usage on withheld decisions, elapsed time and setup. Hold any candidate with an undesired edit, a policy or process failure or missing evidence. No default can be selected on 12 toy tasks.

The [method diff](method.patch) applies only to a temporary copy of the previous measurement code. [The driver](lab.py) extracts the exact files from the pinned Git revision, leaving original historical recordings auditable. Scripted controls verify identical opening requests, pin each presentation, check the operator-visible workflow and independently grade the submitted action. For Tokens the control supplies a canonical action after recording the opening prompt and grammar. It does **not** test whether the decoder can express that action. [Exact expansion tests](test_choice.py) are separate. Real runs always go through the decoder and translator.

## Replay

Run from a Git checkout. Use the earlier Linux prerequisites for new captures. The audits take no model or network.

```sh
p=experiments/local/pointers
python3 -ISB "$p/test_choice.py"
"$PYTHON" -IB "$p/lab.py" --holdout --binary "$BH" --capture "$OUT/controls.jsonl"
taskset -c 0,1 "$PYTHON" -IB "$p/lab.py" --holdout --binary "$BH" --gguf "$MODEL" \
  --scripted "$OUT/controls.jsonl" --capture "$OUT/model.jsonl"
python3 -ISB "$p/lab.py" --holdout --scripted "$OUT/controls.jsonl" --audit "$OUT/model.jsonl"
```

## Independent CPU results

**Keep all three alternatives out of automatic selection.** One arm offered an edit on four questions. The smallest arm proposed no valid edits at all. Its two correct answers came from six questions. Most of its speed came from stopping early.

[36 fresh terminal sessions](model.jsonl) used the same Qwen2.5-Coder-1.5B-Instruct Q4_K_M, pinned Linux controller and initial marked source as the [36 scripted controls](controls.jsonl). These are 12 synthetic tasks with distractors, on an Intel Xeon Platinum 8573C under shared load. The CPU model was restricted to CPUs 0 and 1. A second CPU experiment and the paced retention run shared the machine. These cases are now exposed.

| Arm | Cited answers | Exact private edits | Calls / reported | Input + output tokens | First prompt median | Task median | All tasks + separate setup |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Marked | 0/6 | 0/6 | 34 / 34 | 22,100 + 1,163 | 2,226 B | 98.308 s | 1,185.670 + 72.878 s |
| Lines | 0/6 | 1/6 | 16 / 10 | 3,654 + 429 | 943 B | 16.771 s | 243.907 + 60.404 s |
| Tokens | 2/6 | 0/6 | 12 / 6 | 2,489 + 202 | 770 B | 11.424 s | 142.067 + 56.313 s |

* All 34 Marked proposals searched despite the selected source. Inference took 1,184.682 seconds of the 1,185.670 measured task seconds.
* Lines produced one correct and three incorrect drafts. The independent study boundary stopped four edit attempts on questions. Two other decisions failed validation. Neither returned answer passed the exact grade.
* Tokens yielded two exact responses, two wrong responses and two invalid decisions on questions. On edits four decisions failed validation and two returned an answer instead. Its question detector mistook condition words in edit requests for requests for information. Some requested changes, including a comparison operator, cannot be expressed in the token schema.

Usage includes the worker counters of all denied and invalid attempts even when no usage reached the controller. Max worker RSS was 2,414,352 KiB across arms. Peak sampled controller PSS was 6,044 KiB. Every original and post-downgrade check held. Each draft was unverified. No guest, paid service or human review was used. We can conclude that changing the answer format alters model behavior on this sample. We cannot conclude that the smaller representation improves delivery in general.
