# Can both CLIs use the same local model?

The installed Codex CLI accepts a custom Responses provider with authentication disabled. NymCode uses its authenticated local socket. This experiment runs each real CLI against the same pinned Qwen GGUF and grades a synthetic task independently. The Codex provider is a compatibility adapter. It cannot establish how Codex performs with a native OpenAI model, and these runs cannot qualify a product comparison in the [matched pilot](PILOT.md).

## Run one pair

Use a trusted Linux x86-64 checkout with bubblewrap, the system Python 3.13 runtime used by `scripts/bench_read_task.py`, a built NymCode binary and the complete unpacked Codex CLI package. The driver refuses a shared network namespace. It has no host fallback. A failed sandbox setup ends the experiment.

Start with the two scripted controls. They exercise real harness tools and check delivery without loading weights.

```sh
python3 -IB scripts/pilot/local.py --binary "$NYMCODE" --codex "$CODEX" --task both --scripted
```

For a token count without inference, select a trusted interpreter with a CPU build of `llama-cpp-python==0.3.19` and a preinstalled GGUF matching SHA-256 `cc324af070c2ecbfd324a30884d2f951a7ff756aba85cb811a6ec436933bb046`. The script downloads nothing. The tokenizer runs the pinned chat template and stops at the input to generation. The tool calls and final answers are scripted in this run.

```sh
"$PYTHON" -IB scripts/pilot/local.py --binary "$NYMCODE" --codex "$CODEX" \
  --task read --tokenize --gguf "$GGUF"
```

Select `--inference` to use the CPU model for every actual decision. This is opt-in. The driver first rechecks the scripted controls in fresh namespaces. If any control fails it emits those results and exits without starting inference.

```sh
"$PYTHON" -IB scripts/pilot/local.py --binary "$NYMCODE" --codex "$CODEX" \
  --task read --inference --gguf "$GGUF" --threads 2 --seconds 300
```

The default task is `read`. Select `--task edit` or `--task both` to include the single-change fixture. Use `--first codex` to reverse the default NymCode-first order and `--cycle N` to generate another label. These are related examples, unsuitable as independent repository families. Save the full JSON for each attempt, including failures. A nonzero exit indicates missing evidence, failed delivery or a setup error. A scripted success says nothing about model quality.

## Choose a treatment before running

Use `--help-level minimal` for the original control. `--help-level auto` and `--help-level guided` select separate NymCode settings. The report records the requested setting. In automatic help, the controller decides what to include. The provider never edits the resulting prompt.

`--focus label.py` supplies the approved file before NymCode's first decision. The worker verifies the exact preloaded file, span, task and permissions and requires a single NymCode decision. The read still needs the correct answer with a fresh whole-file citation. The edit still needs the checked private patch and inverse. Codex receives its ordinary task and must acquire the evidence itself. The report labels this different starting point `nymcode_prefetched_only`. Keep these observations separate from fresh runs.

The version 2 report records a fixed `rejected_action` category when a structured proposal fails the gate. For example, `inspect_query` denotes a requested search and `unauthorized_command` denotes a command outside the allowlist. Arguments, commands, user text and unknown operation names are never recorded. Unparseable provider responses and interrupted requests may have no classified action.

## What reaches the model

- Both arms use one loaded CPU model with temperature zero, 16,384 context tokens, a 4,096-token response ceiling, no prefix reuse and one model request at a time. The controller and tools run inside disposable namespaces. The trusted model process receives bounded messages over private pipes and has no tool dispatcher.
- NymCode supplies its original prompt and response schema. Codex uses `exec --ephemeral` with a loopback Responses endpoint. The adapter serializes the supplied instructions, conversation, tool definitions and model-facing options as JSON, with a short description of how to request `exec_command` or send a final message. Each arm receives one user message in the GGUF chat template. Adapter text, serialization, grammar choices, metadata fallback and differing native tool descriptions all affect the counts and model behavior.
- The provider does not inject the correct action or answer into inference. A separate fixture verifier checks each previously delivered result. In particular, an unanswered task cannot turn green by returning a scripted answer. A disallowed action ends the run. Even a useful variant can be outside this deliberately narrow contract.

