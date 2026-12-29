# Does changing permissions reset the cache?

In this trial every permission change reused part of the previous prompt. The first question after `/forget` reused nothing. The model had to process the new instructions, the parts that changed and the last token of each input.

| Moment | Requests with reuse | Reused tokens | Input tokens | Fresh tokens |
| --- | ---: | ---: | ---: | ---: |
| Start of chat | 0/1 | 0 | 308 | 308 |
| Changed permission | 12/12 | 2,722 | 3,867 | 1,145 |
| Reselected the same permission | 4/4 | 1,205 | 1,289 | 84 |
| Returned a tool result | 18/18 | 5,398 | 7,208 | 1,810 |
| First call after `/forget` | 0/1 | 0 | 308 | 308 |
| All requests | 34/36 | 9,325 | 12,980 | 3,655 |

The local backend reused all 9,325 eligible matching tokens across 34 eligible calls. That represents **71.84% of all input tokens**. No retained entry expired. [Rights are checked separately](../runtime/README.md) when a user changes permission. The retained prefix cannot grant access.

## Scope

Two independent [scripted controls](scripted.jsonl) matched byte for byte. The [paired trial](paired.jsonl) replayed 36 inputs from 18 questions on the Linux x86-64 alpha.12 controller. The decoder was Qwen2.5-Coder-1.5B-Instruct Q4_K_M on two CPUs. The script controlled the conversation, including tool choices. The local decoder measured actual input evaluation. This experiment cannot predict hosted cache eligibility, invoices or answer quality.

Backend initialization took 5.43 s. The reset pass took 425.83 s and the retained pass 149.29 s. This was one fixed-order pair on a shared machine with concurrent work. Treat durations as descriptive.

Replay with `python3 -EsB scripts/check_release12.py --prefix evidence/alpha12/prefix --require prefix`. The [reader](../../../scripts/audit_prefix.py) verifies the [driver](../../../experiments/local/permission-prefix/preview12.py), pinned inputs, question order, permission changes, reuse counts and sealed trace offline.
