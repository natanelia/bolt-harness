# Local model peer

Bolt can use a separately started model process on a private Unix socket. The reference peer requires Python 3.11 or later. The deterministic exercise uses only the standard library. Inference additionally needs a trusted local installation of `llama-cpp-python` supporting JSON schemas and an already available GGUF chat model. Neither is downloaded by Bolt. The checked fixture is independent of model quality.

## Offline exercise

From the Bolt repository, with a built binary, run `python3 scripts/check_local.py /absolute/path/to/bh`. This creates a temporary owner-only directory and fresh credential, drives a deterministic investigation and repair, and tests cancellation, wrong model identity, corrupt replies, missing credentials and replay. It makes no Internet requests.

## Model deployment

Start the peer **outside the untrusted project**. Use a trusted interpreter and a trusted copy of `peer.py`. Give the peer and Bolt the same random 32-byte secret encoded as lowercase hexadecimal in `BOLT_LOCAL_SECRET`. Do not pass the value on the command line. Use a new key and a new private directory each time. The following Bash example uses one trusted shell.

```bash
export BOLT_LOCAL_SECRET="$(python3 -I -c 'import secrets; print(secrets.token_hex(32))')"
private="$(mktemp -d)"
python3 -I /trusted/bolt/integrations/local/peer.py "$private/peer" \
  --gguf /trusted/models/coder.gguf --threads 2 --memory-mib 8192 &
peer_pid=$!
```

When the profile path appears, check the selected model and keep the directory private. From the chosen checkout in the same shell, run the handshake and then the task.

```bash
bh doctor --live --probe-local "$private/peer/profile.json"
bh ask "Where is rounding handled?" --read src/pricing.py \
  --provider local --local-profile "$private/peer/profile.json" --memory-mib 9216
kill "$peer_pid"
unset BOLT_LOCAL_SECRET
```

The handshake authenticates the model peer without transmitting a prompt. Bolt does not attest the weights or sandbox the model server. Only select a peer you trust to receive the goal, approved excerpts, paths and check summaries. Restrict its account, networking and storage externally. Avoid starting shells, build scripts or unrelated processes with the peer secret in their environment.

## Contract and limits

The profile pins a socket, model SHA-256 and memory allowance. The receipt binds a private endpoint identity and labels the deterministic fixture. A restarted peer or new key requires a new task. Bolt checks the owning user, private directory and socket permissions, verifies the peer's authenticated response to a fresh challenge before disclosing a prompt, and authenticates length-bounded request and response frames. The client must prove possession of the session secret before the peer dispatches inference. Each connection serves one request.

Requests have a 128 KiB wire limit, a 64 KiB prompt cap and a 4,096-token generation ceiling. The reference peer uses a 16,384-token model context. Responses have a 64 KiB wire limit. Invalid or incomplete responses cannot trigger tools. The process is explicitly managed by the operator. Bolt closes the socket when cancelled. The reference backend checks the connection before and after evaluation batches, including individual token steps. An in-progress native batch can continue until it returns. Other implementations can continue until their own limit. Every decision uses a fresh authenticated connection. The default resets the model before each decision. No client-side retry or paid fallback occurs.

The reference peer passes `--threads` to both prompt processing and token generation. It sets the OpenMP count before importing the runtime and requests one OpenBLAS thread. These are library settings. Apply independent OS limits when a hard ceiling is required. The peer accepts only a complete, single JSON action and rejects duplicate keys before encoding a response.

An optional `--operation-first` presentation orders the `op` field before its arguments in the llama.cpp response grammar. The prompt, available actions, required fields and controller validation are the same. This affects which tokens the model chooses first. To compare the grammars without a model or socket, run `"$PYTHON" -I scripts/check_peer_grammar.py "$BH"` with the interpreter that has the binding installed.

**Experimental one-file examples.** Add `--action-layout` when starting a GGUF peer with a CPU build of `llama-cpp-python==0.3.19`. It includes `--operation-first`. A simple one-file investigation or repair can also receive one JSON example for a read, a cited answer or an edit. The peer can repeat the current goal and show the permitted path, revision or span. The model supplies the answer or replacement. The peer changes the grammar’s field order and can add up to 1,024 bytes, subject to the 64 KiB prompt limit. All input tokens count, including examples. The model still submits a complete action to Bolt’s normal permission and verification checks.

