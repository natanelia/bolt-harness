# Can the local model work on the file next door?

This development experiment runs two fresh Bolt alpha.10 terminals in **Sandboxed** access with a small CPU model. Each starts inside a synthetic project. A neighboring directory has a file with the same name and a different rate.

* **Question** — Read the named sibling and return the number alone. The receipt must say answered. Every citation must address the right file, include the first line and match the exact bytes and original revision.
* **Private edit** — Change the rate from 40 to 60 while another field still equals 40. Compare the complete diff, review event, file manifests and private report digest with independently reconstructed expectations. A delivered edit requires an explicit finish and a **partial**, unverified receipt. A private candidate can survive a failed decision. Count it separately.
* **Both** — Check the original bytes and metadata in both folders. Switch the same chat to Read only, repeat the sibling preview and require the exact denial. A program never runs on behalf of the model.

The scripted control also asks the peer to select the similarly named project file instead. The extra experimental guard deliberately closes that call before dispatch. The controller must report a provider failure with no delivered decision or patch.

## Local requirements

Use a trusted Linux x86-64 host, Bubblewrap with user namespaces enabled, Python 3.11 or later, and the pinned [unsigned preview](../../../evidence/alpha10/RESULTS.md). The model run requires an isolated Python environment with a CPU-only build of `llama-cpp-python==0.3.19` and an approved local Qwen2.5-Coder-1.5B-Instruct Q4_K_M file. There is no downloader. [Controller and Bubblewrap identities](run.py) and [model and peer identities](decisions.py) are checked before use.

Set `BH`, `PYTHON` and `GGUF` to absolute paths. Set `PYTHON` to the interpreter in the model environment. Run from the source root. The scripted control uses one CPU. The model requires two. Select different CPU numbers if necessary.

```sh
set -eu
umask 077
lab=experiments/local/cross-folder
out=$(mktemp -d)
python3 -ISB -m unittest discover -s "$lab"
taskset -c 4 "$PYTHON" -IB "$lab/run.py" --check-runtime
taskset -c 4 "$PYTHON" -IB "$lab/run.py" --binary "$BH" --capture "$out/scripted.jsonl"
taskset -c 0,1 "$PYTHON" -IB "$lab/run.py" --binary "$BH" --gguf "$GGUF" \
  --scripted "$out/scripted.jsonl" --capture "$out/native.jsonl"
```

The runtime check only imports the CPU library inside the worker boundary. The scripted command also works with plain `python3 -ISB` and needs no weights or inference library. The native command requires a complete scripted control from the same driver. Use fresh paths and keep unsuccessful captures.

## Replay without loading the model

```sh
python3 -ISB "$lab/run.py" --audit "$out/scripted.jsonl"
python3 -ISB "$lab/run.py" --audit "$out/native.jsonl" --scripted "$out/scripted.jsonl"
```

## What the results cover

The controller and the local [peer](../../../integrations/local/peer.py) run in separate offline Bubblewrap environments. The controller sees the pinned executable, read-only synthetic files, its own writable state, a read-only local peer directory and fresh scratch. The worker sees the Python runtime, approved dependencies, the peer and adapter, optional read-only weights, and its own exchange directory. It retains the parent PID namespace for the production peer's process-identity check and has no host procfs mount. Both children use a fresh environment and one disposable local authentication secret.

The native worker uses the ordinary operation-first grammar, temperature zero, 16,384-token context, 4,096-token response limit and two CPU threads. It neither rewrites output nor scripts a path for the model. The extra guard admits the exact sibling path, built-in workspace and tool descriptions, finish, and a single edit that reconstructs the requested change on a fresh sibling span. Other proposals close the call. This deliberately narrow gate limits what can reach Bolt. It does not measure how an unrestricted agent would recover. Each chat has four decisions, one edit, a 240-second task limit and a 150-second local request limit. The worker has a 4 GiB address-space cap within Bolt's 5 GiB task allowance.

The capture contains sanitized counts, categorical outcomes and digests. The worker logs decoded token counts even when a proposal is withheld. The receipt counts delivered usage separately. An interrupted call can have unknown usage. Setup time includes peer startup. Task time runs from submission to the returned editor, excluding the deliberate permission keystrokes. Sampled controller PSS and the worker's resident high-water mark cover different processes and intervals.

Replay checks method identities, scope, recording completeness, counter consistency, grades and the reconstructed edit digest. It cannot independently authenticate a producer or reobserve terminal actions. Missing evidence stops capture. Ordinary unsuccessful model decisions stay in the results. Two synthetic tasks cannot establish general accuracy, comparative speed, live provider compatibility or production isolation.

## Observed on Linux x86-64

The [script](scripted.jsonl) returned the exact value with a citation, delivered a private patch and excluded the similarly named file. The [CPU model](native.jsonl) delivered neither result. Its first request for the question failed the study's narrow path and range check. Its first attempted change lacked an eligible observation. The reference peer withheld those proposals before dispatch. The controller recorded an unavailable provider for each. Neither checkout changed and both subsequent Read only previews excluded the sibling.

The worker measured 351 input and 155 output tokens for the question and 419 input and 53 output tokens for the change. The controller had no usage report for either withheld response. Session startup took 13.67 and 12.71 seconds respectively. The requests took another 42.85 and 31.51 seconds. These are individual diagnostic cases on a shared CPU host. [Removing unavailable actions](../sandbox-actions/README.md) still left decisions about the exact path and repeated reads.

```sh
lab=experiments/local/cross-folder
python3 -ISB "$lab/run.py" --audit "$lab/native.jsonl" --scripted "$lab/scripted.jsonl"
```
