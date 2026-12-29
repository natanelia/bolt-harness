# Compatibility lab

These environments exercise the offline interface on x86-64 Linux without a native Windows or ARM machine. They have no authority to verify repairs. The repair guest has its own [runner profile](../docs/RUNNER.md). No compatibility image, Windows installation or emulator ships in the CLI archives.

Build from a trusted source tree on a local rootless Linux engine. The commands below target the conventional local socket. For a user socket, set `endpoint` to the corresponding `unix:///run/user/UID/docker.sock` first. Keep the engine, input files, guest IDs and test executables outside candidate control. Do not provide credentials to an image.

## Prepare the lab

The first two builds need access to the pinned Alpine base and distribution packages. Alpine verifies package signatures. The ARM image contains an AArch64 kernel, a static BusyBox and the QEMU system emulator. The x64 Wine image runs a Windows console program in a fresh session. Image IDs depend on build metadata and installed package versions. A missing pin should stop the build for review.

```sh
endpoint=unix:///var/run/docker.sock
workspace=$(mktemp -d)
docker --host="$endpoint" build --iidfile "$workspace/arm.id" \
    --tag bolt-arm-vm:lab lab/arm64
docker --host="$endpoint" build --tag bolt-compat:lab --iidfile "$workspace/wine.id" lab/windows-x86_64
ARM_IMAGE_ID=$(cat "$workspace/arm.id")
WINE_IMAGE_ID=$(cat "$workspace/wine.id")
```

The [platform guide](../docs/PLATFORMS.md) lists the Rust targets, cross-build and test commands. Use `scripts/build_compat_tests.py` on the same source tree as the release. Its unit harness contains the Rust tests. Its second harness starts the release executable at a fixed guest path. The commands below assume `binaries` points to the architecture directories produced by `scripts/build_matrix.py`.

```sh
binaries=/tmp/bolt-build/bin
python3 scripts/build_compat_tests.py --out "$workspace/tests"
python3 scripts/compat.py --profile linux-arm64 --image "$ARM_IMAGE_ID" \
    --binary "$binaries/aarch64-unknown-linux-musl/bh" \
    --tests "$workspace/tests/linux-arm64" --out "$workspace/arm.log"
python3 scripts/compat.py --profile windows-x86_64 --image "$WINE_IMAGE_ID" \
    --binary "$binaries/x86_64-pc-windows-gnu/bh.exe" \
    --tests "$workspace/tests/windows-x86_64" --out "$workspace/wine.log"
```

## Windows on ARM

A separate Linux AArch64 machine runs Wine's ARM64 Windows loader. This test uses software emulation at two boundaries. The Debian package subset supports console testing only. It excludes a complete desktop, audio and multimedia setup. There is no native Windows kernel or registry.

[The locked package list](windows-arm64/debian.lock.json) comes from Debian 13.8 trixie main for ARM64. The index was verified against the clear-signed `InRelease` file using the Debian archive keyring and `sqv`. Its SHA-256 and those of the selected Debian archives are recorded in the lock. The packer verifies each archive before using `dpkg-deb --fsys-tarfile` to stream its files into a new compressed Linux ramdisk. It never installs packages or runs maintainer scripts. Use a trusted copy of the lock. Refresh it only after independently verifying a new signed index and reviewing the changes.

This step needs Python 3.11 or newer, curl and dpkg-deb. It downloads the selected packages unless `--offline` is supplied. The image build uses only the local ARM environment and a fresh directory containing the generated archive and three trusted files. The runtime gives QEMU 2,304 MiB guest RAM and a 1,500-second timeout.

```sh
mkdir "$workspace/image"
cp lab/windows-arm64/Dockerfile lab/windows-arm64/init lab/windows-arm64/boot "$workspace/image/"
python3 lab/windows-arm64/pack.py --cache "$workspace/debs" \
    --out "$workspace/image/wine.cpio.gz"
test "$(docker --host="$endpoint" image inspect --format '{{.Id}}' bolt-arm-vm:lab)" = "$ARM_IMAGE_ID"
docker --host="$endpoint" build --network=none --pull=false \
    --iidfile "$workspace/wine-arm.id" "$workspace/image"
python3 scripts/compat.py --profile windows-arm64 --image "$(cat "$workspace/wine-arm.id")" \
    --binary "$binaries/aarch64-pc-windows-gnullvm/bh.exe" \
    --tests "$workspace/tests/windows-arm64" --out "$workspace/wine-arm.log"
```

Every test carrier has a read-only root, private temporary storage, no network, no host mounts and no added Linux capabilities. The harness sends just the approved synthetic export, release executable and selected test programs. The ARM Windows runner also receives the fixed smoke-test script. Runtime logs capture version, binary digests and individual outcomes. Passing these tests cannot establish native permissions, filesystem persistence, performance, signing, security prompts or support for a new repair guest.

## Console and slow-reader tests

