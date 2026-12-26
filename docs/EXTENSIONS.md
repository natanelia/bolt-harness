# Bolt extension packs

A pack gives a reusable name to a read-only program. For example, [source.definition](../examples/addons/source.json) counts non-overlapping literal matches across the selected files. It returns the exact line for one match and the count otherwise. An agent can cite the span or propose a private edit as a separate decision.

## Try it with no account

Run from the root of an extracted Linux or macOS package. In a source checkout, substitute the path to your binary for `./bh`. Both commands read the pack from outside the selected project and stay offline.

```sh
./bh extensions --base examples/checkout --extension examples/addons/source.json --json
./bh code --base examples/checkout --read shop/pricing.py \
  --extension examples/addons/source.json \
  --call source.definition --input '{"query":"def invoice_total"}'
```

The result includes line 4 of `shop/pricing.py`. Add `--json` to inspect the returned source identity, tool name, advisory label and two calls, one search and one exact read. A direct invocation needs the `read` and `extensions` rights. The selected function is resolved before reading project contents. Review the pack yourself before selecting it.

### Compose a program instead

Use `--program` when composing calls yourself. This form also works with alpha.7 and requires `code_mode`. The wrapper calls the extension, so its total is three calls. The `--call` and `--program` choices are mutually exclusive.

```sh
./bh code --base examples/checkout --read shop/pricing.py \
  --extension examples/addons/source.json --input '{"query":"def invoice_total"}' \
  --program 'return await tools.extension({name:"source.definition",input:input});'
```

Both paths accept at most 8 KiB of JSON input and eight tool calls. Neither calls a model. Supply literal application data only. Shell arguments can appear in history or process lists. Run `python3 -ISB scripts/check_call.py ./bh` in the source tree to exercise managed policy, call bounds and unchanged source on a local fixture.

To compare two locations, try [review.pair](../integrations/addons/review-tools/README.md). It can return a calculation and its test in the same observation. Identical literals share a search. A shared line needs just one read.

### Compare two checkouts with the same voucher

Use the [voucher pack](../examples/addons/vouchers.json) to trace two orders with a 3,000-cent voucher. The smaller order should still owe 550 cents for delivery. The 5,000-cent order qualifies for free delivery and should owe 2,000 cents.

```sh
./bh code --bare --base examples/checkout --read shop/pricing.py --read shop/shipping.py --read tests/test_checkout.py --extension examples/addons/vouchers.json --call vouchers.compare
```

Look for match counts `[1, 1, 1, 2]`. The pack uses four searches and three reads to collect the calculation, the delivery threshold and both test cases. Check the source returned in those spans. An unexpected count, path, order or incomplete read leaves the spans empty. The probe only reads files. It cannot establish whether the tests pass.

A tempting fix calls `delivery_fee` with the discounted subtotal. For the smaller cart, that subtotal is zero, so the empty-cart rule erases the delivery charge. For the 5,000-cent cart, it drops to 2,000 and the order loses free delivery. The resulting 2,550 cents would break the second example. Check that the fee still uses the original subtotal.

Try the same review in a scripted session with Python 3.11 or later.

```sh
python3 -ISB scripts/check_vouchers.py ./bh
```

In Windows PowerShell use `py -3 -ISB .\scripts\check_vouchers.py .\bh.exe`. The [exercise](../scripts/check_vouchers.py) selects the [pricing skill](../integrations/addons/review-pricing/SKILL.md) and three read-only files in a temporary checkout. Code Mode spends its eighth call invoking the extension. The session cites the three spans and checks the saved answer with `bh review`. No model or project code runs.

## Use from an agent task

Pass `--extension /path/to/source.json` on `ask`, `fix`, `run` or `chat`. In chat, `/extension PATH` adds a reviewed pack. `/addons` shows the active selection. `/tools` lists the selected packs’ callable names. `/extensions clear` drops packs. `/addons clear` or `/clear` clears all optional selections. Reopening a saved task requires fresh selections.

The model receives the tool name and description. It can request the inventory with `{"op":"discover","name":"addons"}` or invoke the selected function with a JSON string as input. This works without enabling freeform Code Mode.

```json
{"op":"run","name":"extension","input":"{\"name\":\"source.definition\",\"input\":{\"query\":\"def invoice_total\"}}"}
```

## Pack format

Use `schema` set to `bolt.extension/1`, a pack `name` and `tools`. Each tool needs a `name`, a short one-line `description` and a `program` in the [Code Mode subset](CODE_MODE.md). The program receives JSON as `input`. Pack and tool names use lowercase ASCII letters, digits and single separating hyphens, up to 64 bytes. A pack has 1–8 tools and weighs up to 16 KiB. Select up to four packs with a combined size of 24 KiB. During preview Bolt checks every function before listing any part of the pack, including calls in branches that a particular input would skip. For example, if the second function tries to use `tools.mcp`, the message identifies `Extension tool 2`. Mentioning a tool in a string is fine. Input and resource checks still run at invocation.

Extensions can use `tools.workspace`, `tools.search`, `tools.read` and `tools.checks` over the existing approved scope. Calls inside a pack count against the same allowance as the parent program. A pack cannot invoke a second extension or MCP service, start processes, access arbitrary files, request signing or make network calls. Its output is data. The independent checker owns verification. Native plugins and user-supplied executables are outside this preview.

Bolt reads external packs by explicit path, checks their identities again at dispatch and records only the selected names, sizes and content IDs in the receipt. The active provider can receive the description and selected output. Use the managed `extensions` right separately from `code_mode`.
