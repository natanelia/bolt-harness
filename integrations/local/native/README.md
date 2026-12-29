# Open Bolt with a local model

Open a terminal in your project and start **bh-local** from the [Linux distribution](LOCAL.md). The first launch asks for a trusted GGUF file and a Python executable. Later launches use the saved selection.

```sh
/opt/bolt/bh-local
```

Select `/permissions` and ask about the code. **Read only** keeps the conversation in this project. **Sandboxed** lets you name files in other folders and draft changes without saving the originals. Changing permissions keeps this connection. Close chat with `/exit`.

## Build from source or choose another profile

This source build uses bh-local 0.3.0. The earlier alpha.10 download includes bh-local 0.2.0. It needs a trusted Bolt executable, Python 3.11 or newer, a CPU installation of `llama-cpp-python==0.3.19` and your own trusted GGUF model. It uses Linux process descriptors and `openat2`. Only Linux x86-64 has been exercised. There is no GPU, model download or automatic network fallback.

1. Install `bh-local` or build it from the source checkout. The release build needs Rust 1.91 or later and the locked dependencies. It does not compile the main application.

   ```sh
   cargo build --release --locked --manifest-path integrations/local/native/Cargo.toml
   ```

   With Cargo's default target directory the result is `integrations/local/native/target/release/bh-local`. Keep the matching trusted [chat.py](../chat.py) and [peer.py](../peer.py) together at the location used below.

