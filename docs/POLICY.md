# Managed restrictions and bare mode

A trusted launcher can set `NYMCODE_MANAGED_POLICY` to an absolute path outside every allowed project. NymCode never looks for policy in project files. The launcher must control the environment, state location, permissions of the file and its ancestors, and which executable runs. Users who can launch another copy with arbitrary environment variables can bypass launcher restrictions. This is a control for a managed invocation. An operating system sandbox is still required for project code.

A read-only example permits local searches and a client attached via standard input. Replace the project path and set the expiry in Unix milliseconds.

```json
{
  "schema": "bolt.policy/1",
  "version": 1,
  "expires_ms": 1893456000000,
  "allow": ["read", "session"],
  "projects": ["/work/example"],
  "require_contract": true,
  "seconds": 60,
  "memory_mib": 1024,
  "max_decisions": 6,
  "max_edits": 0
}
```

All fields are required. Unknown fields and rights, relative paths, expired rules and inaccessible policy files block work. Project roots match exact canonical paths. There is no implicit access to subdirectories as separate projects. Select at most 32 roots. A policy is at most 16 KiB.

| Right | Use |
| --- | --- |
| `read` | Source lookups, task inspection and project access |
| `edit` | Make or check a private patch |
| `delete` | Also allow a private removal with `edit` and an exact `--delete PATH` selection. No checkout access is added. |
| `guest` | Run isolated code or probe the guest profile |
| `group_launcher` | Restart a stopped launcher within one same-runtime group on one revision |
| `task_launcher` | Hold a stopped launcher across decisions and revisions of one task. Also requires `guest` |
| `session` | Exchange decisions with an attached client |
| `chatgpt` | Direct ChatGPT account and model requests |
| `local` | Authenticated local peer |
| `code_mode` | Compose bounded read-only calls with explicitly enabled Code Mode. |
| `mcp` | Probe or use one [launcher-selected MCP service](MCP_CLIENT.md). No project or provider permissions are added. |
| `extensions` | Invoke named functions from reviewed external packs. `nymcode code --call` also requires `read`. Composing a wrapper with `--program` additionally requires `code_mode`. |
| `skills` | Include explicitly selected external SKILL.md advice in a task. The read and provider rights still apply. |
| `bedrock` | AWS model route and budget lookups |
| `codex` | Optional external CLI adapter |
| `export` | Write an inert patch bundle |
| `retain` | Preview retention, pin and explicitly remove private history |
| `learn` | Propose, show and compare reviewed local operations |
| `publish` | Reserved for guarded publication |

Each operation still needs its normal file selection, permissions, profile, checks and budget. `require_contract` requires an explicit contract or test for any change. NymCode takes the lower of each requested limit and policy ceiling. The largest ceilings are 3,600 seconds, 1,048,576 MiB, 32 model decisions and 8 edits. A task cannot use a changed policy to expand a prior scope. Maxima do not prove accounting or hard memory enforcement outside the controller.

NymCode pins the path and exact policy bytes to the task, rechecking at decision, dispatch and disclosure boundaries. Even whitespace edits invalidate the binding. Old receipts are unavailable for ordinary review or export under a different policy. Reconciliation of outstanding effects and logout remain special recovery operations. Changing a policy cannot retract bytes already sent or roll back an external action. A blocked response to revocation can still leave a private journal.

`--bare` keeps managed policy, program defaults and explicit selections. It requires `--account NAME` for ChatGPT tasks, login and model discovery, excludes the external CLI adapter and suppresses automatic account inspection by the doctor. `-p` and `--print` use the same bounded task loop with plain output. `--json` still emits versioned events. No flag authorizes a denied action. An absent terminal event leaves the outcome unknown.
