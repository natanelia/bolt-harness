# Three distant files in one Sandboxed chat

On Linux x86-64, Bolt 5.0.0-alpha.11 opened three unrelated branches from
one project, edited private copies together and exported the reviewed diff.
All three files were called `rules.py`. A fourth `rules.py` in the project
stayed separate. No original changed.

## Walkthrough

The generated project is at `<root>/apps/project`, with a fresh home at
`<root>/home`. Replace `<root>` with the absolute fixture location when
reading these examples. The driver supplies the real path.

| Requested line | Disk | Draft | Follow-up spelling |
|---|---|---|---|
| `@<root>/archive/north/pricing/src/rules.py:2` | PRICE = 11 | PRICE = 12 | `../../archive/…` |
| `@"~/Shared Rules/delivery/src/rules.py":2` | FEE = 21 | FEE = 22 | Quoted absolute path |
| `@../../services/west/stock/src/rules.py:2` | STOCK = 31 | STOCK = 32 | Absolute path |

1. Choose **Sandboxed** in `/permissions`. Local `/view` and `/find`
   inspect each branch, both before and after editing. For example,
   `/find @"~/Shared Rules/delivery/src" FEE` finds the value on disk.
   These 12 commands made zero model requests. A quoted line selector goes
   **after** the closing quote. Malformed view and search forms were refused.
2. Ask to increase each selected value by one. A scripted peer changed the
   three exact spans in one private batch. The next question named them in
   reverse order with different path spellings. Its three citations resolved
   to the private values. The local commands continued showing disk values.
3. Select the edit in `/review`. Bolt refused `/export` inside a source
   folder. A new external directory appeared only after explicit terminal
   confirmation. The 398-byte patch matched an independently built diff.
   The driver checked all original paths, file modes, preimages, postimages,
   reviewed report identity and package seal. The exported manifest contains
   original paths, so the test keeps it private and removes it at teardown.
4. Choose **Read only**. All six external lookups and another export were
   refused. The next question referenced only the project. The request
   contained none of the checked private markers. Returning to Sandboxed
   reopened the three original disk values. No earlier draft reattached.

Two independent PTY runs produced the same [normalized report](report.json).
Each used an authenticated local test socket, six synthetic decisions and
four audited task journals. The private edit is **partial and unverified**
because no project code ran. This checks targeted file access and publication.
It does not test guest isolation, real inference, speed or provider caching.

## Reproduce

Use Python 3.11+ from the repository root. The first two commands are
offline controls. The last two require Linux procfs, CPU 4, a PTY, Unix
sockets and `BH` set to the absolute path of the alpha.11 musl executable
whose SHA-256 is recorded in `report.json`.

```sh
D=experiments/sessions/distant-folders
python3 -ISB "$D/test_walk.py"
python3 -ISB "$D/walk.py" --check "$D/report.json"
OUT=$(mktemp -d)
taskset -c 4 nice -n 10 python3 -ISB "$D/walk.py" --run "$BH" > "$OUT/report.json"
cmp "$D/report.json" "$OUT/report.json"
```

The offline check compares the expected fixture and driver identities.
Only the live run observes terminal behavior and private package contents.
The published report omits temp paths, session and task IDs, confirmation
codes, local credentials and raw requests.
