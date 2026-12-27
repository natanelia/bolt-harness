# Can a small CPU model work in ordinary project chat?

Development protocol, 27 December 2026. The [earlier layout experiment](../local-layout/README.md) found a correctly cited Python answer with the wrong value. The new project keeps that question, assignment and repair, and adds two other files, including a distractor. The other three exercises are fresh Python, TypeScript and JavaScript examples. Each project has three files and each question asks for an exact value with a citation. Each repair asks to change one value while preserving every other byte. All are synthetic. No account or remote provider is involved.

## First two arms

**Neither presentation delivered an exact answer or save in the first eight attempts per arm.** No project file changed. The prior [single-file result](../local-layout/README.md) did not transfer to these ordinary, unscoped project chats. The displayed dates and numbers belong to this development binary and CPU model only.

| Arm | Questions exact | Saves exact | Attempts by terminal status | Calls reporting usage | Reported input / output | Attempt seconds |
| --- | ---: | ---: | --- | ---: | ---: | ---: |
| [Default](default.jsonl) | 0/4 | 0/4 | 4 blocked, 3 partial, 1 provider failure | 10/11 | 4,032 / 489 | 212.221 |
| [Layout](layout.jsonl) | 0/4 | 0/4 | 1 blocked, 6 partial, 1 provider failure | 16/17 | 7,230 / 1,009 | 634.592 |

In Default, all four read-only questions first proposed a change. Bolt blocked them. Three repairs proposed changes without first obtaining a span. The JavaScript repair proposed a run that the experiment withheld. The controller received no usage report for that request.

Layout’s four questions proposed inspections, but none yielded a correct cited answer. Three repeated this action class three times. The recorded `inspect-other` class excludes a plain path read or single literal query and can include structured ranges. It cannot establish which bytes the model saw. Three repairs still proposed changes before an inspection. The witness repair reached the 150-second local transport deadline without a first byte or usage report. These misses meet the predeclared condition for trying a first-turn search example.

Times sum all attempts, including failed work. Peer launches took 7.380 and 7.259 seconds separately. Maximum sampled controller PSS was 6,795 and 6,728 KiB respectively. Peer VmHWM reached 2,403,864 and 2,413,760 KiB. These are separate process observations on a shared machine, with no whole-workload memory or latency claim. Some controls overlapped unrelated work and the Pi scripted preflight. Usage is incomplete in both arms. Cost or time per successful outcome is undefined.

## One extra search example

[Search](search.jsonl) delivered **one exact cited answer and no saves**. Layout delivered neither. The original first controller prompt had the same digest in all three arms for each corresponding task. Appending a 135–140 byte example to Layout made the model first propose the named literal in all eight attempts, versus zero first proposals containing that literal in the two controls. The original instructions, tool schema and controller were unchanged. A proposal alone establishes neither a successful lookup nor delivery.

| Project | Question | Repair |
| --- | --- | --- |
| Sensor witness | Blocked after two decisions | Blocked after two decisions |
| Fresh Python | Partial, no answer | Partial, no patch |
| TypeScript | Exact answer and reference | Exact private patch, budget exhausted |
| JavaScript | Partial, no answer | Exact private patch, budget exhausted |

The TypeScript repair reached the correct patch on its fourth decision. The JavaScript repair proposed two changes, one of which was installed privately. Both retained the expected private revision and diff but exhausted the decision budget before delivery. Neither changed the temporary checkout. A candidate alone cannot count as an accepted or saved result.

All 27 requests reported usage, totaling 13,807 input and 1,208 output tokens. The eight attempts took 684.715 seconds combined, with a separate 10.343-second peer launch. Peak sampled controller PSS was 6,843 KiB and peer VmHWM reached 2,410,932 KiB. The target identifier occurred exactly once in each tiny project. These related, single-observation cases do not justify enabling the example by default or inferring lower total token use.

## Fixed before inference

- The controller is a copy of the Linux x86-64 development build from the deferred-scan work. SHA-256 `ce812a1b48d9c67b1f7f3c79cd2a31012403bf8790f66b430e711096e73c6510`. The interpreter runs llama-cpp-python 0.3.19 CPU with Qwen2.5-Coder-1.5B-Instruct Q4_K_M, temperature zero, two threads, 512-token batches and no prefix reuse. CPU affinity is 2 and 3. Model, peer and script hashes are in each archive. No downloads occur.
- Each arm starts a separate peer. Each attempt opens a fresh 90×24 PTY and a new project, home, task store and ordinary `bh chat` process. The driver picks Read only or Trusted through `/permissions`, then pastes the original question or repair as a normal message. No path is selected or supplied. The limits are 240 seconds, four decisions, two edits and 5,120 MiB including the 4,096 MiB model allocation. The local exchange has a 150-second deadline. No test command, project code or shell is allowed. An attempted run is withheld and counted as a failure. Trusted may save only inside the generated temporary project.
- **Default** uses the reference peer with no presentation flags. **Layout** adds only `--action-layout` and runs tasks in reverse order. Its one-file examples intentionally exclude project chat, leaving operation-first grammar. If a layout failure is associated with an unproductive first lookup or a failure to locate a target, **Search** repeats all eight attempts with the layout and one extra first-turn example. This example is derived from a single code-style identifier in the user's text alone. It illustrates how to search project-wide. It neither reads the source nor supplies the answer. There is no subsequent example, forced action or output cleanup. The matched comparison for this intervention is Search against Layout. Different task order and machine load preclude a timing claim.
- Read success requires the exact answer bytes, a current citation covering the assignment and an unchanged project. Save success requires the exact edited project revision, exact patch and candidate, a matching backup, a completed project save and no unrelated changes. No contract is supplied. A successful Trusted save remains **partial and unverified**. No check execution or semantic verification is claimed.
- [The scripted preflight](scripted.jsonl) exercises the terminal, authorization, local socket, source inspection, revision controls and grading for every task. All eight passed. Its zero token counts are synthetic. Before freezing the protocol, the harness needed corrections to wait for the normal composer, finish after a change and handle an absent optional provider counter. Explicit focus queries also required a different file-selection path, so none is used here. Wrong paths were blocked in both access levels. No model was used in these setup checks.

