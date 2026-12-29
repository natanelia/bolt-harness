# What survives a follow-up

A developer saves changes to four files, inspects a sibling folder in Full
access and returns to Read only. NymCode can point to the first changed line of
up to three of the saved files. It drops the live turn. If a file changed on
disk it drops that hint too. A line number never substitutes for reading the
current file.

[ChatMemory.tla](ChatMemory.tla) models the saved hints introduced in
`327845b` and the stricter citation rule in `d7be41e`. The latter also checks
each previously cited file's current revision. The `trust_path_alone`
negative control bypasses the current-file check for earlier citations.
[ChatPermissions](ChatPermissions.tla) separately covers grant issuance,
dispatch, cancellation and stable usage. [Learning](Learning.md) covers
bounded routines and coaching. This model focuses on the information carried
between requests.

## Implementation map

| Properties | Rust implementation and expected result |
| --- | --- |
| `Survivor`, `Anchor` | [first_changed and saved_lines](../src/chat/memory.rs). Use the first differing row of the installed file. If a matching prefix remains after an EOF deletion, use its last row. Skip an empty result or identical content. |
| `Settled`, `Cited`, `Installed`, `Short`, `NoHandles` | [Memory::finish](../src/chat/memory.rs) runs after [task settlement](../src/agent.rs). Keep a permitted request and outcome. Only current ordinary answers can carry earlier citations and a short reply. A save requires the host installation and matching workspace revision. Live turns have no reply, line hint or span handle. |
| `Recent`, `Replace`, `Omission` | [Memory::finish and view](../src/chat/memory.rs). Keep two whole turns. A repeat replaces only the newest matching request. Suppress the last answered request on an exact repeat, preserving an older referent. A saved change is still relevant when the request repeats. |
| `OnlyCurrent`, `Preserved`, `Three`, `Classified` | [Memory::view](../src/chat/memory.rs), [Entry::image and Manifest::new](../src/source.rs). Return at most three in-scope paths and line numbers under the correct key, `previous_locations` or `saved_locations`. Compare file path, contents, presence and OS mode for each location. Never expose a replacement path from outside the retained set. |
| `Whole` | [Scope::project_id](../src/source.rs) and [Memory::view](../src/chat/memory.rs). A short answer also requires the complete project revision, including file writability, to match. An unrelated source change can drop prose while preserving individual locations. |
| `Authority`, `HistoryBound`, `Downgrade` | [Session::project_access](../src/chat/start.rs), [Memory::observe, clear and forget](../src/chat/memory.rs), [Access::inspect](../src/store/trust.rs) and [chat commands](../src/chat.rs). Compare the old in-memory binding with the record seen before approval. An intentional new grant can keep project turns. Leaving Full access filters live turns. An external generation change, new owner or explicit forgetting breaks continuity. |
| `Namespace` | [Client::open and bind_chat](../src/provider/local.rs). With local prefix reuse enabled, preserve the chat namespace on a deliberate permission change. Start fresh on an external regrant, restart or `/forget`. With reuse disabled there is no key. |
| `CurrentGrant`, `FreshEvidence`, `ReadOnly` | [Agent::intent and agent_loop](../src/agent.rs), [Workspace::reference](../src/edit.rs). Recheck before sending and after the reply. A remembered location or guessed prior handle cannot support a new answer. Returning to Read only cannot restore an earlier write right. |

## Bounds

The [configuration](ChatMemory.cfg) checks 22 invariants and eventual completion
under weak fairness. The experiments share one initial choice. They deliberately
avoid multiplying independent file, queue and permission states.

- **Line arithmetic.** Every pair of 0–3 rows over two symbols. Each symbol
  represents the entire row including its line terminator. The model walks
  the postimage and checks the returned row against the earlier prefix. Actual
  Unicode and CRLF handling belong to the Rust tests.
