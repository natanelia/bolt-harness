# Eight fresh Sandboxed coding tasks

This offline exercise measures whether a local model can answer four cited questions and finish four private edits in sibling folders. Each new Bolt alpha.10 chat starts in a synthetic project with a conflicting file of the same name. The only named source in each request is an eligible Python, TypeScript or JavaScript file next door. Keep the cases sealed from the presentation author until the implementation and its SHA-256 are fixed.

The checked-in [scripted recording](scripted.jsonl) exercises the real Linux controller with prewritten decisions. All eight positive controls and six failure controls passed. No inference ran. These results establish that the tasks are reachable and the grader distinguishes the tested failures. They do not estimate model accuracy.

## Replay and test without a model

From the repository root, use Python 3.11 or later. Change CPU numbers if necessary. Replay only reads the recording and source files.

```sh
set -eu
lab=experiments/local/fresh-sandbox
taskset -c 4 python3 -ISB -m unittest discover -s "$lab"
taskset -c 4 python3 -ISB "$lab/run.py" --audit "$lab/scripted.jsonl"
```

## Reproduce the scripted chats

Capture requires Linux x86-64, user namespaces, the pinned Bubblewrap and the pinned [unsigned alpha.10 release](../../../evidence/alpha10/RESULTS.md). Set `BH` to the local executable. The driver checks the executable, checker identity and peer. It has no downloader or online route.

```sh
umask 077
out=$(mktemp -d)
taskset -c 4 python3 -IB "$lab/run.py" --binary "$BH" --capture "$out/scripted.jsonl"
```

The extra controls cover a near-match path, a forbidden command, a wrong answer with a correct citation, insufficient evidence for a correct answer, a wrong private patch and a lost final reply after a correct private edit. Each trial checks both original files and their metadata. After each task the same terminal switches to **Read only** and a sibling preview must return the precise denial.

## Compare a pinned grammar with the ordinary peer

Set `PYTHON` to an isolated local Python environment with CPU-only `llama-cpp-python==0.3.19`. Set `GGUF` to the approved local Qwen2.5-Coder-1.5B-Instruct Q4_K_M file. [Worker pins](worker.py) cover the model and peer. The optional intervention is a single reviewed standard-library Python file at the absolute path `ADAPTER`, exposing `install(peer)`. Supply its previously approved lowercase SHA-256 as `SHA256`. It is executable code and must be trusted. Pinning identifies the reviewed version.

Reuse the checked-in scripted control or substitute the newly recorded control in **both** commands. Use fresh output paths. Keep incomplete captures.

```sh
set -eu
umask 077
lab=experiments/local/fresh-sandbox
out=$(mktemp -d)
taskset -c 4 "$PYTHON" -IB "$lab/run.py" --check-runtime
taskset -c 0,1 "$PYTHON" -IB "$lab/run.py" --binary "$BH" --gguf "$GGUF" \
  --scripted "$lab/scripted.jsonl" --adapter "$ADAPTER" --sha256 "$SHA256" \
  --capture "$out/paired.jsonl"
python3 -ISB "$lab/run.py" --audit "$out/paired.jsonl" \
  --scripted "$lab/scripted.jsonl" --sha256 "$SHA256"
```

The runtime check only imports the CPU library. Omitting both adapter arguments during native capture selects one ordinary run per case. Omit the SHA-256 during replay of such a run. A paired recording requires the exact scripted file and the reviewed digest for replay. Replay never imports presentation code.

## Method and scoring

