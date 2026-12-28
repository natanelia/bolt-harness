# Does changing permissions interrupt prompt reuse?

On one local Qwen model, **12 of 12 permission changes** kept part of the previous prompt. Those changes reused 2,722 of 3,885 input tokens. The first question after forgetting the conversation reused none. One terminal stayed open throughout. Each scripted request used a newly authenticated connection.

These counts describe the [recorded interaction](paired.jsonl). The selected permission changed which files the model could use. A retained prefix never grants permission. See the [reach and revocation tests](../runtime/README.md) for the separate behavior checks.

| Start of request | Requests with reuse | Reused tokens | All input tokens | Fresh tokens |
| --- | ---: | ---: | ---: | ---: |
| First question | 0/1 | 0 | 308 | 308 |
| Changed permission | 12/12 | 2,722 | 3,885 | 1,163 |
| Reselected the same permission | 4/4 | 1,211 | 1,295 | 84 |
| Follow-up with a tool result | 18/18 | 5,422 | 7,276 | 1,854 |
| First after `/forget` | 0/1 | 0 | 308 | 308 |
| All requests | 34/36 | 9,355 | 13,072 | 3,717 |

## Three ways of counting reuse

- Eligible requests with any reuse reached **100.00%** (34/34).
- Eligible matching tokens reused reached **100.00%** (9,355/9,355).
- Share of all input tokens reused reached **71.57%** (9,355/13,072).

There were 0 expired entries in the retained pass. The first call and the first one after `/forget` are cold boundaries. The final input token is always evaluated. A new tool result or permission must be communicated. A hit on every eligible call can coexist with significant fresh work.

## Method and limits

Two preflights produced identical [scripted controls](scripted.jsonl). A third synthetic Linux session on the [alpha.11 binary](../platforms/README.md) delivered 36 prompts, one shared instruction and schema prefix and two cache identities. The [sequence](../../../experiments/local/permission-prefix/README.md) exercises all 16 ordered permission pairs including four reselections. The controller sent no request solely to change permissions.

The same 36 inputs were measured twice with Qwen2.5-Coder-1.5B-Instruct Q4_K_M, llama-cpp-python 0.3.19 on logical CPUs 0 and 1 of the shared Xeon Platinum 8573C. The first pass reset at every call. The second retained the permitted prefix. Each invocation decoded one discarded token. Scripted decisions drove all work. No production API, subscription, billing or model answer quality was tested.

The backend took 9.78 s to initialize. Total call durations were 663.01 s cold and 141.32 s with retention. Manual resets were outside those intervals. Other guest, browser and validation work shared the machine. Timing is diagnostic because order was fixed and no user pauses were included.

## Replay without a model

Use Python 3.11 or later in a trusted source checkout. The [release reader](../../../scripts/audit_prefix.py) checks both records, binds the observed input lengths and permissions to the control, and validates the token counts without launching a client or decoder.

```sh
python3 -EsB scripts/check_release11.py --prefix evidence/alpha11/prefix --require prefix
```
