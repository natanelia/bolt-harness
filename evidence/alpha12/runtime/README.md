# Sandboxed in alpha.12

Choose **Sandboxed** in `/permissions` to work with files in other folders while keeping edits private. For example, use `@../` and Tab to locate the file you want. Include any source the script needs to import. Bolt preserves the relative paths of opened files inside a private tree. The script cannot use that tree to reach a live host folder. [How to use it](../../../docs/TERMINAL_GOALS.md#work-across-folders)

This is a scoped coding environment. The selected model can receive opened source. Protected locations, hidden files, links and recognized secrets remain excluded. Sandboxed does not grant a general host shell, tool network access or direct saves. On Linux x86-64 the supported Python, JavaScript and TypeScript script checks use the pinned offline guest. A successful script exit alone cannot establish a verified fix.

## How we checked it

- [Navigation](tab.json) ran in 40, 80 and 114 columns. Suggestions opened no candidate source. The submitted request included only the two explicit references. Revocation stopped disclosure. Hidden paths, links, state, paste and a changed saved choice were checked.
- [Nested imports](nested.json) exercised ten tasks. Five cases entered the offline guest and five stopped before launch. The [sibling trial](layout.json) includes a request that goes above the available private tree. Parsing that relative path is legal. Without the necessary opened files the request ends incomplete after two calls and starts no guest.
- [Chat navigation](session_switch.json) used three scopes. Switching chats made zero model requests. A failed open preserved context. Restoring history granted no export right. [Permission changes](permissions.json) and [private drafts](session.json) have separate checks.
- The [main trial](sandbox.json) used a scripted peer and 42 tasks. The 16 successes, 11 refusals and 15 incomplete results are expected outcomes. [Streaming](streams.json) checks limits and required results. [Source movement](moves.json) exercises live search under changes. [All 16 reports](../../../scripts/audit_sandbox12.py) bind to the same Linux build and driver bytes.

The first capture supplied all 16 records. In a separate repeat under concurrent cross-builds and emulation, two checks hit guest limits. The script intended to exit with 7 stopped early and `extra.ts` returned budget status 3 without a script exit. Both attempts remain failures. Repeating those two checks after the emulated ARM test ended, with the same limits, reproduced their original reports byte for byte. The other 14 reports matched on the first repeat. We have no guarantee of reaching these deadlines under contention.

Replay from the repository root with `python3 -EsB scripts/check_release12.py --runtime evidence/alpha12/runtime --require runtime`. Replay compares the recorded evidence without launching the guest.
