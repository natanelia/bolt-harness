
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

## Independent read results

**Three exact deliveries out of eight, up from zero.** The smaller set of available actions helped the 1.5B model on three questions. Five missed the requested result. The ordinary setup blocked every request on the first decision, so its lower time measures early stops. Neither route provides strong general evidence of coding quality.

| Setting | Exact and cited | Partial | Blocked | Model calls | Input + output | Median wall | Peer peak RSS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Ordinary | 0/8 | 0 | 8 | 8 | 2,905 + 504 | 31.394 s | 2,389,292 KiB |
| Permissions | 3/8 | 4 | 1 | 24 | 10,414 + 700 | 65.193 s | 2,407,836 KiB |

[All sixteen receipts in reduced form](read.jsonl) preserve the actual usage. Every attempt had an unchanged source tree and the expected base. No edit, check, external call or execution was observed. No cached token counts were reported with prefix retention off. The maximum sampled terminal PSS was 6,696 KiB for ordinary and 7,108 KiB for permissions. Across all eight questions, including failures, elapsed time from submission to editor return totaled 247.145 and 523.153 seconds respectively. Profile creation added 21.903 and 20.508 seconds.

The new route answered h01, h02 and h06. It stopped after two model calls on h04 and returned partial results on h03, h05, h07 and h08 after three or four calls. The five misses had no final citations. These records show the status, counts and sizes for each attempt. They cannot identify a particular incorrect tool argument. Inspecting the failures makes this now a development set. Later improvements require fresh questions.

These were CPU trials on one Linux x86-64 host (Xeon Platinum 8573C, kernel 6.18.64, CPUs 2–3, Python 3.12.14). Inference was sequential within the comparison. Other work ran on the same machine, including private site assembly and an independent package check on separate CPU cores. The eight pairs share a model, machine and task type. They do not establish a reliable rate, a performance default or a ranking against other clients. To audit both attempts for every project, run `python3 -ISB experiments/local/launcher-reads/study.py --audit experiments/local/launcher-reads/read.jsonl`.