The example is off by default. It is a peer setting independent of the controller’s `--help-level`. Chat, explicit access grants, continued conversations, multiple files, omissions, controller hints, stale or ambiguous observations and unsupported states keep the operation-first grammar without an example. Start a new peer with a fresh directory and key to change these options. Select its profile explicitly. The wire profile and receipts do not attest these flags, so record the peer launch options separately when comparing runs. The [small CPU pilot](../../evidence/development/local-layout/README.md) includes misses in the control arm and a probe that asks for an exact quoted literal. It establishes no default for other tasks or models.

Use `--batch-tokens N` with `--gguf` to set the maximum number of prompt tokens per native evaluation (1–512, default 512). This limits both the logical and physical batch. The peer checks for a client disconnect between batches. A smaller batch can shorten that delay and reduce scratch memory, but may slow down a complete request. It cannot interrupt a running native call. Model output can also change with numerical differences. This peer-side setting leaves the model context and generation limit unchanged. Record it alongside the model and thread count when comparing runs.

With a CPU build of `llama-cpp-python==0.3.19`, add `--interrupt-eval` to the GGUF peer command to try cancellation inside an evaluation. This version-specific option installs a native callback. After a native abort, the peer waits for the backend, clears its model memory and resets token state before serving another request. It exits on reset failure. Start a new peer if that happens. The default uses only batch boundaries. [Three Linux interruptions and a follow-up repair](../../evidence/development/local/README.md#interrupted-native-inference) illustrate the difference. Other devices and versions require their own checks.

## Limit decoding to useful actions

On a CPU-only GGUF peer using `llama-cpp-python==0.3.19`, `--guide-actions` is an experiment for ordinary Read only and Trusted project chats. Choose at most one of `--guide-actions` and `--action-layout`. The trial used `--operation-first --guide-actions`. Both options are off by default.

The peer restricts the output grammar for each decision. It can offer a literal search or one source read, a path lookup when the file list is partial, a cited answer, and a targeted edit only with a current editable span and project edit rights. It can request the required checks when available. It omits compound reads, optional tools and unrelated commands from that grammar. If the current task does not fit, including Full access, add-ons or a continuation, the normal schema remains available.

No instruction or token is added to the incoming prompt. The controller still validates permission, source freshness, edit bounds and check results for every action. A syntactically valid answer can still be wrong. See [the eight-task comparison](../../evidence/development/decoder/README.md) for the observed failures. This experiment does not establish a preferred setting.

## Reuse one local prompt prefix

On Linux, add `--reuse-prefix` to the GGUF command to reuse work across nearby decisions in one chat. It needs a CPU build of `llama-cpp-python==0.3.19` and a decoder model with full KV history. The fixture, GPU builds, sliding-window, recurrent, hybrid and encoder models are unsupported. macOS and other platforms lack the validated process identity and expiry checks for this option. Unsupported combinations fail explicitly. With the flag omitted, the profile and responses contain no cache fields.

The peer advertises `"reuse_prefix": true` in `bolt.local/1`. Each authenticated request must include a top-level `cache_scope` with 32 lowercase hexadecimal characters. Bolt generates a random value for the conversation. This value stays outside the model prompt, output and logs. Reuse still requires the same authenticated client process, serving process, profile, model, presentation settings and ordered response schema. Moving between an example and the operation-first fallback starts cold. Existing approvals and the controller’s checks apply to every decision.

Only one prompt remains eligible in the running peer. A new scope or client starts cold and replaces the previous slot. The peer removes generated tokens after each decision and clears the KV state after 30 seconds idle, an interrupted exchange, a failed handshake or an invalid result. A live probe that disconnects after authentication also discards the slot. No prefix is written to disk by the peer. Clearing the KV state cannot guarantee erasure of every copy in the runtime or OS.

`input_tokens` includes the whole tokenized prompt. `cached_input_tokens` counts the subset actually skipped during prompt evaluation, including zero on a cold request. The peer cross-checks the first evaluation against the native sequence positions and reported prompt count. Inconsistent measurements invalidate the result. The decoder evaluates at least the last prompt token even on an exact repeat. Reuse can change numerical results and does not establish a billing discount or an end-to-end speedup. Run `python3 -EsB -m unittest discover -s scripts -p 'test_peer*.py'` to check the protocol with a synthetic decoder.

## Resource limits

Budget both processes and any required guest. Linux's reference peer applies an address-space limit. An operator-managed peer can have different resource behavior. Bolt reports its own memory separately. Native macOS memory enforcement, actual model speed, semantic accuracy and whole-workload resource measurements still need independent qualification.
