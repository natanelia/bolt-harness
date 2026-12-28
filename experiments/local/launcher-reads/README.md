
# One question after opening a project

A small CPU model previously tried an unavailable edit in response to a question. Can restricting its **decoder choices** help without additional instructions? The pilot on one public welcome example motivated the change. It earns no credit here.

## Fixed plan

The [eight independent questions](../held-reads/cases.json) were submitted at `9024550`. Before looking at a question or expected answer we fixed the runtime, the schedule, the grade and the handling of missed answers. Every project is synthetic. The same Qwen2.5-Coder-1.5B-Instruct Q4_K_M file, CPU runtime and Bolt alpha.10 binary run twice for each project. Both installs use the standard two-thread setup, Auto help and no opt-in prefix retention. A new home, project, launcher and model process start for every question. All access is **Read only**. No grading feedback is returned. No provider credentials, repair hints or network are used.

- **ordinary** uses the 0.2.0 launcher before the permission filter (`0cb3211`).
- **permissions** uses the 0.2.0 launcher after it (`9d78136`). In a recognized chat, the local decoder only offers the operations selected for that state. The controller enforces the same permissions in both arms. The prompt bytes stay the same for the same observed state.

One submission per arm and project, in pairs shuffled with seed 802623. Each arm goes first four times. Keep every failure. Never rerun for credit. A missing outcome is a miss. Investigate a broken harness on the welcome example only. An incomplete capture cannot support a positive comparison.

An exact delivery requires the trimmed answer to equal the specified literal, a current citation covering the declaration and a successful answered receipt. Every citation must match that span's file, line start, content digest and revision. Check that the full scope and base match the input, project bytes and file identities are unchanged, no patch was issued and there were no remote calls, edits or unresolved effects. No credit for an uncited guess or an answer that merely includes the literal. The score is specific to this explicit answer format.

Report elapsed time from submission to the next ready prompt including model verification, load and retries. Record one-time profile creation and the next startup separately. Retain reported token counts and memory samples per task. Missing cache evidence remains unknown. The native peer's Linux high-water estimate is RSS including mapped weights, separate from the terminal's sampled PSS.

A second, **unscored** check uses `--probe` and `--reuse-prefix` only with the new decoder. Ask the known welcome question twice with a Read only → Sandboxed → Read only round trip between submissions. Check the peer remains the same and inspect the reported cache counters, including any cold starts.

## Development checks

The [welcome run](welcome.jsonl) started with 0 reused tokens out of 313. The very first model call after the permission round trip reused 294 of 313. It was followed by two more calls at 294 of 419 and 402 of 509. The cache is opt-in, local to the connection, and expires after 30 seconds idle. A fresh session starts cold. The trial demonstrates one particular round trip in the same process and provider. It cannot predict a cloud provider's billing or eligibility.

In that unscored prompt both replies showed the correct value and citation. Neither reply consisted of the requested literal alone under the later exact-match rubric. The welcome question asks for a citation without specifying the output format. The initial diagnostic captured only whole-turn counters and its auditor expected a separate Bedrock field that Bolt does not emit. It gave 696 and 990 reused input tokens. This capture repeats that welcome diagnostic with the four actual attempt counters and a complete per-call breakdown. The terminal and decoder binaries were unchanged.

To rerun the checks from the repository root:

```sh
lab=experiments/local/launcher-reads
python3 -ISB "$lab/test_study.py"
python3 -ISB "$lab/study.py" --probe --audit "$lab/welcome.jsonl"
taskset -c 2,3 python3 -IB "$lab/study.py" --ordinary "$BEFORE" --permissions "$AFTER" \
    --gguf "$MODEL" --capture "$OUT/read.jsonl"
```

Set the install paths to folders containing `bh`, `bh-local` and `integrations/local/{peer,chat}.py`. Exact digests are checked at both ends of the run. Use Python 3.11 or later with `llama-cpp-python==0.3.19` on Linux x86-64. The [study](study.py) does not save question text or answer bodies. It retains hashes, scope metadata, citations and token counters. The [tests](test_study.py) exercise stale and misplaced citations, missing results, writes, wrong literals, statuses and schedule balance.
