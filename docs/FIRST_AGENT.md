# Your first NymCode investigation

**Why did a voucher erase the shipping charge?** Give NymCode two files from the bundled checkout and check its answer against the arithmetic. You can stop after the offline steps.

Open a terminal at the root of a [verified single-platform package](../README.md#choose-a-build). Use `./nymcode` on Linux or macOS. In Windows PowerShell replace it with `.\nymcode.exe`. You can investigate without a guest, Codex CLI or an API key.

## Inspect the evidence offline

```sh
./nymcode doctor
./nymcode tui --bare --base examples/checkout --read shop/pricing.py --read shop/shipping.py
```

Look for **no account selected**. With `--bare` and no `--account`, even an accidental question cannot use your saved ChatGPT profile. Enter **one line at a time** at NymCode’s prompt.

```text
/view shop/pricing.py:4-7
/view shop/shipping.py:1-7
/exit
```

**Check the arithmetic.** Two items at 1,200 cents each incur 550 cents of delivery. With a 3,000-cent voucher, [line 7](../examples/checkout/shop/pricing.py#L7) computes `max(0, 2400 + 550 - 3000)`, or **0**. The [merchandise-only rule](../examples/checkout/shop/pricing.py#L5) leaves **550** due. You can see the discrepancy without running the project.

## Try the tools offline

[Compare two orders with the same voucher](EXTENSIONS.md#compare-two-checkouts-with-the-same-voucher). One extension call returns excerpts from both files and the two test cases. Check the second order too. It qualifies for free delivery before the discount.

To see a scripted agent cite its evidence, [run the checkout demo](ADDONS.md#run-the-agent-offline) on Linux or macOS. It combines a skill, Code Mode, an extension and one MCP lookup. On Windows, try the [MCP server demo](MCP_QUICKSTART.md#try-it-without-changing-a-client-profile).

## Optional live question with ChatGPT

Use a private interactive terminal. This step requires a ChatGPT account with access to an eligible model. NymCode signs in directly through your browser. Choose your account and workspace, then review the plan permission. Enter your ChatGPT password only in the browser. If NymCode asks for a vault passphrase, create a separate local one.

```sh
./nymcode login
./nymcode login status
./nymcode models
```

Status is local. The model catalog contacts OpenAI without requesting inference. If the default model `gpt-6.2-sol` is absent, choose an approved visible ID with `--model` on the next command. [Sign-in and model visibility](CHATGPT.md) cannot guarantee inference access or quota.

```sh
./nymcode tui --base examples/checkout --provider chatgpt --account default --read shop/pricing.py --read shop/shipping.py --focus 'shop/pricing.py:4-7,shop/shipping.py:1-7' --max-decisions 3
```

Type `/show` to check the profile alias, requested model and file grants. **Login unchecked** means this preview is local. Use `/tools` to confirm that the fresh terminal has no add-ons selected. The focus ranges supply opening excerpts. Both complete files are readable. **Only submit if you approve sending your question, paths and source excerpts to OpenAI.** A task can consume [subscription quota or credits](https://chatgpt.com/settings/usage). The three-decision limit cannot cap charges.

```text
/ask Why do two 1200-cent items with a 3000-cent voucher cost zero? Cite both files and give the amount due under the documented rule.
```

Wait for the outcome. Use `/review` to inspect the answer and citations, then `/why` for the evidence and timing. Check both citations against line 7 of each file. The checkout subtracts the voucher after adding delivery, so it charges **0** instead of **550 cents**. This is a read-only investigation. A [checked repair](ADDONS.md#check-a-private-fix) requires separate permissions and a Linux guest. Leave with `/exit`. To end the login too, run `./nymcode logout` in your shell.
