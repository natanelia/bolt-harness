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

Requests have a 128 KiB wire limit, a 64 KiB prompt cap and a 4,096-token generation ceiling. The reference peer uses a 16,384-token model context. Responses have a 64 KiB wire limit. Invalid or incomplete responses cannot trigger tools. The process is explicitly managed by the operator. Bolt closes the socket when cancelled. The reference backend checks the connection before and after evaluation batches, including individual token steps. An in-progress native batch can continue until it returns. Other implementations can continue until their own limit. A new decision always starts with a reset model and a fresh connection check. No client-side retry or paid fallback occurs.

The reference peer passes `--threads` to both prompt processing and token generation. It sets the OpenMP count before importing the runtime and requests one OpenBLAS thread. These are library settings. Apply independent OS limits when a hard ceiling is required. The peer accepts only a complete, single JSON action and rejects duplicate keys before encoding a response.

An optional `--operation-first` presentation orders the `op` field before its arguments in the llama.cpp response grammar. The prompt, available actions, required fields and controller validation are the same. This affects which tokens the model chooses first. To compare the grammars without a model or socket, run `"$PYTHON" -I scripts/check_peer_grammar.py "$BH"` with the interpreter that has the binding installed.

Use `--batch-tokens N` with `--gguf` to set the maximum number of prompt tokens per native evaluation (1–512, default 512). This limits both the logical and physical batch. The peer checks for a client disconnect between batches. A smaller batch can shorten that delay and reduce scratch memory, but may slow down a complete request. It cannot interrupt a running native call. Model output can also change with numerical differences. This peer-side setting leaves the model context and generation limit unchanged. Record it alongside the model and thread count when comparing runs.

With a CPU build of `llama-cpp-python==0.3.19`, add `--interrupt-eval` to the GGUF peer command to try cancellation inside an evaluation. This version-specific option installs a native callback. After a native abort, the peer waits for the backend, clears its model memory and resets token state before serving another request. It exits on reset failure. Start a new peer if that happens. The default uses only batch boundaries. [Three Linux interruptions and a follow-up repair](../../evidence/development/local/README.md#interrupted-native-inference) illustrate the difference. Other devices and versions require their own checks.

Budget both processes and any required guest. Linux's reference peer applies an address-space limit. An operator-managed peer can have different resource behavior. Bolt reports its own memory separately. Native macOS memory enforcement, actual model speed, semantic accuracy and whole-workload resource measurements still need independent qualification.
