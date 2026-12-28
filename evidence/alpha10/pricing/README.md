# What the checkout tests missed

A $30 voucher covers a $24 cart. The [original calculation](../../../examples/checkout/shop/pricing.py) deducted the voucher from the shipping fee too. Bolt changed a single expression so the customer still pays $5.50 for delivery. A second repair handled this example but allowed a negative bill with free shipping.

| Patch | Original four Python tests | Eighteen billing examples |
| --- | ---: | ---: |
| [Agent export](checkout.patch) | [4/4](../offline/repair.json) | [18/18](checkout-boundaries.jsonl) |
| [Alternative](../../../tests/checkout-review/alternate.patch) | [4/4](alternate-suite.jsonl) | [16/18](alternate-boundaries.jsonl) |

The additional [contract](../../../tests/checkout-review/contract.json) has a different identity. A client can reproduce the original 4/4 and still see why the new evidence changed the decision. For example, a 10,000-cent voucher on a 5,001-cent order with free delivery must produce a bill of zero. The alternative returned −4,999 cents. The first four tests execute in the guest. The additional cases compare values and preserved arguments outside the guest.

## From report to export

On Linux x86-64, a scripted local peer used a skill, a named extension, Code Mode and a read-only MCP handbook call. Bolt reproduced `0 != 550` before editing a private file. Review and export ran after both peers closed. A model-free check of the exported patch produced the same original contract, revision, failing assertion and final evidence. No checkout files changed. These are known development examples. Review here is a mechanical check of the exported expression. Human acceptance and independent unseen grading remain open.

| One observed task | Elapsed | Time to eligible patch | Guest stages | Scripted requests |
| --- | ---: | ---: | ---: | ---: |
| Fix | 10.521 s | 10.518 s | 10.482 s | 4.022 ms |
| Check the export | 8.179 s | 8.177 s | 8.160 s | None |

These timings include fresh guest work. They exclude human review and real model inference. Other offline validation and a build shared the host. A single observation identifies the main cost on this path. It cannot establish a speed difference between versions.

The [paired receipts](../offline/repair.json) include controller counters and sizes measured at the peer. Two prompts contained 4,029 and 4,516 UTF-8 bytes. The corresponding serialized requests occupied 7,340 and 7,897 bytes. Replies occupied 358 and 241 bytes. The 15,237-byte request total includes the projections and schemas. The local fixture reported zero input and output tokens. Cache coverage was zero and cache hits remain unknown.

An initial capture and a diagnostic repeat reached a receipt with unrecognized counters and stopped before delivery. The older audit schema had no transport or cache fields. This recording came from a new capture after the audit was extended to check both. Missing sizes or invented cache hits now fail replay.

## Reproduce

Run the offline check from the repository root with Python 3.11 or later.

```sh
python3 -EsB scripts/check_release10.py --checkout evidence/alpha10 --require inputs checkout
```

For a new run set `BH` to the trusted recorded Linux executable and `RUN` to an existing private directory. Install the [matching guest](../../../docs/RUNNER.md). The driver requires an unused folder for its output and may take a few minutes.

```sh
python3 -EsB scripts/check_pricing10.py --binary "$BH" --capture "$RUN/checkout"
python3 -EsB scripts/check_pricing10.py --audit "$RUN/checkout"
```
