# Prompt reuse when you change permissions

**All 12 permission changes kept a reusable prefix.** In this one conversation on a CPU model, changing permissions reused 2,722 of 3,840 input tokens. The new permission and current evidence still had to reach the model. The first request after `/forget` started cold.

| Request type | Hits / requests | Matching tokens reused | All input tokens | Newly evaluated |
| --- | ---: | ---: | ---: | ---: |
| Initial | 0/1 | 0 | 308 | 308 |
| Different permission | 12/12 | 2,722 | 3,840 | 1,118 |
| Same permission selected again | 4/4 | 1,196 | 1,280 | 84 |
| Tool result within a task | 18/18 | 5,362 | 7,200 | 1,838 |
| First after `/forget` | 0/1 | 0 | 308 | 308 |
| **All** | **34/36** | **9,280** | **12,936** | **3,656** |

The backend skipped evaluation of **71.7% of all input tokens**. It hit on **34 of 34 eligible requests** and reused all 9,280 matching, eligible prefix tokens. Those denominators answer different questions. Neither result predicts a hosted provider's cache, cost or behavior on a longer project.

## What ran

On 28 December 2026, the Linux x86-64 alpha.10 preview answered 18 synthetic read-only questions in one PTY test using a scripted socket peer. Every ordered pair of the four permissions occurred once. After the tasks finished, the [driver](../../../experiments/local/permission-prefix/README.md) replayed those 36 presentations through Qwen2.5-Coder-1.5B-Instruct Q4_K_M, first clearing the cache each time, then keeping a single previous prompt. It used the actual local backend for 72 one-token decodes and discarded generated text. The model never selected the actions that led to the next prompt.

This was a back-to-back replay with no human idle time. The peer expires retained prompts after 30 seconds. No entry expired during the measured replay. The model used CPUs 0 and 1 of a four-CPU quota on a shared Xeon Platinum 8573C. A separate compilation ran on other CPUs during part of this fixed-order study. Setup took 10.31 s. The cold and retained passes spent 513.05 s and 156.46 s inside the measured calls respectively. These totals exclude manual cold resets. Treat them as diagnostics. An equal-order randomized timing trial would need fresh data.

## Check the recordings

From the source directory use the [scripted control](scripted.jsonl) and [paired capture](paired.jsonl). The audit needs no weights, login, model execution or network. It checks both capture identities, the model and controller digests and the replay rules. The sessions expose counts and digests only.

```sh
python3 -EsB scripts/check_release10.py --prefix evidence/alpha10/prefix --require prefix --json
```
