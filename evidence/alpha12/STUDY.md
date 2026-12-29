# Replaying the offline comparison

Use [the lab instructions](../../docs/CLI_LAB12.md) to inspect this release or collect new data. These notes describe how the existing protocol ran. They are retrospective.

## Scope

- The [Linux controller](platforms/README.md) came from `b0ab6b8`. [The study driver](../../scripts/revision3_cli.py) checks executable identity, client versions, the scripted tasks and the required outputs before reporting a result.
- The clients are Bolt, Codex, Claude Code, Pi and Antigravity. The first screen may be a sign-in prompt. The file tasks include only clients with a matching offline adapter. The provider is scripted. A run cannot establish the quality of a model, cache pricing or the time a developer would take to accept a patch.
- The host had a four-CPU quota. The full CLI comparison used CPUs 2–4. The [file trials](files/README.md) used CPUs 0–3 while the longer CLI experiment was active. Builds, tests and other processes shared the host. There was no dedicated-core guarantee. Treat tail timings accordingly.
- The separate search and read measurements use warm files and fixed queries. Each condition includes a warm-up and 100 randomized rounds. The three-reader search is optional. An exact result matters before we compare time.

## Attempts and exclusions

A one-round smoke test checked the setup. The first 100-round CLI attempt stopped during the command stage after the warm-up and 46 complete measured rounds. The old diagnostic reported a failed condition in `measure_cli.py` without identifying which check failed. Its cause remains unknown. We added failure details to the driver before restarting in a separate directory. The partial attempt contributes no rows to the published distributions. The interrupted attempt and the smoke test are excluded from all timing comparisons. No timeouts or losses within a completed series may be silently dropped.

For independent real-world comparisons see the [field study design](../../docs/PILOT.md). The offline protocol leaves that study open.