* Each pair uses two new raw PTYs, journals, peer processes and model instances. A fixed random seed shuffles task order and balances which arm starts within each task type. Cold means fresh application state. The OS file cache may stay warm.
* Both arms use ordinary Sandboxed chat with default help, `/ask` for questions and plain requests for edits. Each gets four decisions, one edit, 240 seconds and the release's 150-second local request limit. Both use operation-first grammar, temperature zero, two CPU threads, a 512-token batch, a 16,384-token context and a 4,096-token response cap. No guided actions, prefix reuse or injected hints.
* The opening prompt and grammar fingerprints must match preflight. The worker observes the actual decoder request and reply. Only the candidate grammar may change. The prompt, sampling arguments, raw action and counts must agree. Extra decoding calls fail the experiment. The grammar must retain a finish or discovery branch.
* The same capability filter admits a single-path range read or literal search on the named relative or absolute sibling path, workspace or tools discovery, finish, and a single old/new replacement against a current editable sibling span. A read starting at line 1 with end 0 gets up to 100 lines. Bolt validates ranges and replacements. The filter withholds other proposals, including commands, before dispatch. It never consults expected results. A withheld request can end the trial early.
* The question score requires an answered receipt, the requested bare value after trimming outer whitespace, and citations covering all required lines. Every citation must match the full path, original revision, byte interval, start line, sandbox flag and content digest of a relevant complete-line span.
* An edit needs the exact expected private file, unified diff, manifests, review digest and an explicit finish with a nonempty answer and **partial** receipt. This means private and unverified. A correct patch surviving an interruption counts as an exact patch only. No export, host write, guest program or paid request is allowed.
* A paired gain means only the candidate delivered the task. A loss means only the ordinary arm delivered it. Count failures in the denominator. Decoder usage includes observed completions withheld by the filter. Controller usage covers reported replies. The recording distinguishes missing usage from zero and reports observed totals alongside coverage. Task time covers submission to the returned editor. Startup covers peer launch separately.

The controller and worker have separate Bubblewrap network namespaces and fresh environments. The controller sees the pinned binary, read-only synthetic sources, writable task state and a read-only peer directory. The worker has a 4 GiB address-space cap inside the controller's 5 GiB task allowance. It sees the runtime, unmodified peer, worker, narrow task contract, its own exchange area and any approved model or presentation. A native worker gets no answer key or fixture mount. It retains the parent PID namespace for the local process-identity check without mounting host procfs. Each trial uses a disposable local authentication secret.

The recording retains counts, status, timing, task identifiers and digest evidence. It omits raw replies, prompts, patches, credentials and terminal bytes. The capture checks actual review and receipt consistency. Replay reconstructs the expected correct bytes and grades the saved fingerprints. It cannot authenticate the producer, reconstruct arbitrary incorrect patches or reobserve terminal actions. Eight synthetic tasks give a small paired comparison with limited evidence about general performance.

## Result with the named-file decoder

On the full eight tasks, the ordinary local model delivered zero correct results and [narrowing its choices](../named-file/README.md) delivered three. Two were answers with the right source lines. The other changed the right refresh interval while keeping the other export intact. A second exact draft never closed. The stock comparison draft was wrong. One worker exited early. This rules out promoting the candidate.

| Observation | Ordinary | Named file |
| --- | ---: | ---: |
| Exact cited answers | 0/4 | 2/4 |
| Completed exact private edits | 0/4 | 1/4 |
| Controller receipts retained | 8/8 | 7/8 |
| Originals unchanged and downgrade checked | 8/8 | 7/8 |
| Decoder usage available on retained attempts | 7/8 | 16/17 |
| Observed input / output tokens | 2,668 / 805 | 7,417 / 583 |
| Setup + task seconds observed | 411.00 | 544.31 |
| Peak sampled controller PSS | 5,600 KiB | 5,904 KiB |
| Largest observed peer RSS | 2,392,428 KiB | 2,408,188 KiB |

The model used two CPU threads on a shared machine. The worker withheld seven ordinary responses for wrong scope or invalid edits. The application could not report tokens on withheld calls. Model observations can supply partial token counts. The table excludes unavailable counters. No billed requests were made, no time or token ratio is justified, and an incomplete draft cannot receive delivery credit.

**Recording interruption.** The worker on attempt 14 (case 07, named file) exited before the driver recorded its receipt. The exact reason is unknown. The [first thirteen](blind-sandbox.jsonl) remain in their original order. The [tail](blind-tail.jsonl) records the loss and the two remaining attempts. Its [driver](tail_fresh.py.txt) verified the exact prefix, schedule, controls and model and ran only numbers 15 and 16. The [interruption audit](interrupted.py) checks both pinned files and grades each complete receipt under the original rules. The lost attempt counts against delivery and has unknown project state, downgrade, time and token use. Never treat it as evidence of a pass. These projects are now exposed.

```sh
lab=experiments/local/fresh-sandbox
python3 -ISB "$lab/interrupted.py"
python3 -ISB -m unittest discover -s "$lab"
```
