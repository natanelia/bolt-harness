# Bolt Local for Linux

Start a chat in your project with a model you already have. This unsigned Linux x86-64 preview pairs the Bolt 5.0.0-alpha.10 terminal with the bh-local 0.1.0 launcher. The terminal starts first. Python and the model load when a question actually needs them.

Use an installation you control outside your projects. Check the download against its published SHA-256. Extract it into a new directory. Never accept an executable, Python environment, profile or model from an untrusted checkout.

## Set up once

You need Linux with pidfd and openat2, Python 3.11 or later, a CPU-only build of `llama-cpp-python==0.3.19` and a trusted local GGUF. No weights or Python environment are bundled. The tested model was Qwen2.5-Coder-1.5B-Instruct Q4_K_M. A larger model may need a larger `--memory-mib` value. The limit applies to the model process, not your whole machine.

From this extracted folder, choose a Python interpreter and model. Replace the example absolute paths below. Use an owner-only profile directory with permissions 0700 and no symlinks.

```sh
BOLT="$PWD"
PROFILE="$HOME/.config/bolt-local/coder.json"
mkdir -p -m 700 "$HOME/.config/bolt-local"
/opt/models/venv/bin/python -IB "$BOLT/integrations/local/chat.py" "$BOLT/bh" \
    --gguf /opt/models/coder.gguf --threads 2 --memory-mib 4096 \
    --save-profile "$PROFILE"
```

If you have an independently verified model digest, add `--sha256 HEX`. Creating a profile reads the weights once. It saves the chosen paths, digest, file identity and local settings. It saves no project approval, prompt or connection key. Recreate under a new filename if you move the installation or change the model.

## Use it

In the same terminal, change to a project outside the installation and run this line. In a new terminal set `BOLT` and `PROFILE` again or use their full paths.

```sh
"$BOLT/bh-local" "$PROFILE"
```

1. Enter `/permissions`, choose **Read only** and ask about a definition in your project.
2. To work across folders, choose **Sandboxed**. Name the other file in your request. Check `/review` before exporting any private draft. Running supported programs requires a separate offline Linux guest. No execution guest is included here.
3. Enter `/exit` to end the local session. For another chat, reuse the profile. Bolt starts a fresh private connection each time.

This route needs no sign-in, paid endpoint or model service. The model process is trusted local software running under your OS account. Permissions govern Bolt's actions. A local model can still produce an incorrect answer or patch. Trusted and Full access can modify real files. Bolt can retain task history on this machine. Ordinary history and permissions remain separate from the model profile.

On a first model request Bolt verifies the full model again. The delay includes reading, starting Python and loading weights. If the model or bridge has changed, it can fail at this step even if the prompt opened normally. Use a matching fresh installation. Optional setup flags `--guided` and `--reuse-prefix` try additional model guidance and a 30-second in-memory prompt cache respectively.

For the regular app, examples and offline checks see `START.md`. The two programs are separate. Starting `bh` by itself does not select your saved local profile.
