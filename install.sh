#!/bin/bash
# NymCode source installer. Run from a trusted checkout or pipe from the repository.
nymcode_install() (
    set -euo pipefail
    case ${1-} in
        -h|--help) printf 'Install NymCode from source · bash install.sh [--verify]\n'; exit 0 ;;
        --verify|'') ;;
        *) printf 'Usage: bash install.sh [--verify]\n' >&2; exit 1 ;;
    esac
    (( $# <= 1 )) || exit 1
    command -v cargo >/dev/null || { echo 'NymCode requires Rust 1.91+, Cargo and a C toolchain.' >&2; exit 1; }
    [[ $EUID != 0 && ${HOME-} == /* && $HOME != / && -d $HOME && -O $HOME ]] ||
        { echo 'Run as your own user with a private home directory.' >&2; exit 1; }
    if [[ -n ${BASH_SOURCE[0]-} ]]; then
        root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
        [[ -f $root/Cargo.toml && -f $root/crates/nymcode-core/Cargo.toml ]] ||
            { echo 'Run install.sh from the full NymCode checkout.' >&2; exit 1; }
        cd "$root"
        if [[ ${1-} == --verify ]]; then
            cargo check --locked --features checkpoint --bin nymcode
            exit
        fi
        source_args=(--path "$root")
    else
        [[ ${1-} != --verify ]] || { echo 'Verify from a local checkout.' >&2; exit 1; }
        # Never select a manifest or Cargo configuration from the caller's project.
        cd "$HOME"
        source_args=(--git https://github.com/natanelia/bolt-harness.git --branch main)
    fi
    cargo install --locked --features checkpoint --bin nymcode --root "$HOME/.local" "${source_args[@]}"
    printf 'Launch NymCode with %s/.local/bin/nymcode\n' "$HOME"
)
nymcode_install "$@"
