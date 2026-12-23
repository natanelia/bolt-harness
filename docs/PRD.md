# Bolt Harness • working product specification

**Source status** — Reconstructed from the two visible answers in [Audit Bolt PRD](https://chatgpt.com/share/6b2b6164-2068-83ec-8431-79b1049e2b16). The share labels its latest attachment `bolt-harness_v5.0_Master_PRD.md`, Revision 2. Neither copy yielded the Markdown or a preview. This document is a working specification derived from the discussion. Reconcile it against the actual attachment when available.

## Product direction from the shared discussion

Give developers a quick, independent way to decide whether a coding agent's patch works. Begin with **bh check** as a standalone verifier for output from Claude Code, Codex, Pi or any other producer. Build Bolt's own loop on the same verifier. When the next authorized step is already known, run it without asking a model. Preserve the developer's original files and keep recovery cheap.

| Problem | Direction |
| --- | --- |
| Plausible mistakes pass weak checks | Look for a small example that distinguishes the intended behavior from a wrong patch. Keep independent final checks even when cheap feedback is usually right. |
| Repeated work | Store decisions with their inputs. Invalidate on change. Turn repeated, understood tasks into reviewed deterministic operations. |
| Large mechanical changes | Specify transformations once and expand them locally using code structure. |
| Waiting for tools | Overlap independent, safe checks with other work. Throw away stale conclusions. |
| Struggling agents | Intervene based on the specific failure. Track time and spend after the first correct patch. |
| Runaway cost | Measure cost per successful task, including retries and cache effects. Budget the controller, tools, sandbox and local inference together. |
| Unreliable learning | Evaluate shortcuts independently on held-out cases. Retire guidance that no longer pays for itself. |

## Proposed targets from Revision 2's summary

| Measure | Target |
| --- | ---: |
| Warm CLI readiness | <100 ms |
| Keyboard response under output flooding | <50 ms p95 |
| First received token to display | <30 ms p95 |
| Single active controller and UI | 32 MiB |
| One controller, four active and six parked tasks | 64 MiB |
| Tool processing buffers | 128 KiB per stream |
| Resume 5,000 turns from a valid checkpoint | <150 ms p95 |

The discussion asks for Linux and Apple Silicon validation. This project also targets Windows and Intel macOS at the user's request for major operating systems. The cited experiments and hypothetical 10× example are motivation only. Product claims require new measurements with real repositories, an explicit baseline, independent tests and comparable cost.

## Engineering choices for the first release

These acceptance tests define this implementation's scope. They are provisional pending the full source.

1. Accept working changes, a staged index, a revision, or a standalone Git patch. Identify exactly which immutable Git tree was checked. Never reset, stash, clean, commit or switch the original checkout.
2. Run no project commands by default. A developer supplies explicit arguments or a reviewed plan. A patch cannot pick its own verifier. Document the distinction between disposable files and OS isolation.
3. Give each authorized check a fresh copy. Identify timeouts, launch failures, failed assertions and stale inputs. Preserve a bounded diagnostic tail. Make the overall outcome usable from a terminal and CI.
4. Require a fresh unconditional final check to claim verification. Optional targeted or reusable evidence may accelerate feedback. A distinguishing test should fail on the base and pass on the candidate.
5. Provide deterministic editing and a bounded patch proposal loop without handing the proposer the ability to change the verification policy. Stop at the first verified candidate. Produce a reviewable patch without applying it to the user's files.
6. Exercise OS-specific process supervision, Unicode paths, binary patches, newlines, cancellation, noisy output and concurrent edits. Supply reproducible tests and platform-specific artifacts. Distinguish cross-compilation from native execution.
