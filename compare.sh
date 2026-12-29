#!/bin/sh
# Quick, offline comparison of local file tools. No compilation or inference.
set -eu
umask 077
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
usage() {
    cat <<'USAGE'
Usage: ./compare.sh [--local | --codex] [--cycles N]
       ./compare.sh --recorded | --recorded-alpha11 | --recorded-alpha10 | --recorded-alpha9 | --recorded-alpha8 | --recorded-alpha7

  --local      Time NymCode alone on four generated file tasks (default).
  --codex      Also run an installed Codex CLI with ripgrep on shared tasks.
  --cycles N   Measured cycles after warm-up, 1 to 1000 (default 3).
               Use 100 for a longer run on a quiet machine.
  --recorded   Replay the alpha.12 five-CLI study offline.
  --recorded-alpha11
               Replay the historical alpha.11 reports offline.
  --recorded-alpha10
               Replay the historical alpha.10 reports offline.
  --recorded-alpha9
               Replay the historical alpha.9 reports offline.
  --recorded-alpha8
               Replay the historical alpha.8 reports offline.
  --recorded-alpha7
               Replay the historical alpha.7 reports offline.
USAGE
}
cycles=3
mode=local
case "${1-}" in
    -h|--help) usage; exit 0 ;;
    --local) shift ;;
    --codex) mode=codex; shift ;;
    --recorded|--recorded-alpha11|--recorded-alpha10)
        if [ "$#" -ne 1 ]; then usage >&2; exit 2; fi
        exec python3 -ISB "$here/scripts/cli_preview.py" "$1" ;;
    --recorded-alpha9|--recorded-alpha8|--recorded-alpha7)
        if [ "$#" -ne 1 ]; then usage >&2; exit 2; fi
        if [ "$1" = --recorded-alpha9 ]; then shift; fi
        exec python3 -EsB "$here/scripts/compare_recorded.py" "$@" ;;
esac
if [ "$#" -eq 2 ] && [ "$1" = "--cycles" ]; then
    cycles=$2
elif [ "$#" -ne 0 ]; then
    usage >&2
    exit 2
fi
case "$cycles" in ""|*[!0-9]*|?????*) printf '%s\n' 'Choose 1 to 1000 cycles.' >&2; exit 2;; esac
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
for candidate in "$here/nymcode" "$here/bin/$platform/nymcode" "$here/target/release/nymcode"; do
    if [ -f "$candidate" ] && [ -x "$candidate" ]; then
        binary=$candidate
        break
    fi
done
if [ -z "$binary" ]; then
    printf 'No executable nymcode for %s. Extract the matching Linux package or run cargo build --locked --release in the source root.\n' "$platform" >&2
    exit 2
fi
command -v python3 >/dev/null 2>&1 || { printf '%s\n' 'Python 3 is required for this benchmark.' >&2; exit 2; }
if [ "$mode" = codex ] && { ! command -v codex >/dev/null 2>&1 ||
                           ! PATH=/usr/local/bin:/usr/bin:/bin command -v rg >/dev/null 2>&1; }; then
    printf '%s\n' 'The comparison needs Codex and system ripgrep. Use --local to time NymCode alone.' >&2
    exit 2
fi
if [ ! -r /sys/fs/cgroup/cpu.max ] || ! grep -q '^model name' /proc/cpuinfo; then
    printf '%s\n' 'This measurement needs cgroup v2 and a model name in /proc/cpuinfo.' >&2
    exit 2
fi
lab=$(mktemp -d "$HOME/nymcode-files.XXXXXXXX")
printf 'Using %s\nSaving results to %s/files.jsonl\n' "$binary" "$lab"
export TMPDIR="$lab"
if [ "$mode" = local ]; then
    printf '%s\n' 'Use --codex to run a paired test or --recorded to replay five CLI reports offline.'
    set -- python3 -EsB "$here/scripts/bench_local.py" "$binary"
else
    printf '%s\n' 'Starting Codex with an empty profile for the paired file checks.'
    set -- python3 -EsB "$here/scripts/compare_codex.py" "$binary" --codex "$(command -v codex)"
fi
set -- "$@" --cycles "$cycles" --out "$lab/files.jsonl"
# Each driver bounds individual operations. Also bound the entire short run,
# including the Python and Codex startup paths, wherever coreutils is available.
if [ "$cycles" -le 3 ] && command -v timeout >/dev/null 2>&1; then
    timeout -k 2 15 "$@" || {
        status=$?
        if [ "$status" = 124 ] || [ "$status" = 137 ]; then
            printf '%s\n' 'Quick run stopped. The 15 s limit or a process kill left the report incomplete.' >&2
        fi
        exit "$status"
    }
else
    exec "$@"
fi
