# Offline MCP discovery in five CLIs

On 26 December 2026, four clients requested a tool list from the same local fixture. Three returned the tool name to the caller. Claude Code reported connection health. Antigravity listed the saved configuration and required sign-in on the separate session path.

| Client | Command or interface | Observed result |
| --- | --- | --- |
| Bolt 5.0.0-alpha.7 | `bh mcp-probe --base /work --json` | Listed `lookup` and returned an inventory digest. The launcher supplied an anonymous socketpair. |
| Pi 1.12.0 on Node v24.22.3 | `pi mcp list --json` | Connected and listed `lookup`. |
| Claude Code 2.1.358 | `claude mcp list` and `claude mcp get docs` | Both requested tools and printed `Connected`. Both first tried `server/discover`, for which the fixture returned method-not-found. |
| Codex 0.172.0-alpha.2 | `codex mcp list --json` and `codex mcp get docs --json` | Both showed the enabled registration without launching the fixture. |
| Codex 0.172.0-alpha.2 | Experimental `codex app-server --stdio`, then `initialize`, `initialized` and `mcpServerStatus/list` | Returned `lookup` and also queried resources and resource templates. |
| Google Antigravity 1.6.4 | `agy mcp list` | Showed the enabled registration without launching the fixture. |
| Google Antigravity 1.6.4 | `agy acp --stdio --disable-telemetry` | ACP initialization succeeded. A fresh `session/new` specifying the fixture returned authentication required (`-32000`) before launch. |

The [trace](mcp.jsonl) records the executable hashes and each operation. An empty trace means the fixture recorded no activity. A live listing required `initialize`, `notifications/initialized`, `tools/list` and the fixture flushing its reply (`listed`). The fixture advertises only `lookup` with an empty object input. It has no invocation handler. Each non-Bolt CLI registered it using `mcp add docs -- /usr/bin/python3.13 -ISB /mcp-compat.py --peer` in a disposable profile. Registration alone never started the fixture.

These are single compatibility observations. The launchers, transports, commands and results differ, so they cannot support a latency ranking. The checks cover neither tool execution nor an authenticated agent session. They made no model requests and supplied no credentials. This Bolt development binary differs from the earlier [startup trial](README.md) despite sharing its version.

## Replay

The [checker](../../../scripts/check_cli_mcp.py) reuses the [startup driver's](../../../scripts/bench_cli.py) fresh `bwrap --unshare-all` namespaces, disposable home and project, and read-only CLI mounts. Use Linux x86-64 with user namespaces, bubblewrap, system Python 3.13 and the shared libraries named in both scripts. Supply trusted local executables and the staged Pi entry described in the [startup trial](README.md). No download or build step is part of this check.

```sh
python3 -EsB scripts/check_cli_mcp.py \
  --bolt "$BH" --codex "$CODEX" --agy "$AGY" --claude "$CLAUDE" \
  --pi "$PI_ENTRY" --node "$NODE"
```

To check a subset, omit the other flags. Supply `--pi` and `--node` together. The checker fails if the observed protocol or displayed status diverges. A different version may legitimately change these behaviors.
