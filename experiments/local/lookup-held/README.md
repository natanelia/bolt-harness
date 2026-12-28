# Held-out lookup cases

Keep this directory out of development prompts and tuning. The UTF-8 file
`cases.json` contains 24 independent synthetic projects. Each has one or two
root-level source files of 3–28 lines and at most 2 KiB each. Each language
has four projects of each size, including one abstention per size.

Only `files` and `question` are inputs. The remaining fields identify the
case and record the answer key. `path` is the bare filename referenced in
the question. `expected` is the exact unquoted string or decimal text, and
`line` counts from one, including blank lines. Both are null when the
request has no uniquely determined answer.

Run `taskset -c 4 python3 -ISB test_cases.py` from this directory for
offline checks of the structure, balance, uniqueness and citation labels.
The checks read the source as text and never execute the sample projects.