## Execution and grading

Each CLI starts with a new synthetic user record, empty home and state, an isolated PID and network namespace, no user credentials and only explicitly mounted runtime files. The version 2 driver sets an inherited 4 GiB address-space limit for each process. This is separate from an aggregate memory limit. The HTTP endpoint listens on loopback inside that namespace. NymCode authenticates its socket with a one-run random key generated there. The CLI cannot supply a host destination or a command to the outer driver.

The read fixture mounts a generated `label.py` read-only. Only the exact fixed Codex read or a bounded NymCode inspection of that file can reach a tool. The edit fixture writes one generated file into a private memory filesystem. The gate admits only the exact literal patch from `scripts/edit_task_peer.py` or the corresponding one-span private change. Model-authored shell strings are never executed. No repository scripts, build, test suite or account endpoints are required.

The reader checks linked tool evidence, a clean terminal event, the exact label and an unchanged project. The edit grader reconstructs both documents from the cycle, including an adjacent `Grey` that must survive. It checks every output byte, the reported change and, for NymCode, a verified private receipt plus the exported forward and inverse diffs. Codex must deliver a successful file-change item and the requested final answer. NymCode ends after its checked change. Codex needs a third decision for acknowledgement.

## How to interpret the counters

Each row reports its execution route. `request_bytes` counts the native provider request body, while `prompt_bytes` counts the adapter input before tokenization. `prompt_tokens` is available in tokenizer-only replay. Completed real decisions report the runtime's `input_tokens` and `output_tokens`. Missing usage for an interrupted generation is unknown. It cannot be counted as zero.

The 150-second request ceiling reflects NymCode's local transport. The whole-arm ceiling defaults to 300 seconds. A native evaluation may take time to stop. The CLI interval includes provider work, delivery and in-namespace grading, including private export when applicable. It excludes namespace construction and model loading. The model setup interval is reported separately. `child_maxrss_kib` is the largest child RSS reported by Linux for that namespace worker. `driver_maxrss_kib` is the driver high-water mark across both arms, including the model when loaded. Neither counter measures whole-workload memory. Model residency, page caches, trial order and other machine activity can affect later trials.

## Additional read and edit trials

[The second development series](../evidence/development/pair10/README.md) includes all preflight failures and model outcomes. For the NymCode-specific grammar treatment use `--operation-first` with `--inference`. The recorded header distinguishes this setting from the original control.

## First development pair

The preserved implementation and record below are from commit `ae8de9b`. That version used a fresh start without `--focus`, omitted rejection categories and did not enforce the version 2 per-process address-space ceiling.

**Neither arm delivered the requested answer.** The read trial used cycle 17, NymCode first, minimal help, the pinned CPU model, two threads and the default ceilings on a shared Linux x86-64 machine. Other builds may have competed for CPU. Both scripted read controls passed. Codex CLI `0.172.0-alpha.2` used its metadata fallback in the control.

| Observation | NymCode | Codex CLI through the local adapter |
|---|---|---|
| Scripted replay prompt tokens, turns 1 and 2 | 241 and 1,075 | 8,693 and 9,609 |
| First live decision | Outside the fixture's allowlist | Request deadline reached |
| Measured live input and output | 241 and 17 | Unknown |
| Observed attempt duration | 8.371 s | 150.510 s |
| Largest child RSS | 19,124 KiB | 59,060 KiB |

The driver peak across both attempts was 2,480,780 KiB. The live runs both stopped before successful inspection. The rejected NymCode action was discarded before classification. Its precise cause is unknown. Scripted turn-two counts describe a hypothetical continuation. They do not measure usage of either live run. This one failed pair cannot support a speed, quality or memory ranking.

During development, the scripted Codex edit control sometimes failed the exact third-turn acknowledgement check. Subsequent scripted runs also produced valid acknowledgements. The cause remains uncertain. The strict check was retained. No live edit was attempted.

<details>
<summary>Sanitized output from the single live read pair, including its controls</summary>

