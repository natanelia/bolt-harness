#!/bin/sh
# Operator build, run only from a reviewed source copy.
set -eu
cd "$(dirname "$0")/.."
case "$(uname -sm)" in
  "Linux x86_64") ;;
  *) echo "This guest profile requires Linux x86-64." >&2; exit 2 ;;
esac
case "$#" in
  0) guest_only=0 ;;
  1) [ "$1" = "--guest-only" ] || exit 2
     guest_only=1 ;;
  *) exit 2 ;;
esac

socket=/var/run/docker.sock
if [ ! -S "$socket" ]; then socket="/run/user/$(id -u)/docker.sock"; fi
[ -S "$socket" ] || { echo "Start a local rootless Docker engine." >&2; exit 2; }
if [ -x /usr/local/bin/docker ]; then docker_cli=/usr/local/bin/docker
elif [ -x /usr/bin/docker ]; then docker_cli=/usr/bin/docker
else echo "The trusted local Docker CLI is missing." >&2; exit 2; fi
local_engine() {
  env -u DOCKER_HOST -u DOCKER_CONTEXT -u DOCKER_TLS -u DOCKER_TLS_VERIFY \
    -u DOCKER_CERT_PATH "$docker_cli" --host="unix://$socket" "$@"
}
profile=$(local_engine info --format '{{.OSType}} {{.Architecture}} {{json .SecurityOptions}}')
case "$profile" in
  "linux x86_64 "*name=rootless*) ;;
  *) echo "Rootless Docker on Linux x86-64 is required." >&2; exit 2 ;;
esac
case "$profile" in *name=seccomp*) ;; *) echo "Missing seccomp." >&2; exit 2 ;; esac
temp=$(mktemp -d)
trap 'rm -f "$temp/image-id"; rmdir "$temp"' EXIT
set -- build --iidfile "$temp/image-id" --build-arg "PRECOMPILE=1"
if [ -n "${CODEX_PROXY_CERT:-}" ]; then
  set -- "$@" --secret "id=proxy_ca,src=$CODEX_PROXY_CERT"
fi
local_engine "$@" guest
image=$(cat "$temp/image-id")
printf '%s\n' "$image" | grep -Eq '^sha256:[a-f0-9]{64}$' || exit 2
[ "$(local_engine image inspect --format '{{.Id}}' "$image")" = "$image" ] || exit 2
if [ "$guest_only" = 1 ]; then echo "$image"; exit 0; fi
echo "Pinning trusted guest $image in the Rust controller"
BOLT_TRUSTED_GUEST="$image" cargo build --locked --release --bin bh
echo "Use the newly built bh binary for this local image. Run bh doctor --live to test it."
