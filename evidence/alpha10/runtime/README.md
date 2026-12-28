# Permission and completion checks in the Linux preview

The recorded CLI is Linux x86-64 from `d893691cdd8aa414b46f7cd577969747e1479185`. Its SHA-256 is `486de4243c45810ce29954e9798472a3587e0a36422ce394c6a37d27fae2ff10`. Both tests used disposable projects, real terminals and a scripted local peer. No account was used.

[Permission changes](permissions.json) cover all ordered pairs between Read only (`r`), Trusted (`y`), Sandboxed (`s`) and Full access (`f`). Reselecting the same permission also replaces the grant. The 55 requests in the transition matrix shared one exact serialized local envelope outside the changing observation. The test checks usage continuity, host command eligibility, rejected stale citations and in-flight revocation. It cannot establish a provider cache hit.

An earlier test expected the interrupted command's private diagnostic on a terminal whose grant had just been revoked. The controller withheld that output and issued a recovery warning. The revised check requires the warning, task ID, possible host changes and refusal to retry on screen. On replay it requires the interruption diagnostic, one unresolved command and exit 6. It also confirms that the stopped process releases its file lock.

[Combined edit and finish](guided-finish.json) covers 16 tasks, including 11 cases with no candidate and a private-only proposal. The four direct saves were unverified. The terminal test script had digest `d61605fa45d2b663ced6f44bd19b6480111d718f231600e908cfe8e877a5b5a1`.

Run from the repository root on Linux with Python 3.11 or newer. Use a trusted executable and an existing private directory for `SCRATCH`. The permission test intentionally exercises a local command in a temporary folder.

```sh
python3 -ISB formal/check_permissions_runtime.py "$BH"
python3 -ISB formal/check_guided_finish_runtime.py "$BH" --scratch "$SCRATCH"
python3 -ISB formal/check_memory_runtime.py "$BH" --scratch "$SCRATCH"
python3 -EsB scripts/check_sandbox.py "$BH"
python3 -ISB scripts/check_sandbox_absence.py "$BH"
python3 -ISB scripts/check_sandbox.py "$BH" --guest
```

[Missing guest](absence.json) uses a fresh offline Linux namespace, system Python, the controller and the test scripts. Only the temporary test directories are writable. A fixed control program successfully wrote a marker inside the namespace. The test cleared the marker and asked Bolt to run that program in Sandboxed. Bolt stopped with exit 2, recorded no guest attempt or host change, preserved the draft in the composer and still opened a sibling file. The marker stayed absent. The launcher requires Bubblewrap, a merged `/usr` layout and `/usr/bin/python3`. It never stops or alters the machine’s Docker service.

On the Linux x86-64 host with the pinned offline guest, `scripts/check_sandbox.py "$BH" --guest` completed 41 requests with 107 scripted decisions. The expected exits were 16 successful answers, 14 partial results and 11 denials. This includes running two successive drafts in fresh guests without writing either source folder. These checks do not qualify other platforms, actual model decisions or arbitrary workloads.
