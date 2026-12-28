# Tab to pick a file

How long does a developer wait for a name? Can they keep typing while Bolt looks it up?

## Plan

Start with the first picker at `6b139b0`. Measure Tab to a usable menu in a real Linux x86-64 terminal, once for a small directory, once for a prefix matching all 8,192 generated names, and once for a prefix naming a single file out of 8,192. Include grant verification and editor rendering. Separately press another key immediately after Tab for the broad query, measure key to echo, and reject a stale list or an unintended submission. Check the exact rows and ordering, permission boundary, unchanged files and lack of model requests. Report PSS, descriptors and live threads after the editor settles. Track CPU time for the whole process, including any worker that has exited.

Use isolated offline sessions with identical grants and the same test data. Hold both UI and worker to CPU 3. Use one recorded warm-up before each set of 100 measured trials. Use a preliminary single-build run to identify costs. If the measurements justify a change, compare both versions in fresh terminals, randomize the order with seed 120290, balance first position, report p50, p95, wins and median paired ratios. The primary measure is time to the broad 8,192-name result. Preserve the prefix limit, filtering, fresh authority, keyboard behavior and no file body reads as separate requirements.

The first target is one terminal frame at 60 Hz (16.7 ms) for a small menu and p95 below 50 ms for a key during a lookup. Dense results may take longer. A single generated directory cannot establish a general improvement. Unusual results need a separate repeat before drawing conclusions.
