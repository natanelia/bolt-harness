# Bolt Local 0.3.0 on Linux x86-64

The unsigned [companion archive](audit.json) combines the [alpha.11 terminal](../../platforms/README.md) and the [supervised local launcher](../../../../integrations/local/native/README.md). Two builds were identical at 4,545,728 bytes and 289 files. Each test started with a new empty installation and checked notices for 30 launcher dependencies. Supply your own compatible CPU runtime and GGUF. The archive includes neither.

| Check | What happened |
| --- | --- |
| [Scripted service](fixture.json) | A forced controller exit retired the child. A new terminal answered the test question with a citation and closed normally. |
| [Local weights, no question](idle.json) | Saved the profile and reopened the editor without activating inference. |
| [Real CPU model](infer.json) | Interrupted a model check, observed the worker stop and obtained a cited answer after a fresh full read. The separate welcome flow reopened immediately and returned the expected value with its location. |

**How much does asking the first question cost?** In the welcome flow the prompt reopened in 8.36 ms. The first answer took **85.63 seconds**. Sampled PSS across terminal, supervisor and model worker was **2.30 GiB** during the active session. In the interruption exercise the editor returned 23.23 ms after the interrupt and worker shutdown was observed by 33.98 ms. The next question took 78.39 seconds. The fixture source and saved profile stayed unchanged.

These are individual acceptance checks on a shared Xeon Platinum 8573C, Linux x86-64. A compiler shared CPU capacity during the run. Qwen2.5-Coder-1.5B-Instruct Q4_K_M used two threads. Guidance and token reuse were off. PSS is a sample, not a hard bound or a workload peak. The separate [100-pair study](../../local/README.md) measures idle prompt latency. The [held-out reading exercise](../../../../experiments/local/direct-reading/README.md) shows the limitations of this small model even for short tasks.

## Reproduce

First check the app [download records](../README.md). The following command reads the local evidence and the exact compressed archive from a trusted checkout. It does not start the terminal, Python model service or decoder.

```sh
python3 -EsB scripts/check_companion11.py --archive dist/local/Bolt-Local-0.3.0-linux-x86_64.tar.gz
```

To run a new check, use [the installation driver](../../../../scripts/check_local_bundle.py) and an independently trusted copy of each pinned artifact. The CPU run also needs the local runtime, the model file and offline Cargo dependencies. Set `STARTER` to the absolute path of the reviewed `bh-local` binary. Set `MODEL` and `PYTHON` to the absolute GGUF and Python paths. Omit `--gguf` and `--infer` for a scripted check. Omit only `--infer` for the idle check.

```sh
taskset -c 0,1 "$PYTHON" -IB scripts/check_local_bundle.py \
  --distribution dist/alpha11 \
  --app dist/alpha11/apps/Bolt-5.0.0-alpha.11-preview-app-linux-x86_64.tar.gz \
  --sha256 118227b6f8fc3fe2fc6e8189ac5fa474d97a3eb5de68d9834b8e934d191155d2 --launcher "$STARTER" \
  --archive dist/local/Bolt-Local-0.3.0-linux-x86_64.tar.gz \
  --gguf "$MODEL" --infer
```
