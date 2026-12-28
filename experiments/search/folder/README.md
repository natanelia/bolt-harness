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
