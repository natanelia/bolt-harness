# Compare a calculation with its test

`review.pair` takes two literal strings. It finds both in the files you select and returns the exact lines when each has one match. The optional [review-boundaries skill](review-boundaries/SKILL.md) asks the agent to explain a failure and name a nearby case a fix should preserve.

## Try it offline

Run from the root of an extracted Linux or macOS alpha.8 package. The included kit is ready to use. For a separate copy, set `KIT` to the absolute path of the directory containing this guide. If you built NymCode from source, run from the repository root and replace `./nymcode` with your binary. Keep it outside the selected project. Review [the pack](review.json) and the skill before selecting them.

```sh
KIT=integrations/addons/review-tools
./nymcode addons --bare --base examples/checkout \
  --extension "$KIT/review.json" --skill "$KIT/review-boundaries/SKILL.md"
./nymcode code --bare --base examples/checkout \
  --read shop/pricing.py --read tests/test_checkout.py \
  --extension "$KIT/review.json" \
  --call review.pair \
  --input '{"first":"return max(","second":"invoice_total(cart, 3000), 550"}'
```

Look for the return expression at `shop/pricing.py:7` and the 550-cent expectation at `tests/test_checkout.py:9`. The commands use no model and run no project code. A line from a test tells you what it expects. You still need a test run to know the outcome.

## Read the result

- `first` and `second` each report `matches` and `truncated`. Searches are case-sensitive and count non-overlapping matches in the selected files. A comment or string can match. Check each line's role before drawing a conclusion.
- `spans` follows input order. A shared line appears once. Identical input strings share one search. Missing, multiple or truncated hits give an empty list without calling `tools.read`. For a narrower result, try more specific literals.
- Use nonempty single-line strings of at most 160 UTF-8 bytes each. The compact result must fit 12 KiB including JSON overhead. Keep sensitive data out of command arguments.

For an agent task, add `--extension "$KIT/review.json" --skill "$KIT/review-boundaries/SKILL.md"` to `./nymcode ask` or `./nymcode chat` with the same source selection. The named tool works without enabling freeform Code Mode. The skill grants no access. Your provider may receive the selected instructions and source, and normal usage charges can apply.

## Check the kit in a temporary project

With Python 3.11+ and the same paths, run the following from your extracted package.

```sh
python3 -ISB "$KIT/check.py" ./nymcode "$KIT"
```

On Windows, use PowerShell in the extracted package root. Adjust `$Kit` for a separate copy.

```powershell
$Kit = '.\integrations\addons\review-tools'
py -3 -ISB "$Kit\check.py" .\nymcode.exe "$Kit"
```

The check covers 14 Python, TypeScript and JavaScript input pairs and two attached sessions with scripted actions. It verifies the source bytes, offsets, citations, host changes and detached receipts, including the blocked request when the caller selects only the skill. It preserves an existing managed policy. A policy that disallows local tools can block the exercise.

The kit was tested with the alpha.8 Linux x86-64 binary. Native macOS and Windows runs are still pending.
