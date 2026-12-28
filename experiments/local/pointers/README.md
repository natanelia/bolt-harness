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
