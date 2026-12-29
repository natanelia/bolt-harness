# Local model peer

NymCode can use a separately started model process on a private Unix socket. The reference peer requires Python 3.11 or later. The deterministic exercise uses only the standard library. Inference additionally needs a trusted local installation of `llama-cpp-python` supporting JSON schemas and an already available GGUF chat model. Neither is downloaded by NymCode. The checked fixture is independent of model quality.

**On Linux x86-64, you can build the [NymCode Local launcher](native/README.md) alongside the terminal.** Give it your model and Python paths once. It can then open a conversation without starting Python or scanning the weights until the first authorized inference request. [Build or verify the companion](native/README.md) · [Earlier startup measurements](../../evidence/development/local-open/README.md)

## First request with nymcode-local 0.3

The Linux CPU launcher verifies all the bytes of your selected model once per activation. A saved profile identifies the expected file. Keep the trusted file unchanged while using it. Verification reads through the pinned descriptor, checks for cancellation between bounded reads and rechecks the identity after native loading. Loading and the first generated reply still take time.

Press Ctrl+C to cancel a request. If the connection closes during verification, the next message starts a new check from the beginning. No request is resent automatically. A changed file, a broken runtime or uncertain cleanup stops further loading in that peer. Correct the problem before restarting. Earlier 0.2 downloads have a different startup path. [Linux measurements](../../experiments/local/activation/README.md)

## Start a local chat on Linux

From your project, point the [launcher](chat.py) at trusted, absolute paths for the NymCode executable and an installed GGUF. Use a Python 3.11+ environment with the CPU build of `llama-cpp-python==0.3.19`. The launcher ships in this source tree. Starting Python this way uses the same model peer as the native launcher. The [native launcher](native/README.md) defers Python startup and supervises the worker separately.

```sh
python3 -IB /trusted/nymcode/integrations/local/chat.py /trusted/bin/nymcode --gguf /models/coder.gguf
```

Choose `/permissions` at the NymCode prompt. Start with **Read only**. To compare two checkouts and draft a change without saving either, choose **Sandboxed**. Ask your question in plain language. Use `/exit` when done. Running scripts still requires the [offline guest](../../docs/RUNNER.md).

**What starts.** The launcher creates an owner-only local socket and a random per-chat key, then replaces itself with the Rust app. One lightweight Python peer waits for requests. It accepts only this controller process. Local browsing and permission changes need no loaded weights. The peer loads the CPU runtime on its first authenticated inference. There is no fallback to a cloud service. On chat exit a Linux process descriptor wakes the peer to remove its temporary profile and socket. An ongoing native operation can delay cleanup. Killing the peer itself or losing power can leave a private directory. The controller's history follows normal [retention](../../docs/RETENTION.md).

**What survives.** The key, endpoint and any model cache belong to this one session. A new launch needs a new trust decision. Change permissions inside the same chat to keep the endpoint. Use the manual peer below for a separately managed process. A local model is trusted native code with your OS rights. Sandboxed permission restricts NymCode's tools. It cannot make an untrusted Python environment, native library or model file safe.

