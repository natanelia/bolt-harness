# Two green patches and the cases that separate them

A $30 voucher on $24 of goods should leave the $5.50 delivery fee intact. The [example checkout](../../../examples/checkout/shop/pricing.py) returned zero. The [one-line patch](checkout.patch) applies the voucher to the merchandise, floors that amount at zero and adds the delivery fee based on the original subtotal.

## What happened on Linux x86-64

The [agent run](../offline/repair.json) selected a skill, a named extension, Code Mode and one read-only MCP lookup. A scripted local provider supplied two decisions. The agent reproduced `0 != 550` in the frozen unit suite and changed one private expression. The first eligible candidate took 16.577 seconds. The task finished in 16.581 seconds. A separate `bh check` took 11.461 seconds and confirmed the same base, patch, candidate and four results without a provider. No assertion was skipped. The checkout stayed unchanged.

A [different patch](../../../tests/checkout-review/alternate.patch) also met the four tests. It returned the shipping fee when a voucher covered the goods **and shipping was payable**. That left an unguarded subtraction when the fee was zero.

| Evidence from fresh guests | Original suite | Additional examples |
| --- | ---: | ---: |
| [Exported patch](checkout.patch) | [4/4](../offline/repair.json) | [18/18](checkout-boundaries.jsonl) |
| [Alternative](../../../tests/checkout-review/alternate.patch) | [4/4](alternate-suite.jsonl) | [16/18](alternate-boundaries.jsonl) |

The [additional contract](../../../tests/checkout-review/contract.json) compares returned values and preserved arguments outside the guest. Both implementations must leave an empty order at zero with a 27-cent voucher. The alternative returned −27 cents. With three items at 1,667 cents, shipping is free and a 10,000-cent voucher should yield zero. The alternative computes −4,999 cents.

The four original tests ran in process inside the guest. The separate examples are development cases that were already known. Neither result establishes performance on unseen tasks. Each time above describes one run on a host also building other targets. No paid request was made. Human acceptance remains pending.

## Replay offline

Run from a complete source or CLI package using Python 3.11 or later. The audit reconstructs the exact patch, checks both receipts, and checks each trace against the recorded binary and fixture identities. It does not launch Bolt or the guests.

```sh
python3 -EsB scripts/check_pricing8.py --audit evidence/alpha8/pricing
```

To collect fresh observations, use the measured Linux x86-64 binary with the [matching guest](../../../docs/RUNNER.md). Choose a new output directory. The run starts six guests for three independent comparisons.

```sh
python3 -EsB scripts/check_pricing8.py ./bh --out pricing-new
python3 -EsB scripts/check_pricing8.py --audit pricing-new
```
