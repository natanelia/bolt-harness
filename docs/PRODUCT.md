# Bolt in plain language

Bolt is a coding assistant for the terminal. Give it a bug and tell it how much time, memory and money it may use. It should hand back a proposed fix, the evidence for it and a clear account of anything still uncertain. You decide whether to use the change.

## An example

A map has three roads, A→B, A→C and B→A. You delete B. The app mistakenly keeps A→B.

A quick fix might delete every road. A test that only asks “Is B gone?” would pass. **Bolt also checks that A→C survives and your old map stays intact.** The first version checks 44 examples, including a road from B back to itself.

## How a repair works

1. Bolt makes a private copy of the selected source and confirms the reported failure.
2. It proposes a change, or takes a patch you already have.
3. A separate checker compares the original and changed versions in fresh, offline environments.
4. You see what changed, which checks ran, the time and cost, and the remaining risks. The original files stay in place.

When a result depends on something that changed, Bolt must check it again. We use [TLA+ and tla-ts](../formal/README.md) to explore mistakes in these rules, such as trusting a repair interrupted by a crash.

## What you can try today

The [interactive example](../evidence/report.html) shows the working fix and two convincing mistakes. The [Rust preview](../README.md) handles this specific bug in Python, JavaScript and TypeScript. Its local simulated agent costs $0. Repair checks currently run on Linux x86-64 with a dedicated guest. Other builds are for inspection and review, with [different levels of testing](PLATFORMS.md).

The longer-term goal is to handle bugs in your own projects, with a model you approve. The [full product requirements](PRD.md) describe that work.
