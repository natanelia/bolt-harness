# Local project holdout

The frozen set contains 12 independent read-only questions. Each of the three languages has two one-file and two two-file projects. Target position is balanced across two-file projects.

Keep the corpus and checks outside the agent's working directory. For each trial, place only that project's `files` in a clean directory and send only its `question`. Use `id` to associate the response with the private answer key. The key stores the exact case-sensitive `expected` text and its source location in `path` and one-based `line`.

Run the checks from this directory with the following command.

```sh
timeout 10s taskset -c 4 python3 -ISB test_cases.py
```

The tests check the frozen JSON hash, schema, balance, source format, question constraints and unique literal locations across the corpus. They inspect the data without running the projects. The digest identifies the reviewed revision and should change only for a deliberately revised holdout.
