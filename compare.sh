#!/bin/sh
# Quick, offline comparison of local file tools. No compilation or inference.
set -eu
umask 077
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
cycles=3
if [ "$#" -eq 2 ] && [ "$1" = "--cycles" ]; then
    cycles=$2
elif [ "$#" -ne 0 ]; then
    printf '%s\n' 'Usage: ./compare.sh [--cycles 100]' >&2
    exit 2
fi
case "$cycles" in ""|*[!0-9]*) printf '%s\n' 'Choose 1 to 1000 cycles.' >&2; exit 2;; esac
if [ "$cycles" -lt 1 ] || [ "$cycles" -gt 1000 ]; then
    printf '%s\n' 'Choose 1 to 1000 cycles.' >&2
    exit 2
fi
if [ "$(uname -s)" != Linux ]; then
    printf '%s\n' 'The measured file comparison needs Linux.' >&2
    exit 2
fi
for tool in python3 codex rg; do
    command -v "$tool" >/dev/null 2>&1 || {
        printf 'Missing local executable %s\n' "$tool" >&2
        exit 2
    }
done
case "$(uname -m)" in
    x86_64) platform=linux-x86_64 ;;
    aarch64|arm64) platform=linux-arm64 ;;
    *) printf '%s\n' 'Use a Linux x86-64 or ARM64 build.' >&2; exit 2 ;;
esac
if [ ! -r /sys/fs/cgroup/cpu.max ] || ! grep -q '^model name' /proc/cpuinfo; then
    printf '%s\n' 'This measurement needs cgroup v2 and a model name in /proc/cpuinfo.' >&2
    exit 2
fi
for binary in "$here/bh" "$here/bin/$platform/bh" "$here/target/release/bh" "$here/dist/alpha6/$platform/bh"; do
    [ -x "$binary" ] && break
done
if [ ! -x "$binary" ]; then
    printf '%s\n' 'Use a binary package or build bh first with cargo build --locked --release.' >&2
    exit 2
fi
lab=$(mktemp -d "$HOME/bolt-files.XXXXXXXX")
printf 'Saving results to %s/files.jsonl\n' "$lab"
export TMPDIR="$lab"
exec python3 -EsB "$here/scripts/compare_codex.py" "$binary" \
    --codex "$(command -v codex)" --cycles "$cycles" --out "$lab/files.jsonl"
