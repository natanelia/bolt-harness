# Early Codex sessions

These are historical development runs against synthetic, deliberately broken small projects. Their checker IDs and live paths belong to those builds. A new binary must recheck a patch before claiming fresh evidence. The timings include waits for decisions from this Codex chat. They are individual observations during other development work, unsuitable for a speed claim.

- `first-session/` holds an investigation, a two-decision Python repair and an independent `bh check`. The checkout example reproduced the shipping bug and passed all five examples after the change. The standalone checker received the exported diff and the reviewed candidate ID without calling a model.
- `mcp-session/` holds the local JSON-RPC responses and a reconstruction of the corresponding requests to the stdio server. The first TypeScript edit deliberately normalized strings without removing combining marks. It passed five of seven cases. A fresh inspection and another decision produced a second private revision that passed all seven. Each revision ran in a fresh guest. The three guest intervals dominated this trial. Human review is pending.
- `guest-imports.txt` records the initial Python, JavaScript and TypeScript import checks.

The active Codex conversation supplied the actions over JSON Lines and local MCP stdio. The account, token usage and billing are external to these transports. Zero reported tokens in these early files means no usage report was available. No API key or second Codex invocation was used for these sessions. A separate synthetic probe of the installed standalone CLI returned HTTP 401. No project source was sent in that probe.

`COMPLETE` binds the three files of an export. It does not establish authorship or guarantee that the frozen cases capture every behavior. The exported code is for review and has never been installed into the source projects.
