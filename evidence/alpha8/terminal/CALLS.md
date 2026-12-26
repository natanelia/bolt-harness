# When a tool can finish the lookup

The following are two separate Linux x86-64 experiments on the [alpha.8 release](../platforms/builds.jsonl). Both balance which route runs first across 100 measured pairs after a warm-up. They use local inputs and a warm filesystem cache. The timings include no paid inference or network round trip.

## A named extension with no model

The same reviewed `source.definition` extension looked up `def invoice_total`. Each launch had to return line 4 of [pricing.py](../../../examples/checkout/shop/pricing.py) on the exact same revision and leave the temporary source and state unchanged. The [benchmark](../../../scripts/bench_direct_call.py) independently reconstructs the terminal event before comparing its bytes.

| Invocation | Internal calls | Process median | Process p95 |
| --- | ---: | ---: | ---: |
| `--call source.definition` | 2 | 3.64 ms | 5.95 ms |
| Code Mode wrapper | 3 | 3.82 ms | 7.69 ms |

Direct invocation took less wall time in 52 of 100 pairs. The median paired difference was 0.10 ms in its favor. The result establishes a smaller call count, with insufficient evidence for a repeatable speed advantage. Both timings run from starting a new process to collecting its output and exit. [Raw pairs](direct-call.json)

## Search, follow the hit and cite the region

An attached session found a TypeScript region by its two markers and then returned the exact source between them. The controller approved the same source, allowed Code Mode on both paths, checked the same citation and finished the same task. The [driver](../../../scripts/bench_code_mode.py) counts the finishing decision. Byte counts cover only tool requests, observations and subsequent prompts. They exclude initial setup, the final action and the receipt.

| Route | Decisions | Tool request + reply bytes | Tool median | Full process median | Full process p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Two inspections | 3 | 123 + 1,467 | 1.96 ms | 13.24 ms | 18.63 ms |
| Code Mode | 2 | 278 + 804 | 1.80 ms | 12.67 ms | 19.28 ms |

Code Mode replaced one decision and removed 508 of 1,590 tool-phase bytes, a 32% reduction. The median of the paired full-process differences was 0.17 ms slower with Code Mode. This differs from subtracting the two group medians because ranks can change between arms. The process result is inconclusive. These byte counts describe the attached local protocol. Provider tokens, user review time and total billed cost require their own measurements. [Raw pairs](code-mode.jsonl)

## Recompute the summaries offline

```sh
python3 -ISB scripts/bench_direct_call.py --audit evidence/alpha8/terminal/direct-call.json
python3 -EsB scripts/bench_code_mode.py --audit evidence/alpha8/terminal/code-mode.jsonl
```

To repeat on Linux x86-64 with the measured alpha.8 executable, start with fresh output paths.

```sh
python3 -ISB scripts/bench_direct_call.py ./bh --pairs 100 --out direct-new.json
python3 -EsB scripts/bench_code_mode.py ./bh --pairs 100 --out program-new.jsonl
```