The [Rust lab](console/src/main.rs) is a separate program. It runs the selected, trusted executable against a fresh 512 KiB file. Eight overlapping searches produce 320 previews. In the first run the lab verifies the answers. In the second it deliberately holds the read end of the pipe open without consuming the response. The full reply must exceed the pipe capacity for the second run to be meaningful. On the tested hosts it was 80,438 bytes. Run the probe only with a trusted executable and an ordinary pipe smaller than that size.

The default native invocation also interrupts a third test after the plan appears. On Unix the target is the lab's own unreaped child. On Windows the separate native probe would request Ctrl+Break for a fresh process group. Use `--pipes` after the path to restrict the native invocation to the two pipe checks.

```sh
manifest=lab/console/Cargo.toml
cargo run --locked --manifest-path "$manifest" -- \
    "$binaries/x86_64-unknown-linux-musl/bh"
```

For the Windows compatibility tests, the Rust probe runs only the two pipe checks. The [Linux terminal helper](console/keyboard.c) then starts a new Wine process on a new pseudo-terminal. It types one Ctrl+C after the plan. The test checks the cancellation JSON and process exit independently. No key reaches a real desktop terminal. The Wine image on x86-64 keeps the Linux helper in its read-only layer. The Windows ARM lab receives the helper inside its temporary Linux VM.

```sh
export CARGO_TARGET_DIR="$workspace/targets"
mkdir "$workspace/terminal"
cp lab/console/Dockerfile "$workspace/terminal/"
for arch in x86_64 aarch64; do
    case "$arch" in
        x86_64) triple=x86_64-pc-windows-gnu ;;
        aarch64) triple=aarch64-pc-windows-gnullvm ;;
    esac
    CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_DEV_STRIP=symbols \
      cargo zigbuild --locked --manifest-path "$manifest" --target "$triple"
    zig cc -std=c17 -Os -Wall -Wextra -Werror -static -s -target "$arch-linux-musl" \
      lab/console/keyboard.c -o "$workspace/keyboard-$arch"
done
cp "$workspace/keyboard-x86_64" "$workspace/terminal/terminal"
test "$(docker --host="$endpoint" image inspect --format '{{.Id}}' bolt-compat:lab)" = "$WINE_IMAGE_ID"
docker --host="$endpoint" build --network=none --pull=false \
    --iidfile "$workspace/key.id" "$workspace/terminal"
python3 scripts/compat.py --profile windows-x86_64 --image "$(cat "$workspace/key.id")" \
    --binary "$binaries/x86_64-pc-windows-gnu/bh.exe" \
    --console-probe "$CARGO_TARGET_DIR/x86_64-pc-windows-gnu/debug/bolt-console-lab.exe" \
    --terminal-helper "$workspace/keyboard-x86_64" --out "$workspace/console-x64.log"
python3 scripts/compat.py --profile windows-arm64 --image "$(cat "$workspace/wine-arm.id")" \
    --binary "$binaries/aarch64-pc-windows-gnullvm/bh.exe" \
    --console-probe "$CARGO_TARGET_DIR/aarch64-pc-windows-gnullvm/debug/bolt-console-lab.exe" \
    --terminal-helper "$workspace/keyboard-aarch64" --out "$workspace/console-arm64.log"
```

### Investigating programmatic Ctrl+Break

The [x64 diagnostic](../evidence/platforms/windows-x86_64-break-diagnostic.txt) used [a separate terminal wrapper](console/diagnostic/tty.c) to launch the Rust lab with `--interrupt`. The console API reported a successful request, but the child never produced a terminal event or reported its exit during the 15-second interval. The probe stopped the child and failed. This experiment used a private console and a fresh nonzero process group. It is separate from typing the Ctrl+C key.

A [small standalone process](console/diagnostic/src/main.rs) repeats the API request without running Bolt. Its parent starts a plain child, a child with a handler and a child with a handler that receives a Ctrl+Break request. A successful callback prints `received` and returns 31. Check the **child** results individually. The parent can finish even if a child reports a missing interrupt. In Wine the first two children exited successfully. The third exited 1 without reporting the callback.

To investigate on a native Windows machine, choose a private test console. Both commands below exercise only children created by the probe. The control program uses a new working directory for its three synthetic observation files.

```powershell
$control = (Resolve-Path lab\console\diagnostic\Cargo.toml).Path
$probe = (Resolve-Path lab\console\Cargo.toml).Path
$bh = (Resolve-Path bin\windows-x86_64\bh.exe).Path
$work = New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid().ToString()))
Push-Location $work.FullName
try {
    cargo run --locked --manifest-path $control
    cargo run --locked --manifest-path $probe -- $bh --interrupt
} finally {
    Pop-Location
}
```

A successful Ctrl+C observation in a pseudo-terminal cannot settle whether the Windows API works on a particular host. Keep programmatic Ctrl+Break unverified until the independent control and Bolt both acknowledge it.
