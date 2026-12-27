# Can a small CPU model work in ordinary project chat?

Development protocol, 27 December 2026. The [earlier layout experiment](../local-layout/README.md) found a correctly cited Python answer with the wrong value. The new project keeps that question, assignment and repair, and adds two other files, including a distractor. The other three exercises are fresh Python, TypeScript and JavaScript examples. Each project has three files and each question asks for an exact value with a citation. Each repair asks to change one value while preserving every other byte. All are synthetic. No account or remote provider is involved.

## Fixed before inference

- The controller is a copy of the Linux x86-64 development build from the deferred-scan work. SHA-256 `ce812a1b48d9c67b1f7f3c79cd2a31012403bf8790f66b430e711096e73c6510`. The interpreter runs llama-cpp-python 0.3.19 CPU with Qwen2.5-Coder-1.5B-Instruct Q4_K_M, temperature zero, two threads, 512-token batches and no prefix reuse. CPU affinity is 2 and 3. Model, peer and script hashes are in each archive. No downloads occur.
- Each arm starts a separate peer. Each attempt opens a fresh 90×24 PTY and a new project, home, task store and ordinary `bh chat` process. The driver picks Read only or Trusted through `/permissions`, then pastes the original question or repair as a normal message. No path is selected or supplied. The limits are 240 seconds, four decisions, two edits and 5,120 MiB including the 4,096 MiB model allocation. The local exchange has a 150-second deadline. No test command, project code or shell is allowed. An attempted run is withheld and counted as a failure. Trusted may save only inside the generated temporary project.
- **Default** uses the reference peer with no presentation flags. **Layout** adds only `--action-layout` and runs tasks in reverse order. Its one-file examples intentionally exclude project chat, leaving operation-first grammar. If a layout failure is associated with an unproductive first lookup or a failure to locate a target, **Search** repeats all eight attempts with the layout and one extra first-turn example. This example is derived from a single code-style identifier in the user's text alone. It illustrates how to search project-wide. It neither reads the source nor supplies the answer. There is no subsequent example, forced action or output cleanup. The matched comparison for this intervention is Search against Layout. Different task order and machine load preclude a timing claim.
- Read success requires the exact answer bytes, a current citation covering the assignment and an unchanged project. Save success requires the exact edited project revision, exact patch and candidate, a matching backup, a completed project save and no unrelated changes. No contract is supplied. A successful Trusted save remains **partial and unverified**. No check execution or semantic verification is claimed.
- [The scripted preflight](scripted.jsonl) exercises the terminal, authorization, local socket, source inspection, revision controls and grading for every task. All eight passed. Its zero token counts are synthetic. Before freezing the protocol, the harness needed corrections to wait for the normal composer, finish after a change and handle an absent optional provider counter. Explicit focus queries also required a different file-selection path, so none is used here. Wrong paths were blocked in both access levels. No model was used in these setup checks.

## Reproduction

Replay requires only Python 3.11 or later and this source checkout. All paths below start at the repository root.

```sh
python3 -IB scripts/test_local_transfer.py
python3 -IB scripts/local_transfer.py --audit evidence/development/local-transfer/scripted.jsonl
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