## Reproduction

Replay requires only Python 3.11 or later and this source checkout. For new model captures use revision `c674b4c` with the pinned peer, before any later controller or presentation work. All paths below start at the repository root.

```sh
python3 -IB scripts/test_local_transfer.py
python3 -IB scripts/test_local_transfer_evidence.py
python3 -IB scripts/test_local_transfer_evidence.py --report
```

To run the fixed trials again, supply the pinned Linux executable, trusted Python environment, approved weights and an unused private temporary directory. A successful preflight is required. The commands use no real credentials. Each capture refuses to overwrite an existing file. Keep partial output if collection stops.

```sh
umask 077
export TMPDIR="$(mktemp -d)"
taskset -c 2,3 "$PYTHON" -IBu scripts/local_transfer.py --capture scripted --binary "$BH" --out "$TMPDIR/scripted.jsonl"
for arm in default layout
do
  taskset -c 2,3 "$PYTHON" -IBu scripts/local_transfer.py --capture "$arm" --binary "$BH" \
    --scripted "$TMPDIR/scripted.jsonl" --gguf "$GGUF" --out "$TMPDIR/$arm.jsonl"
done
```

Use the same capture with `--capture search` and a new output path only if the stated lookup condition is met. Task wall time is measured from submission to the restored editor, excluding peer launch, opening the UI, setting permissions and offline replay. The records keep those setup intervals separate. Missing usage remains unknown. The driver records the class of sampled actions, never raw model output.

## Pi compatibility boundary

The additional probe uses the same eight tasks, source bytes, checks of the delivered result, CPU affinity, 16,384-token context, 4,096-token maximum response, per-request and task deadlines, four decisions and two edits. It runs the pinned [Pi 1.12.0 distribution and Node runtime](../../../docs/CLI_LAB10.md) in a disposable Linux user, PID, filesystem and network namespace, with a synthetic home, no credentials and no host network. Only the generated read-only project or a private writable memory filesystem is visible as the workspace. Pi receives its own native tools and system prompt.

The local Messages adapter permits listing the workspace and reading a generated file. Repairs additionally allow an edit to a previously read file. No command or general path is admitted. The worker validates that the next model request contains a linked, successful tool result and that a read returned the entire file. It never supplies a target path to the model on its own. The adapter asks for the model’s answer and references separately and displays each supplied reference on a new line. Exact answers require the right bytes, a reference to the correct assignment line, a confirmed read and an unchanged project. A repair needs a confirmed read and edit of the right file, the exact resulting project and successful delivery through the CLI.

[Scripted](pi-scripted.jsonl) and [tokenizer-only](pi-tokenize.jsonl) controls passed all eight tasks. The latter measured 960–1,540 input tokens per scripted decision without generating a token. Pi runs in non-interactive print form, starts with no automatic path list and uses a different tool schema, adapter and citation format. Pi’s edit has no Bolt receipt, separate backup or private revision. Its timing includes starting the CLI. The original npm module tree was restaged as documented in the CLI lab. This comparison tests compatibility on one model. It cannot rank these products.

[Real CPU inference](pi-inference.jsonl) delivered zero qualifying answers or edits. The adapter rejected five first actions outside the allowlist, comprising two list requests, a read and two edits. The other three attempts delivered text without a confirmed source read or edit. One of them listed the directory first. Only action classes are retained, so the exact unsupported paths are unknown. All nine calls reported usage, totaling 10,289 input and 579 output tokens. The eight attempts took 475.860 seconds combined with a separate 13.824-second model setup. These failures describe this constrained adapter and the small model. No comparison of speed or general task quality is supported.

Use the staged Pi distribution, pinned Node path and interpreter described above to repeat the local boundary. The Linux namespace and package identity checks must succeed. There is no unsandboxed fallback.

```sh
python3 -IB scripts/test_local_pi_transfer.py
taskset -c 2,3 "$PYTHON" -IBu scripts/local_pi_transfer.py --capture scripted \
  --stage "$CLI_STAGE" --out "$TMPDIR/pi-scripted.jsonl"
taskset -c 2,3 "$PYTHON" -IBu scripts/local_pi_transfer.py --capture tokenize \
  --stage "$CLI_STAGE" --gguf "$GGUF" --scripted "$TMPDIR/pi-scripted.jsonl" --out "$TMPDIR/pi-tokenize.jsonl"
taskset -c 2,3 "$PYTHON" -IBu scripts/local_pi_transfer.py --capture inference \
  --stage "$CLI_STAGE" --gguf "$GGUF" --scripted "$TMPDIR/pi-scripted.jsonl" \
  --tokens "$TMPDIR/pi-tokenize.jsonl" --out "$TMPDIR/pi-inference.jsonl"
```
