# What four checkout tests missed

A $30 voucher on a $24 cart should leave $5.50 in delivery fees. The [original calculation](../../../examples/checkout/shop/pricing.py) returned zero. Both patches below fixed that example and passed all four [Python tests](../../../examples/checkout/tests/test_checkout.py).

| Patch | Original tests | Extra billing cases |
| --- | ---: | ---: |
| [A · Alternate](../../../tests/checkout-review/alternate.patch) | [4/4](alternate-suite.jsonl) | [16/18](alternate-boundaries.jsonl) |
| [B · Bolt export](checkout.patch) | [4/4](../offline/repair.json) | [18/18](checkout-boundaries.jsonl) |

Patch A caps a voucher only when the customer pays for shipping. It produced a bill of −27¢ for an empty cart with a 27¢ voucher and −4,999¢ for a 5,001¢ order with a 10,000¢ voucher. Patch B caps the discount at the value of the goods before adding delivery. It returned zero in both cases. The [18 extra orders](../../../tests/checkout-review/contract.json) are public development examples derived from the billing rules. Passing them leaves other inputs and human acceptance open.

## What ran

The [recording](report.json) used Bolt 5.0.0-alpha.11 from `364f5ec` on Linux x86-64. The controller SHA-256 was `4b37dfe0025b18390e16cf92760b9e16502f52df1f2b61ee340c7e80d0e2e4fe`. The installed rootless Docker engine reported seccomp and matched the [checkpoint image](../../../docs/RUNNER.md) pinned in the controller.

1. Bolt reproduced `0 != 550` in the checkout suite. A scripted local peer used the pricing skill, source extension, Code Mode and a read-only MCP handbook lookup. It proposed a single private edit. The four tests then passed.
2. After both peers closed, the driver reviewed the recorded task, exported the patch and compared its bytes with the expected one-line fix. A separate `bh check` rechecked the export without a model. Both [receipts](../offline/repair.json) identify the same base, candidate, contract and observations. The working files remained unchanged.
3. Three further checks ran patch A against the suite and both patches against the extra orders. The five tasks ran ten fresh offline Linux guests, one each for the original and candidate in every task. The tests ran inside the guest. For the extra orders the host compared typed return values and checked that arguments stayed unchanged. The replay reconstructs the complete ordered output digests from the fixture.

## One observed repair

| Task | Elapsed | Time to eligible patch | Guest stages | Scripted requests |
| --- | ---: | ---: | ---: | ---: |
| Fix | 13.569 s | 13.567 s | 13.529 s | 5.677 ms |
| Recheck export | 12.815 s | 12.813 s | 12.803 s | None |

The controller used CPUs 0 and 1 while a cross-build shared the host. These single observations include guest work and exclude human review and model inference. They do not establish a speed difference between releases.

The two prompts occupied 4,029 and 4,516 UTF-8 bytes. Serialized requests, including projections and schemas, occupied 7,340 and 7,897 bytes. Replies occupied 358 and 241 bytes. The local fixture reported zero tokens and no cache observations. There were no requests to a provider account. Cache hit rates and real model costs remain unknown.

## Reproduce

From the source root, replay the evidence with Python 3.11 or later. This reads the saved records without starting Bolt, a peer or a guest.

```sh
python3 -EsB scripts/check_pricing11.py --audit evidence/alpha11
python3 -EsB scripts/check_release11.py --checkout evidence/alpha11 --require checkout
```

For a fresh run, set `BH` to the trusted Linux executable above. Install the [matching guest](../../../docs/RUNNER.md) and use a new private output folder. The command runs the local scripts and guest checks, then replays the report.

```sh
run=$(mktemp -d)
python3 -EsB scripts/check_pricing11.py --binary "$BH" --capture "$run/checkout"
python3 -EsB scripts/check_pricing11.py --audit "$run/checkout"
```

New task IDs, private peer endpoints and durations will vary. The checker, export and grades must agree. Offline replay checks consistency and cannot authenticate who produced the files.
