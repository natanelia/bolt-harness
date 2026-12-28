# Does a shorter tool presentation transfer to fresh tasks?

This is a small offline development test of one release controller and one explicitly reviewed local presentation. The primary outcome is the **number of exactly delivered tasks out of twelve**. A wrong answer, missing evidence, premature finish, wrong save, missed deadline or incomplete delivery earns no credit. Preserve every attempt. The results cannot establish model superiority or production readiness.

## Design fixed before inference

- Four separate three-file projects per language, split evenly across Python, JavaScript and TypeScript. Six questions include three in Trusted chat and two requiring more evidence than the opening line. Six edits include calculations, repeated values and nearby settings that must survive. Each project appears once per arm.
- Each pair uses the same Linux x86-64 alpha.10 executable, prompt, project, permission, exact opening line and ordered controller schema. The terminal supplies that initial observation through its own guided lookup. No benchmark hint is appended. Both arms receive the same `--operation-first` and `--guide-actions` flags. The candidate alone installs a reviewed presentation inside a fresh private peer.
- The ordering is fixed and counterbalanced. Each arm goes first on two projects per language, three questions, three edits and one question needing more evidence. The [cases](questions.py) were composed separately from the presentation. They are visible in this checkout. After exposure use separate fresh tasks to judge later revisions.
- Each attempt launches a new terminal, private home, checkout, scoped local socket and CPU peer. Only the synthetic checkout can be saved. Every decision passes through Bolt's ordinary parser, permission checks and receipt path. The worker withholds run operations. It never imports the tasks or reference answers during inference. Nothing downloads a model or requests provider inference.
- The pinned decoder is Qwen2.5-Coder-1.5B-Instruct Q4_K_M on CPU with llama-cpp-python 0.3.19, two threads, 512-token batches, 16,384 context tokens, 4,096 output tokens per call and temperature zero. Prefix reuse is off. Each task has 240 seconds, four decisions, two edits, a 4,096 MiB peer allowance within 5,120 MiB, and zero paid API allowance. Peer startup and teardown also enter total time.

## What gets credit

A question must end **answered** with the exact requested answer and references covering the required source lines. Each reference must match its file, byte range, line number, original digest and permission-specific revision. A single range can cover both necessary lines. Every reference must contribute relevant evidence. The complete project must be unchanged. Even attempting an edit loses credit on a question, including when Trusted would allow it.

An edit needs the exact candidate revision and diff, the expected full project on disk, the right original backup and exactly one modified file. Each neighbor's bytes, identity and metadata are rechecked. The observed status remains **partial** because these tasks have no project test contract. An intermediate candidate alone earns no delivery credit.

The [scripted preflight](scripted.jsonl) passed all twelve tasks in fourteen controller requests. The [negative controls](counterexamples.jsonl) include two plausible answers, two wrong saves in disposable homes and an exact draft followed by a refusal. All five lost credit. These controls used no model. Replay them on Linux with Python 3.11 or newer from the repository root.

```sh
lab=experiments/local/fresh-questions
python3 -ISB "$lab/run.py" --audit "$lab/scripted.jsonl"
python3 -ISB "$lab/counterexamples.py" --audit "$lab/counterexamples.jsonl"
python3 -ISB -m unittest discover -s "$lab"
```

For fresh scripted controls, use an independently trusted release binary in `BH`. Choose an available CPU. These commands never load a candidate adapter.

```sh
out=$(mktemp -d)
taskset -c 4 python3 -ISB "$lab/run.py" --binary "$BH" --capture "$out/scripted.jsonl"
taskset -c 4 python3 -ISB "$lab/counterexamples.py" --binary "$BH" --capture "$out/negative.jsonl"
```

## Optional CPU comparison

