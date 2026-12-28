# Eight local CPU tasks with Bolt alpha.10 and Pi

These adapters rerun the [four three-file projects](../../../evidence/development/local-transfer/README.md) in their original order. Each has one exact cited question and one single-value repair. They use the original prompts, budgets and graders. Every project is synthetic and disposable. Historical captures keep their own identities and cannot serve as preflights here.

The Linux x86-64 Bolt executable has SHA-256 `486de4243c45810ce29954e9798472a3587e0a36422ce394c6a37d27fae2ff10`. Its receipt must name checker `a1b52fa15dade44bd835ecf903f2982a092df13eb0e0f59ab2605baa1143821d`. [The shared pins](transfer_pins.py) identify the reference peer, model and task bytes. Pi 1.12.0 uses the [frozen CLI stage](../../../docs/CLI_LAB10.md), Node and Linux sandbox. There is no download, login, external endpoint or paid call.

* **Bolt default** uses ordinary project chat and the reference peer without presentation flags.
* **Bolt guided** adds `--help-level guided` to chat and `--operation-first --guide-actions` to the inference peer. The release can supply an initial inspected line. This changes both the opening evidence and the grammar. The adapter adds no path, answer or edit to the controller's prompt. The scripted control checks the opening and uses fixed actions with no decoder.
* **Pi** uses the original isolated Messages worker and the unmodified CLI in print mode. The network namespace permits the worker's private loopback endpoint. It exposes listing and reading in the generated workspace, plus editing a previously read file on repair tasks. The tokenizer control measures the scripted prompts with a vocabulary-only model and generates no tokens. Bolt's PTY fixture uses its own synthetic identity and zero usage. It has no tokenizer mode.

Inference uses Qwen2.5-Coder-1.5B-Instruct Q4_K_M, llama-cpp-python 0.3.19 CPU, two threads, CPUs 2 and 3, temperature zero, a 16,384-token context, at most 4,096 generated tokens per decision and no prefix reuse. Limits are four decisions, two edits, 150 seconds per request and 240 seconds per task. Both clients withhold commands. The Pi CLI runs in a fresh bubblewrap namespace per task. Bolt starts a fresh private socket peer and a fresh PTY per task. A Bolt save must match the whole expected project, patch, candidate and backup and remains partial and unverified. Pi requires a confirmed target read and edit, the exact project and successful CLI delivery. These exposed tasks, different tools and different timing boundaries cannot establish a general ranking.

## Capture from the repository root

Use a trusted local interpreter in `PYTHON`, the approved executable in `BH`, the approved weights in `GGUF` and the directory containing `pi/` in `CLI_STAGE`. Choose an unused private directory in `OUT`. Run sequentially. Retain incomplete files if a trial stops. New captures refuse to overwrite an existing file.

```sh
set -eu
umask 077
lab=experiments/local/bolt-pi-transfer
mkdir -m 700 "$OUT"
TMPDIR="$(mktemp -d /tmp/bolt-transfer.XXXXXXXX)"
export TMPDIR
for arm in default guided
do
  taskset -c 2,3 "$PYTHON" -IBu "$lab/bolt.py" "$arm" --binary "$BH" \
    --capture "$OUT/bolt-$arm-scripted.jsonl"
done
taskset -c 2,3 "$PYTHON" -IBu "$lab/pi.py" --stage "$CLI_STAGE" \
  --capture scripted --out "$OUT/pi-scripted.jsonl"
taskset -c 2,3 "$PYTHON" -IBu "$lab/pi.py" --stage "$CLI_STAGE" --gguf "$GGUF" \
  --capture tokenize --scripted "$OUT/pi-scripted.jsonl" --out "$OUT/pi-tokenize.jsonl"

for arm in default guided
do
  taskset -c 2,3 "$PYTHON" -IBu "$lab/bolt.py" "$arm" --binary "$BH" --gguf "$GGUF" \
    --scripted "$OUT/bolt-$arm-scripted.jsonl" --capture "$OUT/bolt-$arm.jsonl"
done
taskset -c 2,3 "$PYTHON" -IBu "$lab/pi.py" --stage "$CLI_STAGE" --gguf "$GGUF" \
  --capture inference --scripted "$OUT/pi-scripted.jsonl" --tokens "$OUT/pi-tokenize.jsonl" \
  --out "$OUT/pi-inference.jsonl"
rmdir "$TMPDIR"
unset TMPDIR
```

## Offline replay

Python 3.11+ and this checkout suffice. The unit tests prevent subprocess and PTY launches. The new schemas are `bolt.alpha10-transfer/1` and `bolt.pi-transfer10/1`. Each capture records its own driver identity and digest. A digest can detect corruption but cannot attest authorship.

```sh
lab=experiments/local/bolt-pi-transfer
python3 -ISB -m unittest discover -s "$lab" -v
for arm in default guided
do
  python3 -ISB "$lab/bolt.py" "$arm" --audit "$OUT/bolt-$arm-scripted.jsonl"
  python3 -ISB "$lab/bolt.py" "$arm" --audit "$OUT/bolt-$arm.jsonl"
done
for form in scripted tokenize inference
do
  python3 -ISB "$lab/pi.py" --audit "$OUT/pi-$form.jsonl"
done
```

Bolt records the task under `observation`, with peer startup and whole-attempt time alongside it. Pi records CLI wall time and elapsed attempt time in each task and model setup in the header. Count every attempt. Keep missing token reports unknown. A proposed action or private candidate alone earns no credit.
