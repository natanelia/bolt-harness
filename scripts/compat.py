#!/usr/bin/env python3
"""Run a reviewed release natively on Linux x86-64 or in an offline ARM or Wine fixture."""
import argparse
import io
import os
import platform
from pathlib import Path
import re
import stat
import subprocess
import tarfile
import tempfile

from package import TARGETS, inspect_native, require, sha

ROOT = Path(__file__).resolve().parents[1]
# The carriers contain test runtimes only. There are no host mounts.
IMAGES = {
    "windows-arm64": "sha256:00f192b3578f4c3ec076089055f90ce7e465bda971d3894bb6dc12a63ee38d02",
    "windows-x86_64": "sha256:9c06bd75343661978b8ae5ffed3a26ca7c7399f519555a326a9407c27de4c124",
    "linux-arm64": "sha256:e43bb54d7965c11dad37e0185c3fa5e151defe6bd75535495d06b672f41025c3",
}
WINE = r"""
set -eu
export HOME=/tmp/home WINEPREFIX=/tmp/home/prefix
export XDG_RUNTIME_DIR=/tmp/home WINEDEBUG=-all,err+module WINEDLLOVERRIDES=mscoree,mshtml=
cd /tmp/home
chmod 0700 nymcode.exe
runner=$(command -v wine64 || command -v wine)
"$runner" --version
if [ -n "${WINESERVER-}" ]; then "$WINESERVER" -p600; fi
nymcode() { "$runner" /tmp/home/nymcode.exe "$@"; }
"""
LINUX = r"""#!/bin/sh
trap '/bin/busybox poweroff -f' EXIT
set -eu
export PATH=/bin HOME=/tmp
/bin/busybox --install -s /bin
mount -t proc proc /proc
mount -t devtmpfs devtmpfs /dev
uname -msr
cd /tmp
"""
ARM_BOOT = r"""
set -eu
mkdir -p /tmp/root
cd /tmp/root
mkdir -p tmp bin dev proc
cp /vm/busybox bin/busybox
ln -s busybox bin/sh
tar -xf -
chmod 0555 init bin/nymcode
find . | cpio --quiet -o -H newc > /tmp/full.cpio
exec timeout 180 qemu-system-aarch64 -M virt,accel=tcg -cpu cortex-a72 -smp 1 -m 256 -nodefaults -serial stdio -nic none -monitor none -display none -no-reboot -kernel /vm/linux -initrd /tmp/full.cpio -append "console=ttyAMA0 quiet loglevel=0 rdinit=/init panic=-1 random.trust_cpu=on"
"""

def engine_args():
    cli = next(Path(p) for p in ("/usr/local/bin/docker", "/usr/bin/docker") if Path(p).is_file())
    sock = next(Path(p) for p in ("/var/run/docker.sock", f"/run/user/{os.geteuid()}/docker.sock") if Path(p).is_socket())
    require(not sock.stat().st_mode & stat.S_IWOTH, "Unsafe local socket")
    return [cli, "--host=unix://" + str(sock), "--config=/var/empty/nymcode-no-credentials"]