Use only a trusted offline development machine, reviewed Python environment and authorized local GGUF. Set `PYTHON`, `BH`, `GGUF` and `ADAPTER` to absolute paths and `APPROVED_SHA256` to the independently reviewed entry point digest. The adapter is **executable Python with your local rights**. The worker calls `install(peer)` once before backend initialization. It must modify the private peer in place and return `None`. Supply any other reviewed local scripts with repeated `--dependency FILE SHA256`. Pins check the enumerated files. They cannot constrain arbitrary Python or validate every transitive import.

```sh
lab=experiments/local/fresh-questions
out=$(mktemp -d)
taskset -c 0,1 "$PYTHON" -IB "$lab/run.py" \
  --binary "$BH" --gguf "$GGUF" --scripted "$lab/scripted.jsonl" \
  --adapter "$ADAPTER" --sha256 "$APPROVED_SHA256" --capture "$out/native.jsonl"
python3 -ISB "$lab/run.py" --audit "$out/native.jsonl" \
  --scripted "$lab/scripted.jsonl" --sha256 "$APPROVED_SHA256"
```

Replay never imports the adapter, opens weights or runs a terminal. It verifies the scripted control digest, both source identities, fixed pair order, common first observation, per-request metadata, token totals and graded outcomes. Use the exact scripted file supplied at capture. A truncated or inconsistent run has no successful summary. A local digest detects changes and does not authenticate the recorder.

## Reading the record

The stream contains a configuration, one observation per attempted task and a final digest and summary. The benchmark retains no controller prompt, generated prose or local socket key. Raw files include observed operations, original and model-facing message and grammar hashes, content byte counts, status, first byte and decision timings, sampled controller PSS and peer memory counters. Memory samples cover different processes and instants. Do not add them into a whole-workload peak.

`changed_presentations` counts decisions where the final message or grammar differs from the ordinary guided call. `delivered_after_change` describes those tasks and cannot by itself show a benefit. Compare all twelve outcomes in each arm, including fallbacks. `reported` covers controller-observed usage, `complete` checks its coverage and `model_tokens` separately sums returned decoder counts even if a subsequent decision was rejected. Missing reports mean unknown use. Avoid per-success ratios for incomplete accounting or zero successes. These tiny synthetic tasks are unsuitable for a statistical performance claim.

## Result on twelve new projects

**Do not enable the combined edit shortcut.** The shorter presentation solved seven of twelve tasks and sent two wrong changes to disk in disposable projects. The errors occurred in the task to double an integer and the task to change one field of a two-field object. In both cases a syntactically valid response with a closing summary failed the expected file comparison. All saves retained a partial verdict. There were no saves on questions.

[All 24 attempts](paired.jsonl) used the shipped Linux x86-64 controller with local Qwen2.5-Coder-1.5B-Instruct Q4_K_M. The [candidate decoder](../line-tools/adapter.py) was frozen before inspecting the independently authored tasks. This family is now exposed. Keep the six questions, six edits and every failure in the totals.

| Observation | Original guided | Shorter presentation |
| --- | ---: | ---: |
| Correct cited answers | 0/6 | 3/6 |
| Exact saved changes | 0/6 | 4/6 |
| Incorrect saved changes | 0 | **2** |
| Total saves | 0 | 6 |
| Model requests with usage | 25/26 | 12/12 |
| Reported input / output tokens | 25,665 / 777 | 3,480 / 241 |
| Content bytes presented to the model | 120,606 | 13,356 |
| Time including startup | 1,259.88 s | 238.54 s |

One original request has no reported token count. Setup and failed attempts are charged. No efficiency per success is defined for the original arm, which delivered nothing exactly. Both arms shared a machine with other work. The shorter form reached a decision in a single call every time, including when it needed more evidence. A smaller prompt does not resolve that missing evidence.

```sh
lab=experiments/local/fresh-questions
python3 -ISB "$lab/run.py" --audit "$lab/paired.jsonl" --scripted "$lab/scripted.jsonl" \
    --sha256 2f33db5a76eb3ea4d8424c1bfbb3820fd5fabb43fc8d087a135b045c85eb0bdf
python3 -ISB -m unittest discover -s "$lab"
```
