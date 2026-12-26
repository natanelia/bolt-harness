# What four passing tests missed

26 December 2026 · Linux x86-64 · [Interactive comparison](../../../website/checkout.html)

The merchant allows vouchers to discount merchandise. Shipping is 550 cents on orders worth 1 to 4,999 cents before discount. Higher subtotals and zero-value orders ship free.

The [exported patch](../offline/checkout.patch) applies the discount to goods, floors the remaining balance at zero and then adds shipping. We also supplied a [different patch](../../../tests/checkout-review/alternate.patch) that protects a shipping fee when it exists. Both pass the four existing tests. The second patch can still turn a checkout into a negative bill.

| Check | Alternate patch | Exported patch |
| --- | --- | --- |
| [Existing Python tests](../../../examples/checkout/tests/test_checkout.py) | [4/4](alternate-suite.jsonl) | [4/4](../offline/repair.json) |
| [Additional function examples](../../../tests/checkout-review/contract.json) | [16/18](alternate-boundaries.jsonl) | [18/18](checkout-boundaries.jsonl) |

## The two disagreements

All values are in cents.

| Order | Voucher | Shipping | Expected | Alternate | Export |
| --- | ---: | ---: | ---: | ---: | ---: |
| Empty | 27 | 0 | 0 | −27 | 0 |
| Merchandise worth 5,001 | 10,000 | 0 | 0 | −4,999 | 0 |

The [additional cases](../../../tests/checkout-review/README.md) were drafted from the billing rules without seeing the patch. The alternate was drafted separately before its author saw the new contract. Eight of the expected totals change from the faulty implementation and ten stay the same. These are proposed development regressions awaiting human review. Neither author is an independent human grader.

The existing suite uses an in-process Python test adapter. The new contract checks ordered return values and unchanged arguments. Each `bh check` compares the selected base and candidate in separate guests. The [audit](../../../scripts/check_pricing_boundaries.py) binds each observation to the expected file selection, revision, contract, checker and exact patch bytes. The table on the website reconstructs all 18 results from the expected rows and the two disagreements and verifies them against the observation digests. The reported failures are preserved in the raw events.

This is a deliberate example of a weak contract. A patch that satisfies the first set of requirements can still miss a nearby boundary. The original result remains tied to its original test inventory. The later result uses a separate task and contract. No application, commit, provider request or negotiated permission change occurred during rechecking.

## Reproduce

From a complete package, audit the [saved three-run report](report.json) offline with Python 3.11+.

```sh
python3 -EsB scripts/check_pricing_boundaries.py --audit evidence/alpha7/pricing
```

For a new run use a Linux x86-64 single-platform package with the [matching offline guest](../../../docs/RUNNER.md) installed. Choose an unused output folder. The runner retains the traces of the original suite with the alternate patch and both patches with the new contract. Each of these tasks starts two fresh guests. Its last check also reuses the same candidate ID as the [original checkout session](../offline/README.md).

```sh
python3 -EsB scripts/check_pricing_boundaries.py ./bh --out ../new-pricing-results
```
