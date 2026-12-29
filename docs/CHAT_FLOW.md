# Cancelling chat with terminal output paused

Run from the repository root with Python 3.11 or later. Capture needs a Unix PTY with standard Ctrl+S, Ctrl+Q and Ctrl+U settings and permission to bind a private Unix socket. The local peer accepts a synthetic request and waits for cancellation. It loads no model and uses no external account.

```sh
python3 -EsB scripts/check_chat_flow.py target/release/nymcode
python3 -EsB scripts/check_chat_flow.py target/release/nymcode --samples 100 --out flow.jsonl
python3 -EsB scripts/check_chat_flow.py target/release/nymcode --audit flow.jsonl
python3 -EsB scripts/test_check_chat_flow.py
```

The default is one functional check. For repeated trials each sample gets a fresh chat process, PTY, fixture peer and private home. Every sample counts. The script pauses display with Ctrl+S, verifies that a typed character stays hidden, sends `/stop` and observes the peer disconnect before resuming output with Ctrl+Q. It requires at least 25 ms of silence on each side of the cancellation interval.

| Interval | p95 limit |
| --- | ---: |
| Key to cooked terminal echo during the active request | 50 ms |
| Stop submission to the fixture reporting disconnection | 500 ms |
| Output resume to the restored editable prompt | 500 ms |
| Next key to a visible edit with terminal echo disabled | 50 ms |

The cancellation and resume thresholds are regression checks for this fixture. The test also checks that queued commands cannot change the selection, that the user can clear the draft and still read the approved file, and that replay yields one cancelled task with exit 130. It rejects controls that switch screens, erase scrollback or take over mouse selection. The separate `scripts/check_duplex11.py` test covers high-volume pipe traffic.

Use a new path for capture. The JSON Lines log contains bounded metadata, timings, outcome counts and digests. Offline audit checks the driver and fixture identities, unique tasks, setup, paused intervals, outcomes, checksum and nearest-rank statistics. Supply the binary to verify its hash or omit it to audit without the executable. Audit starts no processes. Keep the matching source revision for replay.
