# Try all four add-ons in one checkout review

Can a voucher pay for shipping? In the [checkout example](../examples/checkout/shop/pricing.py#L7), a 3,000-cent voucher wipes out both the 2,400-cent purchase and 550 cents of shipping. The checkout returns **0**. The customer should still owe **550 cents**.

**Try it on Linux, macOS or Windows.** [Compare two orders with the same voucher](EXTENSIONS.md#compare-two-checkouts-with-the-same-voucher) using `vouchers.compare`. Select three files to see the calculation, delivery rule and two tests in one result. The 5,000-cent order keeps free delivery and should cost 2,000 cents. This lookup runs no tests and needs no account, Python or MCP connection.

## Run the agent offline

Use Python 3.11+ on Linux or macOS and run this demo from the root of a trusted single-platform developer package. The smaller portable app omits `scripts/check_agent_addons.py`. In a [source checkout](BUILD.md), replace `./nymcode` with your executable path, such as `./target/quick/nymcode`. This demo uses local Unix sockets, scripted model decisions and temporary copies of the example files. You need no account, model download or guest.

The three demo scripts below set a temporary managed policy for the bundled fixture. Use the manual commands to check which selections your own policy permits.

```sh
python3 -EsB scripts/check_agent_addons.py ./nymcode
```

Expect `selected answered and independently reviewed`, then `no_grants blocked and independently reviewed`. The [demo](../scripts/check_agent_addons.py) reopens both receipts with `nymcode review`. The second run confirms that a model request cannot enable an unselected tool. It makes zero MCP calls.

In the first run the agent gets two decisions. It gathers evidence in the first and answers with citations to lines 4 and 7 in the second.

| Selection | What it contributes |
| --- | --- |
| [Skill](../integrations/addons/review-pricing/SKILL.md) | Asks the agent to identify what the discount applies to and cite the calculation. |
| [Code Mode](CODE_MODE.md) | Combines the handbook lookup, named extension and exact line read in one read-only program. |
| [Extension](../examples/addons/source.json) | `source.definition` finds the unique function definition and reads its source span. |
| [MCP client](MCP_CLIENT.md) | Calls the local handbook once with the [approved shipping question](../integrations/addons/handbook.json). The reply is advice. |

The [saved result](../evidence/alpha10/offline/agent-addons.json) counts five calls. NymCode checks the handbook, invokes `source.definition` and reads the formula on line 7. The extension itself uses two more calls to find and read the definition.

Why use a smaller extension here? A successful `vouchers.compare` uses seven calls directly. Calling it through `tools.extension` uses all eight calls in a Code Mode program. Request the handbook in a separate action if you need both.

To exercise the full terminal interaction on Linux, the following script opens a temporary terminal, submits the same investigation to the local peer and compares `/review` with a separate `nymcode review`. It checks each of the two citations and confirms that the journal records one settled handbook lookup.

```sh
python3 -EsB scripts/check_chat_agent_addons.py ./nymcode
```

## Check what the first tests missed

[Compare the exported patch with a different implementation](../website/checkout.html). Both passed the four original tests. Only the export held the total at zero for an empty order with a voucher and an oversized voucher on a free-shipping order. [Alpha.10 reproduced both outcomes](../evidence/alpha10/pricing/README.md) using the same 18 cases as [alpha.7](../evidence/alpha7/pricing/README.md) and [alpha.9](../evidence/alpha9/pricing/README.md).

## Inspect the same selection yourself

Preview the four choices without contacting a service. The preview grants nothing to later commands. The next command selects just the extension and one file. Look for `invoice_total` on line 4 and the span `s1`.

```sh
./nymcode addons --base examples/checkout --code-mode \
  --skill integrations/addons/review-pricing/SKILL.md \
  --extension examples/addons/source.json --mcp-server integrations/addons/handbook.json
./nymcode code --base examples/checkout --read shop/pricing.py \
  --extension examples/addons/source.json \
  --call source.definition --input '{"query":"def invoice_total"}'
```

Open native chat with the skill, Code Mode and extension. This command selects no account and attaches no MCP connection.

```sh
./nymcode chat --bare --base examples/checkout --read shop/pricing.py --code-mode \
  --skill integrations/addons/review-pricing/SKILL.md --extension examples/addons/source.json
```

Type `/show` and look for **no account selected**. Use `/tools` to see `source.definition`. Try `/addons clear`, then `/view shop/pricing.py` to confirm the file remains selected. Leave with `/exit`.

For a [live ChatGPT question](FIRST_AGENT.md#optional-live-question-with-chatgpt), start a fresh session and select the account and add-ons you want. Submitting a question can send selected instructions, source and tool results to your provider and consume quota.

Keep reviewed [skills](SKILLS.md) and [extension packs](EXTENSIONS.md) outside the selected project. They grant no file access.

## Compare a line with its test

The package includes the optional [review kit](../integrations/addons/review-tools/README.md). Supply two literals, such as one expression from the implementation and one from the regression test. The extension returns both exact spans only when each literal has one visible match. Its offline check also tries an ambiguous term, a missing file grant and the skill without the extension.

## Connect MCP in either direction

**NymCode as client.** On Linux and macOS, a trusted launcher supplies a Unix socket pair via `NYMCODE_MCP_FD` for one fixed, read-only, non-billable call. A profile alone cannot start a server. A trusted launcher can [check the profile](MCP_CLIENT.md) with `nymcode mcp-probe --base PROJECT --mcp-server PROFILE.json --json` before a task. Use a fresh connection for the task. Try the [reference launcher](../integrations/addons/library/README.md) with your own rule.

**NymCode as server.** Use the [MCP stdio server](MCP_QUICKSTART.md) to give another CLI access to NymCode on Linux, macOS or Windows. In PowerShell, preview the three local choices and try the read-only server exchange without changing a client profile.

```powershell
.\nymcode.exe addons --base examples/checkout --code-mode --skill integrations/addons/review-pricing/SKILL.md --extension examples/addons/source.json
py -3 -IS .\integrations\mcp\checkout.py .\nymcode.exe
```

## Check a private fix

This step requires Linux x86-64, rootless Docker and the [matching checkpoint guest](RUNNER.md#install-the-separate-guest). The Linux x86-64 preview archive already includes the matching controller. If you built from source, enable the checkpoint profile with `cargo build --locked --offline --profile quick --features checkpoint --bin nymcode` and use `./target/quick/nymcode` in the command below.

From the extracted package root, run the repair with the same four selections.

```sh
python3 -EsB scripts/check_addon_repair.py ./nymcode
```

`nymcode fix` reproduces [the failing assertion](../examples/checkout/tests/test_checkout.py#L9), then changes one private expression so the voucher applies before shipping. All four tests must pass. The demo exports the patch to temporary storage and runs `nymcode check` without a model. Both [receipts](../evidence/alpha10/offline/repair.json) must agree on the revision, assertion and full test inventory. The original checkout stays untouched.