| Option | Effect |
| --- | --- |
| `--sha256 HEX` | Require the trusted 64-character lowercase digest of your chosen model. Setup reads the file to establish its identity. The worker checks it again before loading. |
| `--memory-mib N` | Set the peer's address-space limit. Default 4,096 MiB. The controller allows a further 1,024 MiB for its work and any guest. Leave actual host headroom. |
| `--threads N` | CPU workers from 1 to 16, default 2. |
| `--reuse-prefix` | Opt into the [short-lived cache](#reuse-one-local-prompt-prefix) on compatible models. |
| `--guided` | Request guided chat and the local action grammar for smaller models. [Results vary](../../evidence/alpha10/transfer/README.md). |

To exercise setup without a GGUF, run `python3 -IB scripts/check_local_chat.py /absolute/path/to/nymcode --fixture` from the source repository. This creates disposable synthetic projects and drives the real terminal. It checks an answer, citation, permission changes and cleanup after normal exit and a killed controller. The fixture supplies scripted actions. Keep it away from personal projects.

## Offline exercise

From the NymCode repository, with a built binary, run `python3 scripts/check_local.py /absolute/path/to/nymcode`. This creates a temporary owner-only directory and fresh credential, drives a deterministic investigation and repair, and tests cancellation, wrong model identity, corrupt replies, missing credentials and replay. It makes no Internet requests.

## Model deployment

Start the peer **outside the untrusted project**. Use a trusted interpreter and a trusted copy of `serve.py`. Give the peer and NymCode the same random 32-byte secret encoded as lowercase hexadecimal in `NYMCODE_LOCAL_SECRET`. Do not pass the value on the command line. Use a new key and a new private directory each time. The following Bash example uses one trusted shell.

```bash
export NYMCODE_LOCAL_SECRET="$(python3 -I -c 'import secrets; print(secrets.token_hex(32))')"
private="$(mktemp -d)"
python3 -I /trusted/nymcode/integrations/local/serve.py "$private/peer" \
  --gguf /trusted/models/coder.gguf --threads 2 --memory-mib 8192 &
peer_pid=$!
```

When the profile path appears, check the selected model and keep the directory private. From the chosen checkout in the same shell, run the handshake and then the task.

```bash
nymcode doctor --live --probe-local "$private/peer/profile.json"
nymcode ask "Where is rounding handled?" --read src/pricing.py \
  --provider local --local-profile "$private/peer/profile.json" --memory-mib 9216
kill "$peer_pid"
unset NYMCODE_LOCAL_SECRET
```

The handshake authenticates the model peer without transmitting a prompt. NymCode does not attest the weights or sandbox the model server. Only select a peer you trust to receive the goal, approved excerpts, paths and check summaries. Restrict its account, networking and storage externally. Avoid starting shells, build scripts or unrelated processes with the peer secret in their environment.

## Contract and limits

The profile pins a socket, model SHA-256 and memory allowance. The receipt binds a private endpoint identity and labels the deterministic fixture. A restarted peer or new key requires a new task. NymCode checks the owning user, private directory and socket permissions, verifies the peer's authenticated response to a fresh challenge before disclosing a prompt, and authenticates length-bounded request and response frames. The client must prove possession of the session secret before the peer dispatches inference. Each connection serves one request.

Requests have a 128 KiB wire limit, a 64 KiB prompt cap and a 4,096-token generation ceiling. The reference peer uses a 16,384-token model context. Responses have a 64 KiB wire limit. Invalid or incomplete responses cannot trigger tools. The process is explicitly managed by the operator. NymCode closes the socket when cancelled. The reference backend checks the connection before and after evaluation batches, including individual token steps. An in-progress native batch can continue until it returns. Other implementations can continue until their own limit. Every decision uses a fresh authenticated connection. The default resets the model before each decision. No client-side retry or paid fallback occurs.

The reference peer passes `--threads` to both prompt processing and token generation. It sets the OpenMP count before importing the runtime and requests one OpenBLAS thread. These are library settings. Apply independent OS limits when a hard ceiling is required. The peer accepts only a complete, single JSON action and rejects duplicate keys before encoding a response.

An optional `--operation-first` presentation orders the `op` field before its arguments in the llama.cpp response grammar. The prompt, available actions, required fields and controller validation are the same. This affects which tokens the model chooses first. To compare the grammars without a model or socket, run `"$PYTHON" -I scripts/check_peer_grammar.py "$NYMCODE"` with the interpreter that has the binding installed.

**Experimental one-file examples.** Add `--action-layout` when starting a GGUF peer with a CPU build of `llama-cpp-python==0.3.19`. It includes `--operation-first`. A simple one-file investigation or repair can also receive one JSON example for a read, a cited answer or an edit. The peer can repeat the current goal and show the permitted path, revision or span. The model supplies the answer or replacement. The peer changes the grammar’s field order and can add up to 1,024 bytes, subject to the 64 KiB prompt limit. All input tokens count, including examples. The model still submits a complete action to NymCode’s normal permission and verification checks.

The example is off by default. It is a peer setting independent of the controller’s `--help-level`. Chat, explicit access grants, continued conversations, multiple files, omissions, controller hints, stale or ambiguous observations and unsupported states keep the operation-first grammar without an example. Start a new peer with a fresh directory and key to change these options. Select its profile explicitly. The wire profile and receipts do not attest these flags, so record the peer launch options separately when comparing runs. The [small CPU pilot](../../evidence/development/local-layout/README.md) includes misses in the control arm and a probe that asks for an exact quoted literal. It establishes no default for other tasks or models.

Use `--batch-tokens N` with `--gguf` to set the maximum number of prompt tokens per native evaluation (1–512, default 512). This limits both the logical and physical batch. The peer checks for a client disconnect between batches. A smaller batch can shorten that delay and reduce scratch memory, but may slow down a complete request. It cannot interrupt a running native call. Model output can also change with numerical differences. This peer-side setting leaves the model context and generation limit unchanged. Record it alongside the model and thread count when comparing runs.

With a CPU build of `llama-cpp-python==0.3.19`, add `--interrupt-eval` to the GGUF peer command to try cancellation inside an evaluation. This version-specific option installs a native callback. After a native abort, the peer waits for the backend, clears its model memory and resets token state before serving another request. It exits on reset failure. Start a new peer if that happens. The default uses only batch boundaries. [Three Linux interruptions and a follow-up repair](../../evidence/development/local/README.md#interrupted-native-inference) illustrate the difference. Other devices and versions require their own checks.

## Limit decoding to useful actions

On a CPU-only GGUF peer using `llama-cpp-python==0.3.19`, `--guide-actions` is an experiment for ordinary Read only and Trusted project chats. Choose at most one of `--guide-actions` and `--action-layout`. The trial used `--operation-first --guide-actions`. Both options are off by default.

The peer restricts the output grammar for each decision. It can offer a literal search or one source read, a path lookup when the file list is partial, a cited answer, and a targeted edit only with a current editable span and project edit rights. It can request the required checks when available. It omits compound reads, optional tools and unrelated commands from that grammar. If the current task does not fit, including Full access, add-ons or a continuation, the normal schema remains available.

No instruction or token is added to the incoming prompt. The controller still validates permission, source freshness, edit bounds and check results for every action. A syntactically valid answer can still be wrong. See [the eight-task comparison](../../evidence/development/decoder/README.md) for the observed failures. This experiment does not establish a preferred setting.

## Reuse one local prompt prefix

On Linux, add `--reuse-prefix` to the GGUF command to reuse work across nearby decisions in one chat. It needs a CPU build of `llama-cpp-python==0.3.19` and a decoder model with full KV history. The fixture, GPU builds, sliding-window, recurrent, hybrid and encoder models are unsupported. macOS and other platforms lack the validated process identity and expiry checks for this option. Unsupported combinations fail explicitly. With the flag omitted, the profile and responses contain no cache fields.

The peer advertises `"reuse_prefix": true` in `bolt.local/1`. Each authenticated request must include a top-level `cache_scope` with 32 lowercase hexadecimal characters. NymCode generates a random value for the conversation. This value stays outside the model prompt, output and logs. Reuse still requires the same authenticated client process, serving process, profile, model, presentation settings and ordered response schema. Moving between an example and the operation-first fallback starts cold. Existing approvals and the controller’s checks apply to every decision.

Only one prompt remains eligible in the running peer. A new scope or client starts cold and replaces the previous slot. The peer removes generated tokens after each decision and clears the KV state after 30 seconds idle, an interrupted exchange, a failed handshake or an invalid result. A live probe that disconnects after authentication also discards the slot. No prefix is written to disk by the peer. Clearing the KV state cannot guarantee erasure of every copy in the runtime or OS.

`input_tokens` includes the whole tokenized prompt. `cached_input_tokens` counts the subset actually skipped during prompt evaluation, including zero on a cold request. The peer cross-checks the first evaluation against the native sequence positions and reported prompt count. Inconsistent measurements invalidate the result. The decoder evaluates at least the last prompt token even on an exact repeat. Reuse can change numerical results and does not establish a billing discount or an end-to-end speedup. Run `python3 -EsB -m unittest discover -s scripts -p 'test_peer*.py'` to check the protocol with a synthetic decoder.

## Resource limits

Budget both processes and any required guest. Linux's reference peer applies an address-space limit. An operator-managed peer can have different resource behavior. NymCode reports its own memory separately. Native macOS memory enforcement, actual model speed, semantic accuracy and whole-workload resource measurements still need independent qualification.
