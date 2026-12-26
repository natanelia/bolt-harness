# Which tools can Bolt list?

A pack has two functions. Its first function reads approved workspace data. Its second function contains this expression.

```js
return true || await tools.extension({name:'demo.t2',input:{}});
```

Short-circuiting skips the nested call. The alpha.9 preview still refuses the **whole pack** with an error identifying function 2 and `tools.extension`. The same words in a returned string are ordinary data. A separate runtime guard still restricts extension calls.

## Bounded model

[PackPreview](PackPreview.tla) checks which names can appear before a user invokes any tool. The existing `AddonAuthority` model covers what happens when an operation reaches dispatch.

Each function has one of six shapes and one of three methods. The grammar considers a direct call, a false branch, the right half of a lazy expression, a second call after a permitted check, a call producing a search argument and a quoted string. Methods are `workspace`, `extension` and `mcp`. The first stands for a permitted primitive.

This gives 324 ordered pairs of functions. The model compares a scan of abstract compiled operations against the source shapes. No prefix may become visible during the scan. At completion both names must be visible for a valid pack, or neither for an invalid one. A refusal must identify the first offending function and operation. Each finite scan must finish under weak fairness.

The expected state counts by construction are 1,053 distinct and 1,377 generated, to depth six. The first scan step admits 324 packs, then 180, 144 and 80 reach the remaining steps. Count the initial state, 324 terminal states and their self-loops separately. The runner requires both counts, all twelve predicted invariant failures and six positive reachability witnesses. A mutation is checked using only its target invariant. A probe asks the checker for a counterexample to the claim that a particular complete pack outcome is unreachable.

## Results

Both [tla-ts](report.json) and [TLC](report-tlc.json) explored 1,053 distinct states. Each caught all 12 altered policies and reached all six examples. The [paired CLI run](matched.json) compared the released alpha.8 executable with [the same source plus the guard](build.json) on Linux x86-64. Alpha.8 listed all 340 packs. The guard listed the 68 eligible packs and stopped the other 272 before exposing any name. Neither route invoked an extension. The 50 checks in `scripts/check_call.py` separately exercise listing and dispatch.

## Run from the repository root

Use the pinned dependencies from `formal`. The first two commands need only Python and the checked-out repository.

```sh
D=experiments/addons/pack-preview
python3 -ISB "$D/verify.py" --static
python3 -ISB "$D/preview.py"
python3 -ISB "$D/verify.py"
python3 -ISB "$D/verify.py" --tlc-jar /path/to/tla2tools.jar
python3 -ISB "$D/preview.py" --baseline /path/to/alpha8/bh --candidate /path/to/guard/bh
```

The default engine is tla-ts. The JAR option selects pinned TLC. The static check validates mutation sites, distinct generated inputs and the link between all six witnesses and concrete previews. It runs neither engine.

[The preview driver](preview.py) writes a synthetic pack outside an empty temporary project. It selects only `bh extensions --json` with local, explicit inputs, no history, no project code and no provider. Each case requires a single terminal event, the expected exit status, unchanged pack and project, and no state directory. A valid catalog must contain every name and description in order. A refusal must identify the expected function and method without listing any tools.

| Generated examples | Expected listings with the guard | Expected refusals with the guard |
| --- | ---: | ---: |
| 324 modeled packs | 64 | 260 |
| 16 extra syntax and boundary cases | 4 | 12 |

The additional cases cover all four permitted primitives, comments, escaped keys, nested expressions, two different forbidden calls inside one expression and the eighth call of the eighth function. For nested calls the inner operation appears first in the compiled sequence. The optional baseline checks that alpha.8 listed all 340 syntactically valid packs. That behavior concerns inventory only. Listing a name never establishes execution permission.

These are finite fixtures. Their scope excludes malformed programs, arbitrary nesting, argument type checks, resource use during invocation, identity changes, provider output and live MCP services. The model abstracts compilation. Only the CLI comparison exercises the actual parser and renderer.