```json
{
  "schema": "bolt.offline-local-pair/1",
  "eligibility": "experimental",
  "cycle": 17,
  "help_level": "minimal",
  "per_request_seconds": 150,
  "per_arm_seconds": 300,
  "binaries": {
    "nymcode": "b7607f8f9a45d98c70a34446a3f73c42f97dcd932c624d6eb612920a51b6b6ee",
    "codex": "b8c20a7af7f4608bd02dea61981fa42de10e49101ae19bfa9bff1ed6bc400ec0"
  },
  "drivers": {
    "local.py": "7c96ee63f0f76ba9f549ebffd9f9dffe8955ffdcd8ec0561ca88fa85c4ad1578",
    "local_worker.py": "3ea6914fdad6781109fb9cae2c47257cbc98b34dd1ad317a59f20f4353831a9a",
    "peer.py": "670697332835045ab67e303c1af210b2dbca84f38c5e0f5a068777d0ef30c3b6",
    "read_task_peer.py": "e0ebe377e9b19b0b97ed828645af1c98c594d19de0f0066db5b24e2e53c734be",
    "edit_task_peer.py": "e546f27e071e446885d4dea4467c5ec38cc4dd5114bed922b40a444fca760a5f",
    "edit_task_audit.py": "e652448fbed5885627c6a49042ac70fea2de465645dc75827e044d4e2876ca66"
  },
  "scripted": [
    {
      "arm": "nymcode",
      "task": "read",
      "mode": "scripted",
      "turns": [
        {
          "prompt_bytes": 917,
          "schema_bytes": 1751,
          "elapsed_us": 95
        },
        {
          "prompt_bytes": 3345,
          "schema_bytes": 1751,
          "elapsed_us": 95
        }
      ],
      "status": "pass",
      "fallback": false,
      "exit": 0,
      "stdout_bytes": 6578,
      "stderr_bytes": 0,
      "wall_us": 31133,
      "request_bytes": [
        2838,
        5371
      ],
      "auxiliary": 0,
      "child_maxrss_kib": 19128
    },
    {
      "arm": "codex",
      "task": "read",
      "mode": "scripted",
      "turns": [
        {
          "prompt_bytes": 39473,
          "schema_bytes": 475,
          "elapsed_us": 97
        },
        {
          "prompt_bytes": 42129,
          "schema_bytes": 475,
          "elapsed_us": 209
        }
      ],
      "status": "pass",
      "fallback": true,
      "exit": 0,
      "stdout_bytes": 3237,
      "stderr_bytes": 39,
      "wall_us": 5444835,
      "request_bytes": [
        40592,
        43248
      ],
      "auxiliary": 0,
      "child_maxrss_kib": 67352
    }
  ],
  "backend": "llama-cpp-python/0.3.19",
  "gguf": "cc324af070c2ecbfd324a30884d2f951a7ff756aba85cb811a6ec436933bb046",
  "threads": 2,
  "context": 16384,
  "max_tokens": 4096,
  "temperature": 0,
  "reuse_prefix": false,
  "setup_us": 10507225,
  "inference": [
    {
      "arm": "nymcode",
      "task": "read",
      "mode": "inference",
      "turns": [
        {
          "prompt_bytes": 917,
          "schema_bytes": 1751,
          "input_tokens": 241,
          "output_tokens": 17,
          "elapsed_us": 8334004
        }
      ],
      "status": "unsupported_action",
      "fallback": null,
      "exit": 4,
      "stdout_bytes": 6248,
      "stderr_bytes": 0,
      "wall_us": 8371067,
      "request_bytes": [
        2838
      ],
      "auxiliary": 0,
      "child_maxrss_kib": 19124
    },
    {
      "arm": "codex",
      "task": "read",
      "mode": "inference",
      "turns": [
        {
          "prompt_bytes": 39473,
          "schema_bytes": 475,
          "elapsed_us": 150253937
        }
      ],
      "status": "deadline",
      "fallback": null,
      "exit": 1,
      "stdout_bytes": 1150,
      "stderr_bytes": 39,
      "wall_us": 150510442,
      "request_bytes": [
        40592
      ],
      "auxiliary": 0,
      "child_maxrss_kib": 59060
    }
  ],
  "driver_maxrss_kib": 2480780
}
```

</details>
