---
name: review-boundaries
description: Compare a reported failure with a nearby behavior the change must preserve. Use for bug investigation and patch review.
---

Trace the disputed behavior to an approved source line and a caller or test. If review.pair is selected, use two specific literals. Check that the returned lines play the expected roles. Cite the file, line and span for each claim.

Give one concrete input with the observed and expected outcomes. If the expected outcome is unclear, ask about that example. Choose one nearby input where an overly broad fix would break valid behavior.

Separate predictions from observed results. Name which files and cases the evidence covers, which checks ran and what remains uncertain. Keep the current permissions and required checks.
