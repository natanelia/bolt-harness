# Your first Bolt investigation

**Why did a voucher erase the shipping charge?** Give Bolt two files from the bundled checkout and check its answer against the arithmetic. You can stop after the offline steps.

Open a terminal at the root of a [verified single-platform package](../README.md#choose-a-build). Use `./bh` on Linux or macOS. In Windows PowerShell replace it with `.\bh.exe`. You can investigate without a guest, Codex CLI or an API key.

## Inspect the evidence offline

```sh
./bh doctor
./bh tui --base examples/checkout --read shop/pricing.py --read shop/shipping.py
```

At Bolt’s prompt, enter **one line at a time**. A plain question starts a provider task. These commands stay local.

```text
/view shop/pricing.py:4-7
/view shop/shipping.py:1-7
/skill integrations/addons/review-pricing/SKILL.md
/extension examples/addons/source.json
/code-mode on
/tools
/addons clear
/show
/exit
```

The [skill](SKILLS.md) gives review advice. The [extension](EXTENSIONS.md) adds `source.definition`. [Code Mode](CODE_MODE.md) lets an agent combine up to eight read-only calls in a restricted JavaScript program. `/tools` shows the selections. `/addons clear` drops them while keeping both file grants. The skill and pack live outside the project, relative to the directory where you started Bolt.

**Check the arithmetic.** Two items at 1,200 cents each incur 550 cents of delivery. With a 3,000-cent voucher, [line 7](../examples/checkout/shop/pricing.py#L7) computes `max(0, 2400 + 550 - 3000)`, or **0**. The [merchandise-only rule](../examples/checkout/shop/pricing.py#L5) leaves **550** due. You can see the discrepancy without running the project.

### Optional offline agent and MCP

On Linux or macOS with Python 3.11+ and local Unix sockets, try all three selections plus an MCP handbook lookup.

```sh
python3 -EsB scripts/check_agent_addons.py ./bh
```

This demo uses scripted decisions, a temporary fixture policy and a trusted launcher for one approved call. Look for `selected answered` and `no_grants blocked`. The second run deliberately withholds the tools. On Windows, try the [MCP server demo](MCP_QUICKSTART.md#try-it-without-changing-a-client-profile) instead. The [client](MCP_CLIENT.md) currently needs Unix sockets.

## Optional live question with ChatGPT

Use a private interactive terminal. This step requires a ChatGPT account with access to an eligible model. Bolt signs in directly through your browser. Choose your account and workspace, then review the plan permission. Enter your ChatGPT password only in the browser. If Bolt asks for a vault passphrase, create a separate local one.

```sh
./bh login
./bh login status
./bh models
```

Status is local. The model catalog contacts OpenAI without requesting inference. If the default model `gpt-6.2-sol` is absent, choose an approved visible ID with `--model` on the next command. [Sign-in and model visibility](CHATGPT.md) cannot guarantee inference access or quota.

```sh
./bh tui --base examples/checkout --provider chatgpt --account default --read shop/pricing.py --read shop/shipping.py --focus 'shop/pricing.py:4-7,shop/shipping.py:1-7' --max-decisions 3
```

Type `/show` to check the profile alias, requested model and file grants. **Login unchecked** means this preview is local. Use `/tools` to confirm that the fresh terminal has no add-ons selected. The focus ranges supply opening excerpts. Both complete files are readable. **Only submit if you approve sending your question, paths and source excerpts to OpenAI.** A task can consume [subscription quota or credits](https://chatgpt.com/settings/usage). The three-decision limit cannot cap charges.

```text
/ask Why do two 1200-cent items with a 3000-cent voucher cost zero? Cite both files and give the amount due under the documented rule.
```

Wait for the outcome. Use `/review` to inspect the answer and citations, then `/why` for the evidence and timing. Compare the answer with **0 vs 550** above. This is a read-only investigation. A [checked repair](ADDONS.md#check-a-private-fix) requires separate permissions and a Linux guest. Leave with `/exit`. To end the login too, run `./bh logout` in your shell.
