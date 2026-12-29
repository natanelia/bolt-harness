# Checkout regression cases

These 18 proposed development cases await human review. Their expected totals
come from the billing rules. Eight totals change and ten stay the same. All
inputs differ from the bundled checkout examples.

Shipping costs 550 cents when the original merchandise total is 1 through
4,999 cents and zero otherwise. The old calculation lets an unused voucher
balance pay for shipping. The proposed calculation stops the discount when
merchandise reaches zero.

For example, the mixed order totals `3 × 325 + 2 × 51 = 1,077` cents.
A 1,078-cent voucher used to leave 549 cents due. The customer should still
owe all 550 cents of shipping. Nearby cases vary the voucher by one cent
around both the merchandise total and the full invoice. Another group holds
the voucher at 5,000 cents while the order crosses the free shipping threshold.

After reviewing the expectations, check a patch separately from the repository
root with the [function contract](../../docs/CONTRACTS.md#typed-function-examples).

```sh
nymcode check --base examples/checkout --scope shop \
  --contract tests/checkout-review/contract.json --patch PATH_TO_PATCH
```
