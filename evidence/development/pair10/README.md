# A read and an edit through two real CLIs

**The unassisted trials have zero qualified results.** The only independently correct answer came from a separate treatment that put the file in Bolt's first request. Neither CLI delivered a graded edit with real inference. These are compatibility diagnostics on a shared CPU. They provide no estimate of relative product performance or performance with a native OpenAI model.

| Run | Prompt | Bolt | Codex CLI |
| --- | --- | --- | --- |
| [a1](a1.json) | Scripted preflight | Both controls passed | Read passed. Edit acknowledgement format rejected |
| [a2](a2.json) | Fresh read, automatic help | Discovery proposal outside the fixture, 8.14 s | 150 s request deadline |
| [a3](a3.json) | Fresh edit, automatic help | Command proposal outside the fixture, 19.71 s | 150 s request deadline |
| [g1](g1.json) | Read with Bolt-only prefetch and guidance | Exact answer, 46.03 s, 1,535 input and 26 output tokens | 150 s request deadline |
| [g1](g1.json) | Edit with Bolt-only prefetch and guidance | Unregistered edit proposal, 58.44 s | 150 s request deadline |

After a1, an isolated diagnostic reproduced the acknowledgement format with the exact file, successful exit and a duration rounded to zero. The original parser required a decimal point. [The corrected check](../../../scripts/edit_task_peer.py) accepts the observed zero as well. The read in a2 was unaffected. Every scripted preflight on a2, a3 and g1 passed before inference began. An unregistered proposal never runs. This restriction can reject a reasonable alternative. Unavailable usage stays unknown.

## Conditions

Linux x86-64, Intel Xeon Platinum 8573C, 16 GiB cgroup with four CPU equivalents, two generation threads. The development Bolt executable matches the [adaptive study](../adaptive/README.md). Codex CLI 0.172.0-alpha.2 used a Responses adapter. Both used the same selected Qwen2.5-Coder-1.5B-Instruct Q4_K_M and llama-cpp-python 0.3.19 without prefix reuse. Other tests and compilation shared the machine. Wall time includes the CLI and grading, excludes model load and can exceed a request deadline while native generation stops. The JSON pins all input digests. Only generated fixtures in isolated directories went to this local model. No account, network model or billing estimate is involved.

Use the [local comparison setup](../../../docs/LOCAL_COMPARISON.md) with cycle 17 and `--inference`. For a2 select `--task read --help-level auto --first codex`. For a3 select `--task edit --help-level auto --first bolt`. For g1 select `--task both --help-level guided --focus label.py --operation-first`. This last option moves the operator name to the front of Bolt's grammar only. It changes no allowed fields, shell command, grading criterion or inference budget. The Codex adapter keeps its own schema. Each file contains the preflight records before the measured results.

Each setting has a single observation. The fixture is exposed, the runs are unblinded and neither a live native model comparison nor a promotion trial was attempted. Keep the [registered pilot](../../../docs/PILOT.md) separate.
