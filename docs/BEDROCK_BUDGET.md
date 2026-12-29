# Shared local estimates for Bedrock

For an ordinary conversation, [choose a profile in chat](BEDROCK_START.md). To pin a priced route, supply `--aws-profile NAME` or an environment bearer key.

Use `--bedrock-budget /private/rates.json` together with `--provider bedrock --allow-metered --region REGION --model MODEL`. The sheet must be outside the source tree. The normal Bedrock route still requires explicit metered consent. **This controls estimated spend only.** Strict invoice ceilings remain unavailable. No rates are downloaded, and no authority comes from the project.

This synthetic example uses invented prices and an illustrative validity period. Replace each field with reviewed terms before use. Times are UTC milliseconds since the Unix epoch. Use a unique, random 32-character lowercase hexadecimal budget ID. The account label is supplied by the operator. NymCode cannot independently identify the AWS principal behind the credential.

On `--from` and `--fork`, NymCode compares the selected credential identity with the parent task's private credential tag and the new selection. A per-task HMAC over the random task ID prevents using the tag as a stable account identifier. The tag stays out of the model context, budget sheet, public receipt and exported patch. Keep the private state directory protected. A tag allows testing a guessed key offline. Use a high-entropy AWS-issued key. A changed key requires a new task, even after rotation on the same account. A budget ID groups estimates across fresh tasks and does not authenticate them.

```json
{
  "schema": "bolt.bedrock-budget/1",
  "budget_id": "0123456789abcdef0123456789abcdef",
  "region": "us-east-1",
  "model": "amazon.example-v1:0",
  "account_label": "fixture",
  "valid_from_ms": 1798070400000,
  "expires_ms": 1798156800000,
  "limit_microusd": 500000,
  "max_input_tokens": 128000,
  "input_microusd_per_million": 1000000,
  "output_microusd_per_million": 2000000,
  "other_microusd_per_request": 10
}
```

Use the model's full documented input limit. Each dispatch reserves the cost of that input plus 4,096 output tokens and the supplied allowance for all other per-request charges. Integer micro-USD estimates round upward once per request. This example reserves 136,202 micro-USD. A response reporting 42 input and 17 output tokens would settle at 86 micro-USD. This is a planning estimate using the supplied terms. Capture any separate reasoning, tool or minimum charges conservatively in the allowance. Do not rely on this calculation for services with unbounded or unknown charges.

The same budget ID in the same private state directory binds a single sheet across invocations, continuations, forks and clients. One active task holds the budget lock. Each ledger has a 4 MiB capacity. NymCode requires at least 1 KiB free for a reservation and its settlement before dispatch. The number of requests that fit depends on their encoded size. A mismatched card, expired window, active writer, unconfirmed usage or failed durability barrier blocks new dispatch. Removing state or using another state directory breaks local accounting. No cross-machine coordination is provided.

Inspect state without a network request.

```sh
nymcode budget 0123456789abcdef0123456789abcdef --json
```

NymCode persists the reservation and the task's effect intent before transmission. A known token count can settle once, even if the proposed action is invalid. A lost reply, usage outside the supplied terms or a response without usage leaves the reservation in place. No automatic retry or refund is available. Investigate the provider records before authorizing further spend. Actual billed charges remain unknown in the receipt.

Early version 1 receipts that predate per-request token metrics can still be read as historical estimates. NymCode checks the ordered journal and totals. Those receipts cannot supply cache details or current verification. Current receipts and version 2 budgets require individual settlement evidence.

## Cache reads, writes and checkpoints

Amazon Bedrock can return [separate cache counters](https://docs.aws.amazon.com/bedrock/latest/userguide/prompt-caching.html) on supported models. NymCode counts Converse input as the sum of ordinary input, cache reads and cache writes. The sum plus output must match the provider total. Incomplete or inconsistent totals cannot authorize a tool action. The JSON receipt shows `ordinary_input_tokens`, `cached_input_tokens`, `cache_write_input_tokens` and `cache_write_reports`. A missing counter stays unknown. `new_input_tokens` includes writes. A provider reporting no reuse has not necessarily received an eligible prompt.

For an account where caching is possible, give the budget a new ID and use `"schema": "bolt.bedrock-budget/2"`. Keep every field from version 1 and merge these cache terms into the same top-level object. These figures illustrate the arithmetic only.

```json
{
  "cache": {
    "read_microusd_per_million": 100000,
    "write_microusd_per_million": 1500000
  }
}
```

Enter positive prices for the selected model and region. Supply a conservative write price covering every applicable retention interval. Each request reserves the full input allowance at the highest of the three rates. Settlement charges each input token once and rounds the whole request upward. With the sample prices, 42 ordinary input tokens, 100 reads, 30 writes and 17 output tokens settle at 141 micro-USD including the fixed allowance. The reservation is 200,202 micro-USD for the example's 128,000 input tokens.

A version 2 budget requires both cache counters even when zero. A version 1 budget can settle reported zero or absent cache counters. Positive usage without both prices, a missing required counter, a mismatched total or a lost response leaves the full planning reservation open. Inspect `nymcode budget` before attempting further paid work. The local ledger cannot establish an actual provider bill.

### Optional explicit caching

A rate sheet alone cannot request a Bedrock cache checkpoint. For supported accounts and models, explicitly select `--bedrock-cache` with `--provider bedrock --allow-metered --bedrock-budget FILE` and a version 2 budget. NymCode places a single default-lifetime checkpoint after the stable tool schema and instructions. It sends the changing goal, paths and observations afterward. This placement requests provider retention of the stable prefix and can incur write fees. Check the model's support, eligibility threshold, retention terms and prices before opting in. NymCode does not pad requests, issue keep-alives or silently retry without the checkpoint. Without that option, the provider may still apply its own implicit caching.

The loopback tests use synthetic prices and counters. They cover ordinary, implicit and explicit request shapes, separate token classes, reservation ceilings and replay. Actual entitlement, cache use and prices depend on your approved account.
