# Producing a patch

Generation is opt-in. Both `edit` and `run` start from a specific commit, defaulting to HEAD. They do not send or copy dirty working changes to the proposer. The selected base must still resolve to the same commit when the patch is exported. A changed tree needs a fresh final check before export.

Output is an ordinary binary-capable Git diff with full blob IDs. Bolt writes a private temporary file beside the requested destination, applies those bytes to a fresh index, compares the reconstructed tree with the verified tree, flushes the file, then publishes it without replacing an existing destination. The output directory must already exist outside the repository and support hard links. The current checkout, index and branch are left alone.

## Deterministic operations

```sh
bh edit --recipe ../change.json --plan ../review.json --out ../change.patch
```

Choose a reviewed recipe for a transformation you already understand. Recipe files contain no shell commands. A count mismatch, ambiguous input, out-of-scope change or failed check prevents export.

- [go.rename-call](../examples/rename-call.json) parses Go syntax and replaces the name token of direct calls through the requested import. It handles explicit import aliases and ordinary lexical shadowing. It preserves comments, string literals, unrelated imports and surrounding formatting. It skips generated Go files and rejects ambiguous dot imports. It uses the last path segment for implicit package names. This is a syntax operation with no full package type checking. Review generic calls and packages whose declared name differs from the import suffix.
- [json.set-string](../examples/json-version.json) changes an exact string at a non-root JSON pointer. Use `~1` for a slash and `~0` for a tilde. Array indices start at zero. The operation preserves nearby number tokens, key order, indentation and line endings. Duplicate keys fail the entire recipe.

Paths refer to files in the commit, use slash-separated globs, and should select only the intended language. The limit is 4 MiB per selected file. The expected count covers all matching substitutions across all files. Keep recipes in version control under review.

## Local command adapter

```sh
bh run --plan ../review.json --task "Fix checkout totals" --out ../fix.patch -- my-proposer
```

Use an installed executable or an absolute path. The current directory for each invocation is a fresh copy of the baseline without Git metadata. The adapter receives a single JSON document followed by a newline on stdin.

```json
{
  "version": 1,
  "task": "Fix checkout totals",
  "base": "commit-id",
  "attempt": 2,
  "limit": 3,
  "policy": {"allow": ["cart.py"]},
  "feedback": "suite fail: exit status 1"
}
```

The adapter can read the entire private checkout and has host permissions. Review its behavior and network access. The plan is loaded separately before any proposal. Set `--agent-env NAME` to forward an extra variable to the proposer alone. `--pass-env` is for checks.

- Default mode expects only a Git patch on stdout, up to 16 MiB. Send diagnostics to stderr. A nonzero exit aborts the loop.
- With `--agent-mode files`, edit the disposable copy and exit zero. Bolt records the resulting files. Keep generated artifacts and secrets out of this directory, and set an explicit policy allowlist.
- Each retry starts from the original base. Return a complete fix. The default feedback contains the failed check name and reason. Use `--share-logs` only after considering whether the receiving process may see test output.

A minimal adapter for the Python checkout example can read the request and write an edit in files mode.

```python
import json
from pathlib import Path
import sys

request = json.load(sys.stdin)
assert request["version"] == 1
source = Path("cart.py")
text = source.read_text()
assert text.count("return price - discount") == 1
source.write_text(text.replace("return price - discount", "return max(0, price - discount)"))
```

## Model mode

Supply `--model` and repeat `--file` for each text file you want to share. Names are exact repository-relative paths from the selected commit. A request includes the task, policy, attempt metadata, the named files and bounded retry feedback. The client reads at most 32 regular UTF-8 text files totaling 128 KiB. It refuses symlinks and does not add unrelated files. Never select private keys, credentials or files you cannot disclose to the endpoint.

```sh
bh run --repo . --plan ../review.json --task "Fix checkout totals" --model my-model --file cart.py --attempts 2 --deadline 3m --out ../fix.patch
```

- Default endpoint is the local URL `http://127.0.0.1:11434/v1/chat/completions`. Set `--endpoint` to the complete Chat Completions URL. Non-loopback providers require HTTPS. Redirects are refused. An external endpoint receives the selected data and may charge per request.
- Use `--api-key-env NAME` to read a bearer token, never a raw secret on the command line. The model client sends no shell tools. It expects a single non-streaming JSON response and uses the `max_tokens` parameter. Providers requiring other interfaces can be used through an adapter.
- The model returns an edits object with a list of path, before and after strings. Each before string must identify exactly one location in the original bytes. Unknown files, repeated matches, overlapping spans and malformed output are rejected. The model cannot name executable commands in this protocol. Generated source code can still run through the tests.
- `--attempts` defaults to 3 and is capped at 10. `--timeout` bounds individual calls and commands. `--deadline` defaults to 15 minutes for the loop. `--max-tokens` defaults to 2048 per completion. A repeat of a previously rejected candidate tree stops as stalled. The first verified candidate ends the loop immediately.
- The JSON run report includes per-attempt durations, statuses, available token counts and time to first verification. Token counts are provider-reported. They cannot establish actual cost or correctness by themselves.

No telemetry, hosted service, background daemon or model account is required for local checks, recipes or the demonstration.