- **Retention.** One receipt per case. Isolate accepted and rejected outcomes,
  outstanding effects, candidate mismatch, absent and unchanged files, line
  zero, text screening and byte boundaries. A request can be 4,096 bytes,
  a hint path 256 and a reply 768. A 769-byte answer may retain its citation.
  A live command represents a partial outcome with a recorded command.
- **Two-turn history.** Start with each representative queue of up to two
  different adjacent goals. Add one answered, saved or failed request. Then
  ask one of three questions. An answered and a saved request can share the
  same text. No failed request evicts a successful one.
- **Location projection.** Vary three retained files independently across
  six cases each, then exercise whole-view changes separately. A fourth file
  detects excess or replacement hints. The access case represents a changed
  writability bit in the project digest. The file digest binds the path,
  content and OS mode. A replaced inode alone does not change it. Live access
  has no frozen project entries to match these hints.
- **Consent and use.** Cover all three prior rights, local changes including
  identical renewals, peer replacements, a peer change followed by local
  approval, restart, revocation, project and account changes, policy, tool and
  endpoint changes, and reuse on or off. A denied entry models no envelope.
  A local `/forget` retains permission and drops the old namespace. A restart
  can reopen a saved Read only or Trusted grant. Full access needs a fresh
  affirmative choice. One representative downgrade carries a project turn
  past an intervening live turn and attempts a follow-up with or without a
  current inspection.

The [paired report](ChatMemory.report.json) records 2,202 generated states,
1,264 distinct states and depth 5 for each engine. TLC 1.8.0 and tla-ts 0.0.24
each reject 66 deliberate changes and find 28 reachable examples. The driver
checks the exact violated rule and shortest trace length, counting the initial
state. A witness negates a reachable condition without changing the actions.

Scope equality, authorized source capture, correct receipt construction,
digest equality, terminal input and a completed storage decision are assumed.
The two maps iterated during a save share the same sorted path slots, as
required by [Scope::private_id](../src/source.rs). A race is represented by
a failed observation at a named guard. The model does not establish atomicity
between checks, eventual I/O completion, independent answer correctness,
server-side retention policy or real prefix hits.

## Independent terminal regression

[check_memory_runtime.py](check_memory_runtime.py) runs an existing Linux
binary on a private generated fixture using the repository's [local Unix
socket peer](../integrations/local/peer.py) and [PTY helpers](../scripts/check_conversation.py).
The test uses synthetic input and output counts and omits cached-token
reports. It compares the exact prior-message arrays, current permissions,
action sequence, instruction and schema digest, and hashed local namespace.
The harness opts into Full access for one read of a generated sibling file.
No shell command or remote model is requested.

The tested debug build with the stricter citation rule completed 18 prompts
and 36 synthetic decisions. It used one static instruction/schema digest and
five distinct local namespaces. It installed four changes, including one EOF
deletion, and retained only the first three locations. The test changed one
file while preserving length and modification time and changed another's OS
mode. Only the surviving location remained. A separate four-file citation
kept the first three references in submitted order. The fixture also exercised
a rename, an unrelated edit, an old handle, the 768-byte boundary, a second terminal
renewing the same rights, `/forget`, `/untrust` and restart. These runtime
observations are separate from the formal report.

## Reproduce

Use [the pinned engines](README.md#run-locally) and a fresh output path.
The paired report can also be audited offline without either checker.

```sh
python3 -ISB formal/check_memory.py --tlc-jar "$TLC" --jobs 1 --out /tmp/ChatMemory.new.json
python3 -ISB formal/check_memory.py --audit /tmp/ChatMemory.new.json
python3 -ISB formal/check_memory.py --audit
python3 -ISB formal/test_memory.py
```

The separate runtime check requires Linux, Python 3.11 or newer, PTY and
local socket support, a built binary and a writable scratch directory. It
cleans its generated project, fixture and task state on exit.

```sh
python3 -ISB formal/check_memory_runtime.py /absolute/path/to/nymcode --scratch /path/to/scratch
```