2. From a project folder, create a new private configuration directory outside the project. Run the selected Python interpreter with isolated imports. Replace the example paths with absolute paths to installed files.

   ```sh
   mkdir -m 700 -p "$HOME/.config/bolt-models"
   /opt/models/venv/bin/python -IB /opt/bolt/integrations/local/chat.py /opt/bolt/bh \
       --gguf /opt/models/coder.gguf --memory-mib 4096 --threads 2 \
       --save-profile "$HOME/.config/bolt-models/coder.json"
   ```

   Setup reads the file once for its SHA-256 digest. If you have a trusted digest, add `--sha256 HEX` to require a match. Setup refuses to overwrite an existing profile. Use a fresh filename after changing models or installations. See the [launcher options](../README.md#start-a-local-chat-on-linux) for guided chat and the optional short-lived prefix cache.

3. Run `/opt/bolt/bh-local "$HOME/.config/bolt-models/coder.json"` in your project. For the first test try a source question in **Read only**. The first model request includes verification, Python startup and native loading. Further questions can reuse the loaded peer. This is a trusted process with your OS rights. Never accept an interpreter, model, application or profile supplied by an untrusted project.

## What the profile retains

The private file stores only the selected program paths, model identity, file metadata and local decoding and memory settings. No project grant, key, prompt or cached tokens are saved in it. The parent folder must be owner-only (0700) and the file must be private (0600), with no links. Bolt still keeps its own [task history](../../../docs/RETENTION.md). Each launch creates a new private connection and authorization identity, so trust decisions for a previous peer do not transfer.

The launcher checks the profile and opens the selected model descriptor at startup. Ordinary metadata changes stop a stale selection. Only the designated controller process can activate the interpreter. Before starting it the listener checks both Python sources against the ones in the build. The authenticated local peer compares the complete file digest to the selected identity **before** loading the model. There is no shortcut based solely on file timestamps. The trusted app, Python installation and model must remain under your control.

One small Rust listener waits on the terminal and the private socket. It starts Python only on the first authenticated controller connection. After the model starts there are three processes to account for. The terminal and the listener remain small. The Python worker holds the model. The listener stays asleep until the terminal or worker exits, then reaps that worker and removes only its own unchanged socket and temporary profile. It never recursively deletes a directory.

The CPU worker gets up to two seconds for orderly shutdown when the controller exits. The listener can stop an unresponsive worker using its process descriptor. The terminal does not wait for native teardown. During a chat, Ctrl+C stops the current request. If verification is interrupted you can ask another question. Bolt rechecks the whole file first. No model process or token cache is shared with another terminal. A stopped OS, a missing supervisor or files changed by another application can leave private temporary entries. These safeguards depend on a trusted runtime and model. They do not sandbox an untrusted interpreter.

## Verify locally

From the repository root set `INSTALL` to an absolute path containing `bh`, `bh-local` and the matching `integrations/local/{chat,peer}.py`. Set `PYTHON` and `GGUF` to trusted absolute paths. Start with the scripted fixture. The last two checks require the [pinned development weights](../../../experiments/local/TRANSFER10.md) and do not support arbitrary weights. The test creates disposable projects. It never invokes an external model.

```sh
cargo test --locked --offline --manifest-path integrations/local/native/Cargo.toml
python3 -ISB scripts/test_local_chat.py
python3 -ISB scripts/test_bench_local_chat.py
python3 -IB scripts/check_local_supervised.py --install "$INSTALL"
"$PYTHON" -IB scripts/check_local_welcome.py --install "$INSTALL" --gguf "$GGUF" --supervised
"$PYTHON" -IB scripts/check_local_supervised.py --install "$INSTALL" --gguf "$GGUF" --infer --interrupt-at 25
```

The [paired launch benchmark](../../../scripts/bench_local_chat.py) times each first editable prompt, samples both processes' PSS and logical read volume, and records the one-time profile setup separately. No model request is made during timing. Each pair uses the same controller, memory, model, cache configuration and generated checkout. One warm-up is excluded and arm order is shuffled. The measurements end at the prompt, so they cannot predict first-answer latency.

```sh
BH="$INSTALL/bh"
STARTER="$INSTALL/bh-local"
taskset -c 0,1 "$PYTHON" -IB scripts/bench_local_chat.py --binary "$BH" --launcher "$STARTER" \
    --gguf "$GGUF" --rounds 100 --capture "$OUT/launch.jsonl"
python3 -ISB scripts/bench_local_chat.py --audit "$OUT/launch.jsonl"
```

## Private download

The [Linux x86-64 guide](LOCAL.md) covers setup with the assembled app. This preview combines the pinned terminal archive and a separate, unsigned launcher. It includes the exact launcher and peer sources. No weights or Python runtime are bundled. The model experiments in this repository are excluded.

Use a fresh Cargo target directory and the locked sources from `c637d85` with rustc 1.100.1 on Linux x86-64. The app must come from a [verified full alpha.11 build](../../../docs/BUILD.md#package-verified-builds). Set `DIST` to that build directory and `APP_SHA` to the trusted compact Linux app digest from that release. Keep the approved checksum separate from the file you're checking. The packager checks the distribution, both binaries and the Python code inside the launcher. Any mismatch stops packaging.

```sh
APP="$DIST/apps/Bolt-5.0.0-alpha.12-preview-app-linux-x86_64.tar.gz"
WORK=$(mktemp -d "$HOME/bolt-local.XXXXXXXX")
OUT="$WORK/out"
mkdir -m 700 "$OUT"
CARGO_TARGET_DIR="$WORK/target" cargo build --locked --offline --release \
  --manifest-path integrations/local/native/Cargo.toml --target x86_64-unknown-linux-musl
STARTER="$WORK/target/x86_64-unknown-linux-musl/release/bh-local"
set -- --distribution "$DIST" --app "$APP" --sha256 "$APP_SHA" --launcher "$STARTER"
python3 -ISB scripts/test_package_local.py
python3 -ISB scripts/package_local.py "$@" --out "$OUT"
DOWNLOAD="$OUT/Bolt-Local-0.3.0-alpha.12-linux-x86_64.tar.gz"
python3 -ISB scripts/package_local.py "$@" --audit "$DOWNLOAD"
python3 -IB scripts/check_local_bundle.py "$@" --archive "$DOWNLOAD"
```

The last check uses a local fixture, checks licenses against the offline Cargo cache, and exercises normal exit and forced termination. With the pinned local Python and `--gguf "$GGUF"`, it also tests idle startup. Add `--infer` to interrupt verification during the first request, send a new request and check interactive setup. A successful launcher check confirms loading and cleanup. The answer and citation records describe model quality on that example.

To reproduce the earlier 0.2.0 archive use the source, instructions and pins from `1b83ad8`.

**0.2.0 archive.** [Two identical packages and live setup checks](../../../evidence/development/local-open/package.json) · [Idle time and memory](../../../evidence/development/local-open/README.md) · [Permission round trip](../../../experiments/local/launcher-reads/README.md)

The 4,501,690-byte unsigned archive has SHA-256 `a16551068ed78b8c96005bdb83934254b04960aa7a258934648f8e8a18428688`. Check the archive before extracting. This value covers the separate companion, which includes the unchanged alpha.10 terminal. Its checksum is different from the regular app download.

With the ordinary Auto setting, the Python bridge recognizes two exact alpha.10 tool schemas in the Read only and Sandboxed paths. It narrows the decoder choices using the controller's current rights and opened files. The filter applies after the peer has compared its cache key against the original schema. It grants no permissions. Other schemas, add-ons, Trusted and Full access keep the existing path. The controller checks every requested operation. A recognized tool shape can still result in an incorrect answer or patch.
