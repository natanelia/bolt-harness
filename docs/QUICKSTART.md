# Try NymCode offline

**Can a voucher pay for shipping?** Trace the bundled checkout without an account, a model or a guest. NymCode reads the example as text.

From the root of a [verified single-platform package](../README.md#choose-a-build), use `./nymcode` on Linux or macOS and `.\nymcode.exe` in Windows PowerShell.

For a guided look at chat, [follow the three terminal screens](../evidence/alpha12/access/README.md). To try it in your own chat, [connect a model](TERMINAL_GOALS.md#connect-chatgpt) before opening `/permissions`. The local exercises below work while signed out.

## Find the function

```sh
./nymcode addons --base examples/checkout --skill integrations/addons/review-pricing/SKILL.md --extension examples/addons/source.json --code-mode
```

The [skill](SKILLS.md) `review-pricing` gives advice. The [extension](EXTENSIONS.md) lists `source.definition`. Add `--json` to see the expected input in `result.tools`. The preview reads the skill and pack without opening checkout source or enabling them for later commands.

Keep `--base examples/checkout` so the skill and pack stay outside the project. On `nymcode code`, `--read shop/pricing.py` selects one file inside that project.

**Linux and macOS**

```sh
./nymcode code --base examples/checkout --read shop/pricing.py --extension examples/addons/source.json --call source.definition --input '{"query":"def invoice_total"}'
```

**Windows PowerShell** · Keep this on one line. `--%` lets the executable receive the quoted JSON.

```powershell
.\nymcode.exe --% code --base examples/checkout --read shop/pricing.py --extension examples/addons/source.json --call source.definition --input "{\"query\":\"def invoice_total\"}"
```

Look for `invoice_total` on line **4**. Change the query to `merchandise` to get `"matches": 4`. The tool counts two occurrences on line 7 and one each on lines 5 and 6. It returns a line only for a single match.

## Read the calculation

Use [Code Mode](CODE_MODE.md) to compare the rule with the calculation in one command. The extension finds the rule. The next call reads line 7 from the file it found. In PowerShell replace `./nymcode` with `.\nymcode.exe` and keep the double quotes around the program.

```sh
./nymcode code --base examples/checkout --read shop/pricing.py --extension examples/addons/source.json --program "
  const rule = await tools.extension({name:'source.definition',input:{query:'Vouchers are for'}});
  const total = await tools.read({path:rule.path,start:7,end:7});
  return {rule:rule,total:total};
"
```

Look for two read-only spans. The rule on line **5** limits vouchers to merchandise. The total on line **7** includes delivery.

```python
return max(0, merchandise + delivery_fee(merchandise) - voucher_cents)
```

The [calculation](../examples/checkout/shop/pricing.py#L7) subtracts the voucher **after** adding shipping. With 500 cents of goods, 550 cents of delivery and a 750-cent voucher, the code charges 300 cents. The [function’s documented policy](../examples/checkout/shop/pricing.py#L5) leaves all 550 cents of delivery payable.

To find both functions without knowing their line numbers, [group the searches for `invoice_total` and `delivery_fee`](CODE_MODE.md#group-independent-searches). Each term keeps its own results and costs one of the eight calls.

## Try the terminal UI

Start `./nymcode tui --bare --base examples/checkout` in a terminal, or `.\nymcode.exe tui --bare --base examples/checkout` in PowerShell. `tui` is an alias for `chat`. Check that the welcome line shows **no account selected**. This keeps your saved ChatGPT profile out of the tour.

Enter each line separately at NymCode’s prompt. All these commands stay local. `/read` and `/view` use paths relative to the project. `/skill` and `/extension` use paths relative to where you launched NymCode, outside the project.

```text
/read shop/pricing.py
/skill integrations/addons/review-pricing/SKILL.md
/extension examples/addons/source.json
/code-mode on
/tools
/view shop/pricing.py:7
/addons clear
/show
/clear
/exit
```

Look for `review-pricing`, `source.definition` and `Code Mode`, then the voucher calculation. After `/addons clear`, `/show` still lists `shop/pricing.py`. Use `/clear` to remove the file selection too.

[Try a two-file investigation](FIRST_AGENT.md) when you are ready to check the result against a second file. Once you select an account, a plain question starts an agent task. Your provider can receive the selected guidance, source and tool results and may charge for the request. To add an MCP tool to chat on Linux or macOS, start a fresh chat with the [reference launcher](../integrations/addons/library/README.md#use-it-in-your-terminal). `/mcp` shows the selected tool and whether its single call is spent.

## Find a session again

```sh
./nymcode session new --base examples/checkout --state demo-state
./nymcode sessions --base examples/checkout --state demo-state
```

Look for the new ID and **0 turns**. These commands create a checkpoint in `demo-state` without starting an agent task. [History](SESSIONS.md) filters the store’s newest 50 checkpoints by project. Reopen with the same `--base` and `--state`. Reopening restores no permissions.

## Try MCP in both directions

Both demos use temporary state. The server demo needs Python 3.9+ and the handbook demo needs Python 3.10+.

| Direction | Linux and macOS | Windows PowerShell |
| --- | --- | --- |
| [NymCode serves four read-only tools](MCP_QUICKSTART.md) over standard input and output | `python3 -IS integrations/mcp/checkout.py ./nymcode` | `py -3 -IS .\integrations\mcp\checkout.py .\nymcode.exe` |
| [NymCode queries a local handbook](MCP_CLIENT.md) over a private Unix socket pair | `python3 -IS integrations/addons/handbook.py ./nymcode` | Client unavailable |

The first demo cites line 7. The second makes one approved call and compares the calculation with the handbook.

## Try all four together

On Linux or macOS with Python 3.11+ and local Unix sockets, run the bundled agent once with the skill, extension, Code Mode and MCP selected, then once without those grants. Both runs use scripted decisions and temporary storage. The demo sets a temporary managed policy for the checkout fixture.

```sh
python3 -EsB scripts/check_agent_addons.py ./nymcode
```

Look for `selected answered` and `no_grants blocked`. The second result shows that a model request cannot grant access to a tool. [Inspect the two decisions](ADDONS.md#run-the-agent-offline) or [check a private repair](ADDONS.md#check-a-private-fix) with the separate Linux x86-64 guest.
