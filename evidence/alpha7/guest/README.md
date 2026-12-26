# Guest checks during compilation and at rest

Both runs used the same Rust unit-test executable with feature `checkpoint` on Linux x86-64. Its SHA-256 was `9a0b584123b9fc6552eae16cf685325a962c35d24d35b47fb9adac355595a57f`. This test executable differs from the packaged CLI.

| Conditions | Python | JavaScript | TypeScript | Launcher cleanup |
| --- | --- | --- | --- | --- |
| [Concurrent compilation](compile-load.txt) | Matched | Matched | Limit exceeded | Passed |
| [After compilation](quiet.txt) | Matched | Matched | Matched | Passed |

The [test](../../../src/guest.rs) executes a two-file program in each language and checks both observations. The busy run failed. Its TypeScript observation was unavailable. The guest reports a combined execution or output limit, so the exact trigger is unknown. The second run changed the ambient workload and kept both the check and its limits. Two runs cannot establish a failure rate. They are separate functional trials and neither contributes a timing to the CLI comparison.

The [checkout repair](../offline/README.md) and [stale-link examples](../lanes/README.md) exercise the actual Linux x86-64 release CLI and the same guest profile.
