# Verification guide

## What Bolt establishes

A verdict applies to a pair of immutable Git trees and the supplied plan. A changed tree is **verified** only if Git's whitespace and conflict-marker checks pass, the patch satisfies the scope rules, all selected checks succeed, and at least one unconditional final command actually passes. An optional witness must fail for the expected reason on the base and pass on the candidate. A successful command is evidence of its own assertions. An empty test suite or a command that always exits zero can still miss bugs.

Scope violations prevent project commands from starting. A pre-existing baseline failure stays visible and never turns a failing candidate into a pass. A stale result means Bolt observed a different base or live input at the end. It does not lock the repository against future edits.

| Exit | JSON status | Interpretation |
| --- | --- | --- |
| 0 | verified | Changed tree and fresh final evidence |
| 0 | checked | Changed tree without final evidence |
| 0 | unchanged | Same tree as the base. Any requested checks passed. |
| 1 | failed | Hygiene, policy, command, timeout, witness or required-verdict failure |
| 2 | error | Invalid invocation, invalid patch, missing tool or infrastructure error |
| 3 | stale | Recheck the latest input |
| 130 | cancelled | Interrupted |

Use `--json` to receive a versioned result with full commit and tree IDs, plan digest, per-file object IDs, mode changes, line counts, command exit codes, byte counts, SHA-256 digests and bounded output tails. A rename is represented as a deletion and an addition so both paths are checked. The JSON can contain source snippets and test logs. Handle it as project data. Only selected summaries are persisted with `--state`.

## An executable example

Suppose the base has a file named cart.py containing this function.

```python
def net(price, discount):
    return price - discount
```

Commit this example in a disposable repository. Save the plan below outside the repository as review.json. A copy is in [examples/cart-plan.json](../examples/cart-plan.json). The command `python` must resolve to Python 3.

```json
{
  "version": 1,
  "policy": {
    "allow": ["cart.py"],
    "protect": ["tests/**", "**/test_*.py"],
    "max_files": 1,
    "max_lines": 8,
    "no_binary": true,
    "no_delete": true
  },
  "checks": [
    {
      "name": "floor",
      "kind": "witness",
      "argv": ["python", "-c", "from cart import net; assert net(3, 5) == 0, 'negative total'"],
      "failure_exit": 1,
      "failure_contains": "AssertionError: negative total"
    },
    {
      "name": "suite",
      "kind": "final",
      "argv": ["python", "-c", "from cart import net; assert [net(3,5), net(8,2), net(0,0)] == [0,6,0]"]
    }
  ]
}
```

Change the return line locally to `return max(0, price - discount)`. Run `bh check --plan ../review.json --require-verified`. Then try `return 0`. The witness succeeds on both edits, but the suite rejects the second.

## Plan rules

A plan is a single UTF-8 JSON object up to 1 MiB. Use lowercase field names. Unknown and duplicate keys are rejected. Version 1 supports up to 128 named checks. Names use ASCII letters, digits, underscores, dots or hyphens and begin with a letter or digit.

| Field | Meaning |
| --- | --- |
| kind | quick, witness or final |
| argv | Nonempty array with the executable first. Relative file arguments refer to the fresh copy. |
| paths | Quick only. Select the check if a changed path matches any pattern. Omit for all changes. |
| inputs | Quick only. With an explicit state directory, reuse success if the complete declared set of inputs is unchanged. |
| timeout | Positive Go duration such as 45s or 2m. The command-line timeout is the upper bound. |
| memory_mib | Admission estimate, default 256. Each check holds its estimate until its candidate and any baseline run finish. |
| failure_exit | Witness only. An ordinary exit from 1 to 125 is required on the base. |
| failure_contains | Witness only. Exact text required in the retained stdout or stderr tail on the base. |

Use slash-separated repository-relative patterns. `*` matches within one segment and `**` as a complete segment matches any number of directories. Matching is case sensitive. Protected paths win over allowed paths. A line budget counts additions plus deletions. Use no_binary to exclude changes where Git cannot provide line counts. File policy restricts accepted changes, not the authority of an executable.

### Runtime controls

- `--jobs` defaults to at most four, with a maximum of 32. `--budget-mib` defaults to 1024. The scheduler controls admission using estimates. It does not enforce an OS memory limit on the tool, descendants or local model.
- `--timeout` defaults to 5 minutes per process. Unix uses process groups. Windows creates a suspended process and assigns it to a kill-on-close Job Object before resuming. Tools that deliberately detach on Unix may outlive the group.
- `--tail-bytes` retains 8192 bytes per stream by default, between 1024 and 65536. Use `--verbose` for successful tool tails, `--quiet` for a short verdict and `NO_COLOR=1` for plain terminal output.
- `--compare` reruns ordinary failing checks on the base. A base failure may have a different cause. Witnesses always perform their own comparison on candidate success.
- `--pass-env NAME` explicitly forwards an additional variable to checks. PATH, home, temp, locale, common compiler and cache paths are available already. Git overrides, preload hooks and arbitrary tokens are excluded by default. Host permissions still apply.

## Watch and history

`bh watch --plan ../review.json` checks once, then watches working changes. Press **p** to pause or resume, **r** to force a rerun, or **q** to exit when attached to a terminal. Noninteractive mode supports Ctrl+C. `--json` produces newline-delimited reports. Use `--max-runs N` to exit with the last verdict after N reports. File metadata is a wake-up hint. An idle full refresh catches edits that preserve metadata. The active plan is fixed at startup, so restart after changing it. Redirect reports outside the watched repository.

State is opt-in. Supply a project-specific directory outside the repository, such as `--state ../bolt-receipts`. Each receipt stores digests, timestamps, counts and verdicts. No command lines, file bodies or logs are written to receipts. `bh history --state ../bolt-receipts --limit 1` reads the latest checkpoint. Use a larger limit to list older receipts. Retention is under your control.

A quick check can reuse a prior success only for matching declared file names, modes, blob IDs, command definition, passed environment, timeout, repository and platform. Reuse expires after 24 hours or eight hits. Changing a compiler in place, an undeclared dependency or an external service may not change this key. For those checks, omit inputs. Witness and final results are never reused. Tool-internal caching is separate, so configure the underlying test command appropriately.
