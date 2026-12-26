# Does a voucher cover shipping?

A $30 voucher on $24 of goods should leave a $5.50 delivery fee. The [checkout](../../../examples/checkout/shop/pricing.py) charged nothing. The [exported patch](checkout.patch) applies the voucher to goods, caps the discount at the subtotal and adds the shipping fee calculated from the original order.

The [agent run](../offline/repair.json) combined a skill, a named extension, Code Mode and one read-only MCP call. A scripted local provider supplied two decisions. Bolt reproduced `0 != 550` in the frozen test suite and changed one private expression. The first eligible candidate took 15.037 s. The task finished in 15.041 s. The independent `bh check` run on the exported diff took 14.115 s with no model. It confirmed the same source, candidate and four tests. Both runs left the checkout alone.

| Patch | Original tests | Additional examples |
| --- | ---: | ---: |
| [Bolt export](checkout.patch) | [4/4](../offline/repair.json) | [18/18](checkout-boundaries.jsonl) |
| [Alternative](../../../tests/checkout-review/alternate.patch) | [4/4](alternate-suite.jsonl) | [16/18](alternate-boundaries.jsonl) |

The alternative assumes that a voucher which covers all the goods leaves just the delivery fee whenever shipping costs money. It still subtracts the full voucher when delivery is free. The [additional contract](../../../tests/checkout-review/contract.json) includes an empty order with a 27-cent voucher and three items at 1,667 cents with a 10,000-cent voucher. Both should cost zero. The alternative returned −27 and −4,999 cents respectively.

The four original assertions ran in the guest. The extra cases compare returned values and preserved arguments outside the guest. These are known development cases. The timings describe one run of each path on Linux x86-64. No inference service was charged and human review remains pending.

## Recheck the records

From the full source or CLI package, run the offline audit with Python 3.11+. It reconstructs the patch and checks the saved receipts and traces without starting a guest.

```sh
python3 -EsB scripts/check_pricing9.py --audit evidence/alpha9/pricing
```

To collect a fresh set, use the matching Linux x86-64 binary, the [offline guest](../../../docs/RUNNER.md) and a new directory. These three comparisons use six fresh guests.

```sh
python3 -EsB scripts/check_pricing9.py --binary ./bh \
  --sha256 32743f7a5543e86037a1ee50c8d85c852771524986ae86a5d9d402ec4fc8451c \
  --repair evidence/alpha9/offline/repair.json --out pricing-new
python3 -EsB scripts/check_pricing9.py --audit pricing-new
```
