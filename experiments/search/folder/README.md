# Two searches in another folder

Does a second search in the same live terminal get faster if Bolt compares the full new read against its previous completed identity?

## Plan

Use [the original two walks](../../../src/source/scan/folder.rs) at `070944f` and the new comparison at `54f45bc`. Build both revisions using isolated output directories, the same Linux x86-64 toolchain and `scripts/build_matrix.py --checkpoint --target linux-x86_64`. Use Linux PTYs with Sandboxed access to the **same** generated folder. Separate the profiles, grants and state. No model or repository code runs. A private offline fixture listens for requests so the test can detect an unintended call.

Measure 100 pairs after an excluded warm-up pair. The order is balanced and shuffled with seed 359812. Each trial starts with `/status` to retire the prior comparison, then two consecutive `/find-all @FOLDER` commands. Each looks for two distinct hits and one absence among the same 8,192 Python files at 512 bytes each. Compare every visible result to the expected command echo, counts, excerpts and locations. Check every original before and after. Two dry runs with the control in both slots checked the reader, including exact echo matching in the second run. They are excluded.

The primary observation is the paired ratio of time for the second search from writing the command until a new terminal input frame. Report first command and paired totals as well. Record scheduler CPU, PSS after each pair of commands, approximate process VmHWM and any throttling. Keep exact output and revalidation as independent requirements. This small timing experiment cannot measure model quality or remove the need for a complete first comparison.

Check file opens separately using [Linux inotify](../../../scripts/check_sandbox_walks.py). Watch two visible source files and one excluded file while changing permissions, adding, removing and changing a nonmatching file without changing size or mtime. A local comparison after a failed search must restart. The observers record opens after dispatch and never authorize the next read.

## Repeat

```sh
lab=experiments/search/folder
python3 -ISB "$lab/test_paired.py"
python3 -ISB scripts/check_sandbox_walks.py "$CONTROL" --control
python3 -ISB scripts/check_sandbox_walks.py "$REUSE"
taskset -c 3 python3 -ISB "$lab/paired.py" --twice "$CONTROL" --reuse "$REUSE" --capture "$OUT"
python3 -ISB "$lab/paired.py" --audit "$OUT"
```

## Measured on Linux x86-64

[All 100 pairs](results.jsonl) · Xeon Platinum 8573C · CPU 3 · Linux 6.18.64 · warm overlayfs · Rust release with the checkpoint feature · zero throttled periods reported in this interval. The machine is shared. Both terminal processes stayed open. Background test work and the longer terminal churn trial could overlap.

| Duration, p50 / p95 in ms | Two walks | Compare previous | Faster pairs | Median paired ratio |
| --- | ---: | ---: | ---: | ---: |
| First search | 139.445 / 217.435 | 140.103 / 215.301 | 50 / 100 | 1.000 |
| Second search | 139.128 / 176.249 | 70.056 / 102.438 | 98 / 100 | 0.507 |
| Both searches | 277.745 / 367.632 | 211.143 / 322.947 | 92 / 100 | 0.756 |

Both commands together used 276.140 / 357.997 ms of scheduler CPU on the original and 209.466 / 296.042 ms on the candidate. Median settled controller PSS was 4,976 KiB on each side. VmHWM was 5,220 and 5,156 KiB. PSS samples omit transient work and the other fixture processes. VmHWM is approximate.

The [first watcher](walks-a.json) counted 56 opens of the two visible files and the [second watcher](walks-b.json) counted 44. Both recorded zero opens of the excluded file. The six unchanged adjacent searches saved one open on **each** visible file. The other reads were unchanged. The [first controller](folders-a.json) and [second controller](folders-b.json) also agreed on all 18 local commands and six scripted chats. Run `python3 -ISB experiments/search/folder/audit.py` for those checks.

Keep the last full comparison for this narrow use. Every search still reads the current eligible bytes. The timing gain is specific to consecutive, unchanged local searches. It does not include setup, inference, a changed tree or an independent competitor. A live walk can observe different files at different moments. Both implementations require a separate stable snapshot for a point-in-time claim.