def native_linux(capture, out):
    require(platform.system() == "Linux" and platform.machine() == "x86_64",
            "This profile requires native x86-64 Linux")
    label = "linux-x86_64"
    data = (capture/"bin"/TARGETS[label]/"nymcode").read_bytes()
    inspect_native(label, data)
    script = (ROOT/"scripts/smoke.sh").read_bytes()
    # Execute a private copy of the exact inspected bytes in a clean directory.
    # No user or provider settings are inherited.
    with tempfile.TemporaryDirectory(prefix="nymcode-protocol-") as tmp:
        path = Path(tmp)
        binary = path/"nymcode"
        binary.write_bytes(data)
        binary.chmod(0o500)
        env = dict(PATH="/usr/bin:/bin", HOME=tmp, LANG="C", LC_ALL="C")
        result = subprocess.run(["/bin/sh", "-s"], cwd=tmp, env=env, timeout=60,
                                input=b'nymcode() { "$HOME/nymcode" "$@"; }\n' + script,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        text = result.stdout.decode("utf-8").strip()
        require(result.returncode == 0 and text.endswith("NYMCODE-PORTABLE-PASS") and
                sha(binary.read_bytes()) == sha(data),
                f"Native test failed with exit {result.returncode}.\n{ascii(text[-1600:])}")
    with out.open("x", encoding="utf-8") as f:
        f.write(f"Profile  {label}  native\nExecutable SHA-256  {sha(data)}\n"
                f"Smoke SHA-256  {sha(script)}\nLinux {platform.release()} x86_64\n{text}\n")
    print(f"Passed {label} native smoke test")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=["linux-x86_64", *IMAGES])
    parser.add_argument("capture", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if args.profile == "linux-x86_64":
        return native_linux(args.capture, args.out)
    profile, image = args.profile, IMAGES[args.profile]
    linux = profile == "linux-arm64"
    emulated_wine = profile == "windows-arm64"
    filename = "nymcode" if linux else "nymcode.exe"
    data = (args.capture / "bin" / TARGETS[profile] / filename).read_bytes()
    inspect_native(profile, data)
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C"}
    engine = engine_args()
    probe = subprocess.check_output([*engine, "info", "--format", "{{.OSType}} {{.Architecture}} {{json .SecurityOptions}}"],
                                    cwd="/", env=env, timeout=12)
    require(probe.startswith(b"linux x86_64 ") and b"name=rootless" in probe and b"name=seccomp" in probe, "Unsupported test engine")
    smoke = (ROOT/"scripts/smoke.sh").read_bytes()
    script = (LINUX if linux else WINE) + smoke.decode("utf-8")
    stdin = io.BytesIO()
    with tarfile.open(fileobj=stdin, mode="w") as t:
        for name, content in [("bin/nymcode" if linux else filename, data), ("init" if linux else "run.sh", script.encode())]:
            item = tarfile.TarInfo(name)
            item.size, item.mode = len(content), 0o755
            t.addfile(item, io.BytesIO(content))
    tmp = "/tmp:rw,noexec,nosuid,nodev,size=320m,mode=1777" if linux or emulated_wine else "/tmp:rw,nosuid,nodev,size=1024m,mode=1777"
    flags = ["--rm", "--pull=never", "--network", "none", "--read-only", "--user", "65534:65534",
             "--tmpfs", tmp, "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
             "--log-driver", "none", "--ulimit", "core=0:0", "-i"]
    suffix = []
    if not emulated_wine:
        flags.extend(["--entrypoint", "/bin/sh"])
        suffix = ["-ec", ARM_BOOT if linux else "mkdir -m 0700 /tmp/home; cd /tmp/home; tar -xf -; sh run.sh"]
    proc = subprocess.run([*engine, "run", *flags, image, *suffix], cwd="/", env=env,
                          input=stdin.getvalue(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          timeout=1600 if emulated_wine else 245)
    raw = proc.stdout.decode("utf-8", "replace").replace("\r", "")
    result = re.sub(r"\033\[[0-9;]*m", "", raw)
    require(proc.returncode == 0 and "NYMCODE-PORTABLE-PASS" in result and "unsupported host profile" in result,
            f"Compatibility test failed with exit {proc.returncode}.\n{ascii(result[-1600:])}")
    require(all(ch in "\n\t" or ch.isprintable() for ch in result), "Unexpected terminal characters")
    require(("aarch64" in result) == (linux or emulated_wine), "Wrong guest architecture")
    with args.out.open("x", encoding="utf-8") as f:
        f.write(f"Profile  {profile}  compatibility only\nExecutable SHA-256  {sha(data)}\nSmoke SHA-256  {sha(smoke)}\nCarrier  {image}\n\n{result.strip()}\n")
    print(f"Passed {profile} compatibility smoke test")

if __name__ == "__main__":
    main()
