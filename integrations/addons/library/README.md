# Attach a local reference to NymCode

Give NymCode one reviewed rule to consult during an investigation. You choose the file, the task and the provider. NymCode can use the **reference** alias once to read the exact approved text. The service has a single tool, `reference.read`. It accepts no filename, command, URL or model-supplied argument.

Use Linux or macOS, Python 3.10 or newer and a trusted installation of NymCode with the [MCP client](../../../docs/MCP_CLIENT.md). Keep the launcher and `nymcode` outside the project. Use a trusted Python interpreter with `-IS` to exclude project modules and site startup files. No packages are required.

## Try a rule offline

From a trusted copy of the NymCode source or binary package, set `NYMCODE` to the absolute path of the executable. These commands use the small checkout fixture and the attached session provider. No account or model is involved.

```sh
NYMCODE=/absolute/path/to/nymcode
BASE="$PWD/examples/checkout"
LAUNCHER="$PWD/integrations/addons/library/reference.py"
python3 -IS "$LAUNCHER" "$NYMCODE" --base "$BASE" --probe
```

Check the result for `nymcode-reference` version `1.0` and the single read-only tool. A probe lists the inventory without invoking a tool.

Create a file you control outside the project. This example makes a private directory and a short public rule.

```sh
WORK=$(mktemp -d)
WORK=$(cd "$WORK" && pwd -P)
RULE="$WORK/delivery.md"
printf '%s\n' 'Vouchers cover merchandise only. Delivery remains payable.' > "$RULE"
chmod 600 "$RULE"
```

With alpha.8, you can check the exact profile before choosing a provider or starting a task.

```sh
python3 -IS "$LAUNCHER" "$NYMCODE" --base "$BASE" --check-profile --reference "$RULE"
```

Look for `"profile_matches":true` and `"tool_invoked":false` in the terminal result. The launcher reads the file locally to derive the profile. NymCode checks the pinned inventory and tool on a fresh connection. The helper gets no rule text or tool arguments. The check grants no authority to use the rule. Review the current file and task separately. Each launch rechecks the selection.

Use the exact same task for review and launch. The shell function keeps the two commands in sync.

```sh
checkout_rule() {
  python3 -IS "$LAUNCHER" "$NYMCODE" --base "$BASE" \
    --reference "$RULE" --provider session "$@" -- \
    ask 'Which checkout expression should I compare with the rule?' \
    --read shop/pricing.py --state "$WORK/state" --json
}

checkout_rule --review
```

Read the file in a trusted editor. The review shows the project, file path, byte count, provider and exact `bolt.mcp/1` profile. Check `profile.arguments.sha256` against `shasum -a 256 "$RULE"` or `sha256sum "$RULE"`. Compare `profile.inventory` with the probe result. Review opens no connection. It omits the file contents and prompt from its output.

If you accept the selection, copy the **approval** value from the review. This is a separate digest of the selection and command.

```sh
APPROVAL='paste-the-approval-value-here'
checkout_rule --approve "$APPROVAL" <<'ACTIONS'
{"op":"run","name":"mcp","input":"{\"name\":\"reference\"}"}
{"op":"inspect","path":"shop/pricing.py"}
{"op":"finish","answer":"Compare the order of delivery and voucher application in invoice_total.","refs":["s1"]}
ACTIONS
```

The first observation should contain the rule and `"advisory":true`. The answer cites a real span in `shop/pricing.py`. Expect `answered`, `usage.mcp_requests` equal to one and `host_changes` equal to false. The task journal remains in `$WORK/state` for review. Remove the example directory when you no longer need it.

## Use it in your terminal

For an existing direct ChatGPT account, set `BASE` to your project and `RULE` to the approved file. Replace `src` with the source directory you want NymCode to inspect. Use a reference you are allowed to share with the selected account. Submitting an agent request can consume subscription quota.

```sh
chat_with_rule() {
  python3 -IS "$LAUNCHER" "$NYMCODE" --base "$BASE" \
    --reference "$RULE" --provider chatgpt "$@" -- \
    chat --account default --context src
}

chat_with_rule --review
# Check the new selection first, then supply its own approval value.
chat_with_rule --approve 'paste-the-new-approval-value-here'
```

Use `/mcp` to inspect the selection and `/mcp clear` to drop it. To request a lookup, ask NymCode to compare the code with the **reference** rule and cite the source. The agent decides whether to call the tool. A connection permits one call across the whole chat. Use a fresh invocation for another call.

The launcher also supports `--provider local` with an explicit `--local-profile` and `--provider bedrock` with NymCode’s normal region, model and spending requirements. The selected provider goes before `--`. The ordinary `ask` or `chat` command and its options go after. NymCode runs with `--bare`. Session input works on `ask` only.

## Trust and limits

- Choose an absolute, visible `.md` or `.txt` file you own, up to 4,096 bytes of plain UTF-8. Use a trusted directory with no symlinks in the path, no hard links to the file and no group or other write permission on it. Use public prose without credentials. Screening is fallible.
- Approval binds the selected bytes, paths, local user, tool inventory, provider, working directory, managed policy path and command arguments. It helps detect changes. It is reproducible by anyone with these inputs and supplies no authority by itself. A fresh process checks the bytes again before launch and serves that snapshot. Later edits have no effect on an active session. Review again if the rule or task changes.
- The helper accepts no third-party server command. The launcher starts its own fixed Python service with an empty environment, a private pipe for the reference and one local socket pair. It passes the managed policy and only the selected route's required environment to NymCode. No project or credential paths are supplied to the service. The helper is trusted local code under your OS account. No OS sandbox is established for it.
- The optional launcher and helper use additional Python processes. The helper exits after the exchange or connection closure. The launcher removes its private temporary profile on normal exit. That profile contains the rule digest and metadata. Agent outputs can quote the rule. Review them before sharing.
- NymCode enforces [managed permissions](../../../docs/POLICY.md) for `mcp`, reads and the selected provider independently. The approval ID cannot override a denial. An interrupted call can leave an unresolved effect. If NymCode reports exit 6, inspect the task and reconcile before trying again.

From the source tree, exercise the launcher, the actual MCP handshake, an attached session, a managed denial and terminal selection with `python3 -ISB scripts/test_mcp_library.py --nymcode "$NYMCODE"`. This test uses disposable state and submits no model requests.
