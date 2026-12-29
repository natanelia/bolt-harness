# NymCode Local for Linux

Start a terminal chat in your project with a model you already have. This guide assumes a Linux x86-64 bundle containing the NymCode terminal and nymcode-local 0.3.0. For a source checkout, follow the build instructions in the adjacent README.md. It needs a trusted local GGUF model, Python 3.11 or later with a CPU build of `llama-cpp-python==0.3.19`, and Linux with pidfd and openat2. No weights or Python environment are bundled.

## First launch

1. Verify the download's SHA-256, then extract it to a new folder you control outside your projects. Keep the files together.
2. Open a terminal in a project and start `nymcode-local` using its full path. For example, if you extracted to `/opt/nymcode`, enter `/opt/nymcode/nymcode-local`.
3. Enter the path to a GGUF file, then the path to your Python executable. Use full paths or `~/` and leave spaces unquoted. Choose paths outside the project. The selected interpreter runs with your OS rights. Never use one supplied by an untrusted checkout.

The initial setup reads the model for its SHA-256 digest. Your paths, model identity and runtime settings go into `~/.config/nymcode-local/coder.json`. The private folder has permissions 0700 and the file 0600. This saves no approval, prompt or connection key. **Next time, just run nymcode-local in the project.** The terminal opens before Python or model weights load. The first model request includes a full digest check and loading. If the model or installation has changed you may need to create a new profile.

**Need to stop a slow first message?** Press Ctrl+C. If you stop the model check, NymCode verifies the file from the beginning on your next request. It never resends the cancelled message. If the file changed or the worker could not stop cleanly, fix the issue and reopen the chat.

## Start a conversation

1. Enter `/permissions`, choose **Read only** and ask about a definition in this project.
2. To work across folders, choose **Sandboxed**. For example, try `/find @../billing subtotal` on disk, then ask for a change to `@../billing/rates.py`. Use `/review` to check a private draft and `/export DIR` to save a patch elsewhere. Running supported programs needs the separate Linux test guest.
3. Enter `/exit` to close the chat. Reopening creates a fresh private connection. You can keep the same model profile.

This route needs no sign-in, paid endpoint or model service. In ordinary Read only and Sandboxed chat, the decoder narrows the actions the local model can propose for supported tool schemas. The Rust terminal still checks permissions on every action. NymCode can retain local history. A local model can still produce an incorrect answer or patch. Trusted and Full access can modify real files. Ordinary chat history and permissions remain separate from model setup.

## Optional settings

The standard profile has a 4096 MiB **address space** limit on the model process. This is separate from physical memory. The tested file was Qwen2.5-Coder-1.5B-Instruct Q4_K_M. If you need a larger limit, another profile, a trusted model digest or experimental local guidance, use manual setup below. Replace the paths and run from a project folder outside the installation.

```sh
NYMCODE=/opt/nymcode
mkdir -p -m 700 "$HOME/.config/nymcode-local"
/opt/models/venv/bin/python -IB "$NYMCODE/integrations/local/chat.py" "$NYMCODE/nymcode" \
    --gguf /opt/models/coder.gguf --threads 2 --memory-mib 4096 \
    --save-profile "$HOME/.config/nymcode-local/another.json"
"$NYMCODE/nymcode-local" "$HOME/.config/nymcode-local/another.json"
```

To require an independently verified model digest, add `--sha256 HEX` during manual setup. `--guided` and `--reuse-prefix` try additional model guidance and a 30-second in-memory prompt cache. Creating a profile never replaces another one. Use a new name if you move the app or change models.

For the regular app, examples and offline checks see `START.md`. Starting `nymcode` by itself does not select the local profile.
