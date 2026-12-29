# Code Mode

Code Mode lets one request use the answer from one tool to decide what to ask the next tool. A small Rust interpreter evaluates a limited JavaScript syntax over JSON values. NymCode controls the available tools, the project selection and permission for every call.

In an ordinary Read only or Trusted project chat, `tools.workspace({})` lists the first page. Supply `path_contains` and `offset` to narrow the list and follow `next` until it is null. Each page contains up to 24 paths and 2 KiB of names. A partial page cannot establish that a file is missing. Literal searches cover the entire approved selection. The explicitly selected files in standalone tools retain their existing listing format.

## Read the definition of a function

Start in the extracted Linux or macOS package. If you built NymCode from source, run from the repository root and replace `./nymcode` with the path to your binary. This local command uses no model. It grants read access to one file.

```sh
./nymcode code --base examples/checkout --read shop/pricing.py \
  --input '{"query":"def invoice_total"}' --program '
  const found = await tools.search({query: input.query});
  if (found.truncated || found.hits.length !== 1) {
    return {matches: found.matches, truncated: found.truncated};
  }
  const hit = found.hits[0];
  return await tools.read({path: hit.path, start: hit.line, end: hit.line});
'
```

The fixture has one definition on line 4. The final read should include `def invoice_total(items, voucher_cents):` and a span reference. If the search returns no hit, several hits or a truncated page, the program reports the match count and truncation. The read is skipped.

`--input` supplies one JSON value to the program as `input`. It defaults to `{}`. Shell arguments may be visible to other processes. Keep secrets out of programs and inputs. Use the shell quoting appropriate to your operating system.

## Group independent searches

If the program knows both names before the first call, search for them together. This also works inside a selected extension pack.

```sh
./nymcode code --base examples/checkout --read shop/pricing.py --read shop/shipping.py --program "
  const pair = await tools.search({queries:['def invoice_total', 'def delivery_fee']});
  const a = pair.results[0];
  const b = pair.results[1];
  if (a.matches !== 1 || b.matches !== 1) { return [a.matches, b.matches]; }
  return [a.hits[0], b.hits[0]];
"
```

The two definitions are on line 4 of their respective files. A hit is a preview. Use `tools.read` for a span, or the agent’s [grouped inspection](FILE_TOOLS.md#search-for-several-independent-names) for optional direct citations.

Supply only `queries` with 2–4 distinct single-line literals of up to 160 UTF-8 bytes each. Each item in `results` has its own `query`, `matches`, `truncated` and first 24 `hits` in request order. Every literal costs one of the eight calls, including inside a pack. The full group must fit the value budget. If the next query depends on a previous answer, make separate calls.

## Let the agent use Code Mode

Add `--code-mode` to `nymcode chat`, `nymcode ask`, `nymcode fix` or `nymcode run`. In chat, `/code-mode on` and `/code-mode off` change the selection. Normal model usage and permissions still apply. A model can request the workspace summary with this action.

```json
{"op":"run","name":"code","input":"return await tools.workspace({});"}
```

A result is advisory data. Code Mode cannot edit files, run a shell, select a provider or certify a patch. Private changes and required checks still use their own operations.

## Available local tools

| Call | Purpose |
| --- | --- |
| `await tools.workspace({})` | Inspect the current approved workspace selection. |
| `await tools.search({query: "text"})` | Find a literal in the selection. Supply `path` to focus on one approved file. Check `matches` and `truncated` before relying on `hits`. Each hit includes `path`, `line`, `byte` and `excerpt`. |
| `await tools.search({queries: ["tax", "fee"]})` | Search the full selection for several independent literals in one request. |
| `await tools.read({path: "file.py", start: 1, end: 3})` | Read a bounded, inclusive line range and obtain `span` and `text`. |
| `await tools.checks({})` | Inspect check information. This call cannot launch a test. |

The host can also expose [`tools.extension`](EXTENSIONS.md) and [`tools.mcp`](MCP_CLIENT.md) for specifically selected tools. A program cannot grant access to them. Extension programs are restricted to the four local tools in the table. Tool calls run sequentially, and a refusal or failure stops the program.

## How to write a program

- Use `const` for immutable block-local values. A binding must be declared before use. Reusing a visible name is an error. `input` is the JSON value supplied by the caller. `tools` is reserved for a literal tool name, followed by one object argument.
- Use `if`, `else`, `?:`, `!`, `&&` and `||` for decisions. Only the selected branch runs. Conditions treat `false`, `null`, zero and the empty string as false. Empty arrays and objects are true.
- Use `===` and `!==` on scalars. Numeric comparisons support `<`, `<=`, `>` and `>=`. No implicit conversions or comparisons of two object references are available.
- Values include `null`, booleans, safe integer literals, strings, arrays and objects. Double-quoted strings support JSON escapes. Single-quoted strings support escaped apostrophes and backslashes. Use simple property names, quoted keys or literal nonnegative array indices. Missing properties and out-of-range indices stop execution. Array `.length` counts entries. String `.length` counts UTF-16 code units.
- Write `await tools.search({...})`, then use the result through a binding or parentheses. Every path needs an explicit `return` with its expression starting on the same line. Separate statements with semicolons. Line and block comments are supported.
- Loops, assignment, imports, function definitions, arbitrary calls, dynamic tool names, template strings and general JavaScript runtimes are unavailable. The keys `__proto__`, `prototype` and `constructor` are blocked. Objects cannot contain duplicate keys.

## Limits and failure behavior

The interpreter parses the complete program before any call, including unused branches. It resolves names and computes only forward jumps. Unsupported syntax, unknown bindings, an unreachable statement or too many written calls prevent dispatch. Permissions, tool-specific argument schemas and returned data are checked while the program runs. A later failure cannot undo earlier calls. No partial result is returned as a successful answer.

| Resource | Bound |
| --- | ---: |
| UTF-8 program | 8 KiB |
| UTF-8 JSON passed to `nymcode code --input`, including whitespace | 8 KiB |
| Written tool calls, including skipped paths | 8 |
| Compiled instructions | 512 |
| Syntax nesting and JSON depth | 24 |
| Decoded input, tool response or intermediate value | 64 KiB and 2,048 JSON values each |
| Cumulative values admitted, constructed or copied | 512 KiB and 8,192 JSON values |
| Final compact JSON result | 12 KiB |

Byte accounting includes JSON string quoting and escapes. The cumulative allowance measures admitted JSON data and copies. Process memory also includes containers, the parser and tool implementations. Selecting a small field from a binding copies just that field. A program that exceeds a budget stops without silently truncating a value. Existing source limits, policy and task budgets can be stricter.
