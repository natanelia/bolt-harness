# One line, one model decision

**Experiment withheld.** The [independent task set](../fresh-questions/README.md#result-on-twelve-new-projects) exposed two incorrect direct saves. Use only with disposable projects.

This local CPU experiment tests whether a small model can do more useful work when Bolt fills in bookkeeping fields. It covers the fresh line that guided project chat can already supply for a named definition. The model chooses the action, answer, entire replacement and closing words. The adapter never looks up an expected value, guesses a goal from its wording, calls a tool or writes a file.

## Scope

The [adapter](adapter.py) compares the exact stable policy, full controller schema, guided grammar and response offer before shortening a call. It needs one complete current line, zero omissions, listed files, no selected checks and a fresh project turn. It retains the goal, file inventory, line text, grant, remaining counts and safety instructions. It never removes unrecognized fields to make a request fit. A permission change, new policy, unfamiliar observation, additional tool, incomplete scope or unsupported input keeps the normal peer presentation. A call outside this experiment may still get the ordinary guided decoder's constraints.

| Choice in the shorter grammar | Ordinary controller request |
| --- | --- |
| `answer` | Finish and cite the sole current span |
| `read` or `search` | Read the first 100 lines of a named file or perform a literal lookup |
| `stage` | Replace one current line and continue |
| `change` and `summary` | Replace one line and explicitly finish on success |

Edits require the original Trusted grant and combined change offer. The replacement preserves the original line ending. The encoder never supplies a missing summary, retries a broken choice or turns an unchecked save into verification. Rust independently checks authority, bytes, freshness and execution limits. This experiment can still produce wrong answers, edits or omissions. Always use disposable fixtures when testing Trusted chat.

## Before model tests

The two [frames](frames.json) are stripped, synthetic alpha.10 controller requests. The [schema](../action-bounds/controller.json) and the decoder hook are tested with no model. The scripted preflight feeds 24 ordinary chats through the new observer to check eligibility. Both scripted arms retain the original actions. They measure no model quality, token savings or inference speed.

The paired model trial uses a fresh process per task, the same twelve known tasks as [the unrestricted comparison](../../../scripts/bench_release_decodes.py), similar launch conditions and alternate first positions. Both sides use the guided opening and action filter. The line side changes only the local model presentation. Record correct cited answers and exact delivered saves separately. Record private candidates separately from saves. Charge all attempts, timeouts and reported tokens. Demand no unintended edit on any question. A gain on these exposed examples alone cannot justify enabling this by default.

Run on Linux x86-64 with the alpha.10 preview, the matching [offline CPU runtime](../../../integrations/local/README.md), Python 3.11+ and the pinned approved Qwen2.5-Coder-1.5B-Instruct Q4_K_M model. Set `BH`, `PYTHON` and `GGUF` to absolute paths. No network or account is involved.

```sh
lab=experiments/local/line-tools
python3 -ISB -m unittest discover -s "$lab"
out=$(mktemp -d)
taskset -c 0,1 "$PYTHON" -IB "$lab/paired.py" --binary "$BH" \
  --capture "$out/script.jsonl"
taskset -c 0,1 "$PYTHON" -IB "$lab/paired.py" --binary "$BH" \
  --gguf "$GGUF" --scripted "$out/script.jsonl" --capture "$out/model.jsonl"
python3 -ISB "$lab/paired.py" --compare "$out/model.jsonl" "$out/script.jsonl"
```

The final command checks the event chain, identities, controller openings, decision counts, grades, usage and initial model-facing hashes. It does not load weights or run a tool. `new_delivered` is an inherited field for two projects added during an earlier study. All six projects are exposed here.

## Known project results

The [24 CPU observations](native.jsonl) favor the smaller format on these development tasks, but show a third incorrect direct save across the two studies. In this run the incorrect change was in the backoff setting. All five saves stayed partial. No adoption.

| Observation | Guided | Short |
| --- | ---: | ---: |
| Exact cited answers | 1/6 | 5/6 |
| Exact saves | 0/6 | 4/6 |
| Other saves | 0 | 1 |
| Requests with usage | 15/15 | 11/12 |
| Reported input / output tokens | 14,856 / 458 | 2,984 / 209 |
| Prompt content bytes presented | 66,969 | 12,175 |
| Elapsed including startup | 744.93 s | 280.58 s |

The locale edit stopped without a complete report. A closing summary is insufficient evidence for a save. The [independent questions and changes](../fresh-questions/README.md) had two more incorrect saves and a lower delivery rate. Do not use this adapter for Trusted work.

```sh
lab=experiments/local/line-tools
python3 -ISB "$lab/paired.py" --compare "$lab/native.jsonl" "$lab/scripted.jsonl"
```
