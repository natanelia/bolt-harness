# Word boundaries after combining marks

[Issue 119](https://github.com/sindresorhus/camelcase/issues/119) reports an incorrect lowercase B in a decomposed spelling of caféBar. This is a public JavaScript development case.

[The original index.js](https://github.com/sindresorhus/camelcase/blob/v10.0.0/index.js) and [MIT license](license) come directly from `sindresorhus/camelcase` tag `v10.0.0`. Their Git blob IDs are `18bd32b0b55000b56f66657b9314464ac9e8510d` and `fa7ceba3eb4a9657a9db7f3ffca4e4e97a9019de`. Keep the license with these sources. Only the selected file may be imported in the offline guest. There is no package installation step.

The first three examples in [acceptance.json](acceptance.json) use the report's inputs and capitalization requirement. The report compares results after normalization. This exercise adds a stricter requirement to preserve the input's combining marks and their original order. Another 19 development examples cover multiple marks, a letter with no precomposed variant, supplementary code points, Greek, case options, punctuation and ordinary identifiers. The guest calls the module's default export. The host compares exact strings without normalizing either side. Eight examples require changed output and fourteen require preservation.

The selection and contract were prepared from the original release and the issue before consulting any upstream solution. Their author can see every example. Treat these examples as public development checks.
