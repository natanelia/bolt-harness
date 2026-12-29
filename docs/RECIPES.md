# Reviewed import redirects

A recipe is a built-in deterministic edit. It needs no provider, sign-in or model turns. The current operation redirects imports inside an explicit selection and leaves binding names, aliases, formatting and unrelated bytes alone. The preview does no project execution and creates no task journal.

```sh
nymcode recipe imports --language python --old pkg.v1 --new pkg.v2 \
  --scope src --test tests/test_api.py --regression tests/test_other.py --diff
```

Read the complete diff, editable paths, protected files, representative lines and unsupported syntax. With no unsupported files and at least one edit, the preview supplies a digest. Repeat the operation with that digest to make a checked private revision.

```sh
nymcode recipe imports --language python --old pkg.v1 --new pkg.v2 \
  --scope src --test tests/test_api.py --regression tests/test_other.py \
  --approve FULL_DIGEST
```

Use `--contract FILE` instead of the test arguments for typed examples or portable literal-count checks. One of those acceptance paths is mandatory. A text contract only establishes its declared counts. Take particular care with module resolution, circular imports, API compatibility and side effects. These need behavioral coverage.

### Guards

The digest includes the matcher and checker versions, complete selection and identity, applicable limits and policy, frozen verifier, all site offsets and the expected candidate ID. A new request seals every input again and re-enumerates the full scope. Changed conditions require a new preview. The whole operation must fit the normal editable source and patch budgets, with at most 4,096 sites. A read-only or generated file with relevant text appears as protected. Review those exclusions. The generated-file check recognizes explicit markers in the first 4 KiB as well as normal path protections.

An approved operation enters the same baseline, private import and required-check path as `nymcode check`. A second byte comparison checks every approved token and the unchanged intervals across all inputs. This comparison uses the registered matcher to identify sites. Independent frozen expectations are still needed to detect matcher mistakes. A failed check produces a failed receipt. A successful preview by itself establishes no change or verified result. Review and export use the normal commands.

### Python

The source module is an exact absolute dotted name. This first grammar covers top-level, single-line `from pkg.v1 import Name as Alias, Other` statements with ordinary ASCII names. It skips comments and string bodies, including docstrings. It keeps CRLF and the final newline state. Relative, nested, multiline, wildcard and compound forms, explicit line continuations, formatted strings and a competing destination import in a matching file can block the entire operation. Plain `import pkg.v1` needs separate handling because it can change the bound name. The matcher is conservative and does not resolve dynamic imports or prove semantic equivalence. Only exact module spellings in the selected language are in scope.

### TypeScript and JavaScript

Use `--language esm` with two bare package specifiers. For example, replace `@app/old` with `@app/new`. Supported forms include side-effect-only imports, default and namespace bindings, named aliases and TypeScript type-only imports on a single line. Only the quoted module is changed. Quote style, comments, names, CRLF and other strings are preserved.

The matcher covers JS, TS, MJS, CJS, MTS and CTS source extensions. Declaration files are protected. Files containing the requested spelling can be rejected for JSX or TSX, dynamic imports, CommonJS calls, re-exports, multiline or compound statements, regular expressions, ambiguous slash tokens, template substitutions or a competing target. Package resolution and type checking require separate verification.
