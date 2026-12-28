# Claude Code on eight generated project tasks

This is an offline compatibility experiment with one small CPU model and a constrained Messages adapter. It cannot rank products, hosted models, cost or speed. The [Pi experiment](../../../evidence/development/local-transfer/README.md) supplies the four three-file projects, eight prompts, order, CPU protocol and exact grading rules.

The [CLI lab](../../../docs/CLI_LAB10.md) pins Claude Code 2.1.358, bubblewrap and the Linux runtime. Each attempt starts a fresh print session in isolated user, PID, mount and network namespaces with a synthetic home, cleared environment and private loopback provider. Its API key is the literal fixture marker. Questions see a read-only generated project. Repairs see a disposable 1 MiB memory filesystem. There is no shell, host checkout, external service, session persistence or execution of generated code.

Three initial scripted setup attempts stopped before the first action because this client's `--bare` mode omitted Glob even when explicitly selected. Normal print mode in the same empty namespace exposed the required tools and passed the witness question and repair. Both `--tools` and `--allowedTools` select only the approved tools. An optional native `DeferredToolPlaceholder` marker stays visible to the model and cannot be called.

The adapter preserves the client's system instructions, conversation, tool descriptions, schemas and any tool choice or thinking settings. It requests one JSON action per decision. Glob can list only the whole project with `*`. Read can return only an entire generated file. Edit can replace one unique literal in a file confirmed by a prior Read, with `replace_all=false`. Each call must reappear with its arguments, linked successful result and matching project bytes. A successful answer requires the exact unquoted value, one correct assignment-line citation, a confirmed target read and an unchanged project. A successful repair requires a confirmed target read and edit, the exact resulting project and successful delivery through Claude Code. A repair has no independent test run or Bolt receipt.

## Reproduce from the repository root

Use Python 3.11+ for the synthetic tests and offline replay. New captures require the prepared Linux x86-64 lab, working user namespaces, `/dev/shm` and the private staged executable in `$WORK/clis10/claude`. Set `PYTHON` to the trusted CPU environment and `GGUF` to the pinned Qwen2.5-Coder-1.5B-Instruct Q4_K_M weights. Nothing is downloaded.

```sh
lab=experiments/local/claude-transfer
taskset -c 4 nice -n 10 python3 -ISB -m unittest discover -s "$lab" -v
taskset -c 4 nice -n 10 python3 -IB "$lab/claude_transfer.py" --smoke --stage "$WORK/clis10"

umask 077
out=$(mktemp -d "$WORK/claude-transfer.XXXXXXXX")
taskset -c 2,3 "$PYTHON" -IBu "$lab/claude_transfer.py" --capture scripted \
  --stage "$WORK/clis10" --out "$out/scripted.jsonl"
taskset -c 2,3 "$PYTHON" -IBu "$lab/claude_transfer.py" --capture tokenize \
  --stage "$WORK/clis10" --gguf "$GGUF" --scripted "$out/scripted.jsonl" --out "$out/tokenize.jsonl"
taskset -c 2,3 "$PYTHON" -IBu "$lab/claude_transfer.py" --capture inference \
  --stage "$WORK/clis10" --gguf "$GGUF" --scripted "$out/scripted.jsonl" \
  --tokens "$out/tokenize.jsonl" --out "$out/inference.jsonl"
python3 -ISB "$lab/claude_transfer.py" --audit "$out/inference.jsonl"
```

The optional smoke exercises one scripted question and repair and writes no evidence. Scripted and tokenizer-only captures must both pass all eight cases before inference. Neither generates model output. The tokenizer counts the scripted prompts using a vocabulary-only runtime. Inference uses llama-cpp-python 0.3.19 CPU, two threads, 512-token batches, temperature zero, no prefix reuse, a 16,384-token context and at most 4,096 output tokens. This checkout pins the current `8de03fc7…` CPU peer. The archived Pi trial used `96046dc5…`. The limits are 150 seconds per request, 240 seconds per task, four decisions, two edits and 4 GiB address space per process.

Keep all attempts, including incomplete files. Replay checks the `bolt.claude-transfer10/1` source identities, ordered rows, tool evidence, grades, token accounting and digest without launching a client or loading weights. The records retain hashes and operation classes in place of prompts, client output or generated code. Missing usage stays unknown. The digest detects changes and does not authenticate the producer.
