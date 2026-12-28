# Held-out terminal reads

Eight independently authored synthetic projects cover Python, JavaScript and TypeScript. Each uses a literal definition alongside plausible alternatives. The set was written without consulting the model, the driver or prior local results.

Materialize only the source files for each project in a fresh directory. Keep the fixture metadata outside that directory and send the prompt unchanged. Evaluate the returned value and source location against the held-out fields. Line numbers start at one.

Run the consistency check from this directory with `taskset -c 4 python3 -ISB test_cases.py`. It reads the fixture as data and never executes project code.
