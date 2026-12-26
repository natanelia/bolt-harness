#!/bin/sh
# Quick, offline comparison of local file tools. No compilation or inference.
set -eu
umask 077
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
cycles=3
mode=auto
case "${1-}" in
    --local) mode=local; shift ;;
    --codex) mode=codex; shift ;;
esac
if [ "$#" -eq 2 ] && [ "$1" = "--cycles" ]; then
    cycles=$2
elif [ "$#" -ne 0 ]; then
    printf '%s\n' 'Usage: ./compare.sh [--local | --codex] [--cycles 100]' >&2
    exit 2
fi
case "$cycles" in ""|*[!0-9]*) printf '%s\n' 'Choose 1 to 1000 cycles.' >&2; exit 2;; esac
if [ "$cycles" -lt 1 ] || [ "$cycles" -gt 1000 ]; then
    printf '%s\n' 'Choose 1 to 1000 cycles.' >&2
    exit 2
fi
case "$(uname -sm)" in
    'Linux x86_64') platform=linux-x86_64 ;;
    'Linux aarch64'|'Linux arm64') platform=linux-arm64 ;;
    Linux\ *) printf '%s\n' 'Use a Linux x86-64 or ARM64 build.' >&2; exit 2 ;;
    *) printf '%s\n' 'The measured file comparison needs Linux.' >&2; exit 2 ;;
esac
# Never silently benchmark an older release left in dist/.
binary=
for candidate in "$here/bh" "$here/bin/$platform/bh" "$here/target/release/bh"; do
    if [ -f "$candidate" ] && [ -x "$candidate" ]; then
        binary=$candidate
        break
    fi
done
if [ -z "$binary" ]; then
    printf 'No executable bh for %s. Extract the matching Linux package or run cargo build --locked --release in the source root.\n' "$platform" >&2
    exit 2
fi
command -v python3 >/dev/null 2>&1 || { printf '%s\n' 'Python 3 is required for this benchmark.' >&2; exit 2; }
if [ "$mode" != local ] && { ! command -v codex >/dev/null 2>&1 || ! command -v rg >/dev/null 2>&1; }; then
    if [ "$mode" = codex ]; then
        printf '%s\n' 'The comparison needs Codex and ripgrep. Use --local to time Bolt alone.' >&2
        exit 2
    fi
    mode=local
fi
if [ ! -r /sys/fs/cgroup/cpu.max ] || ! grep -q '^model name' /proc/cpuinfo; then
    printf '%s\n' 'This measurement needs cgroup v2 and a model name in /proc/cpuinfo.' >&2
    exit 2
fi
lab=$(mktemp -d "$HOME/bolt-files.XXXXXXXX")
printf 'Using %s\nSaving results to %s/files.jsonl\n' "$binary" "$lab"
export TMPDIR="$lab"
if [ "$mode" = local ]; then
    exec python3 -EsB "$here/scripts/bench_local.py" "$binary" --cycles "$cycles" --out "$lab/files.jsonl"
fi
exec python3 -EsB "$here/scripts/compare_codex.py" "$binary" \
    --codex "$(command -v codex)" --cycles "$cycles" --out "$lab/files.jsonl"
