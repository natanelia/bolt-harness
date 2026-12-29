# A voucher must leave shipping intact

A customer applies a $30 voucher to a $24 cart. The original code returns zero. Shipping still costs $5.50. The [private patch](checkout.patch) discounts the merchandise first and adds the delivery fee afterwards.

| Candidate | Original checks | Expanded checks |
| --- | ---: | ---: |
| [Plausible alternative](alternate-suite.jsonl) | 4/4 | [16/18](alternate-boundaries.jsonl) |
| [Private repair and independent recheck](../offline/repair.json) | 4/4 | [18/18](checkout-boundaries.jsonl) |

The weaker contract accepts both candidates. Extra examples distinguish them. Each candidate retained its identity across both contracts. Bolt ran the scripts in fresh offline Linux guests with a scripted model peer. The checkout stayed unchanged. The result covers these examples and leaves human review open.

[Report](report.json) · [Replay driver](../../../scripts/check_pricing12.py)

Run `python3 -EsB scripts/check_pricing12.py --audit evidence/alpha12`. Replay checks all five receipts, the patch bytes, the source and checker identities, the recorder and the independent grader without contacting a provider.
