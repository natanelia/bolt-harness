#!/usr/bin/env python3
"""Linux-only failure injection for a reviewed release on disposable fixtures.

This script starts its own tasks and deliberately interrupts only those PIDs.
It does not read a working checkout, pass host mounts, or retry effects.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import signal
import shutil
import stat
import subprocess
import tempfile
import time

import ci_check as ci
from report import require


# The full disk is a dedicated 4 KiB tmpfs inside a disposable container.
# A deliberately long synthetic project path makes the prepared receipt
# exceed one page. The second task encounters a full volume at its first frame.
DISK_TEST = r"""
set -eu
cd /tmp
cat > bh
test "$(sha256sum bh | cut -d ' ' -f 1)" = "$1"
chmod 0500 bh
part=$(printf '%0200d' 0)
root=/tmp
for i in 1 2 3 4 5 6 7 8 9 10; do
  root="$root/$part"
  mkdir "$root"
done
./bh fixture --out "$root/sample" >/dev/null
trial() {
  code=0
  ./bh --json --state "/full/$1" --timeout 0 fix --base "$root/sample" > "/tmp/$1" || code=$?
  test "$code" = 6
  tail -n 1 "/tmp/$1"
  set -- /full/"$1"/*.bolt
  test "$#" = 1
  wc -c < "$1"
  id=$(basename "$1" .bolt)
  for action in review export; do
    code=0
    if [ "$action" = export ]; then
      ./bh --state "$(dirname "$1")" --json export "$id" --out /tmp/forbidden >/tmp/result || code=$?
    else
      ./bh --state "$(dirname "$1")" --json review "$id" >/tmp/result || code=$?
    fi
    test "$code" = 6
    test ! -e /tmp/forbidden
    tail -n 1 /tmp/result
  done
}
trial partial
trial full
if dd if=/dev/zero of=/full/probe bs=1 count=1 2>/tmp/diagnostic; then exit 1; fi
grep -q 'No space left on device' /tmp/diagnostic
echo DISK-FULL-CONFIRMED
"""


def engine_args():
    cli = next(Path(p) for p in ("/usr/local/bin/docker", "/usr/bin/docker") if Path(p).is_file())
    socket = next(Path(p) for p in ("/var/run/docker.sock", f"/run/user/{os.geteuid()}/docker.sock")
                  if Path(p).is_socket())
    st = socket.stat()
    require(not st.st_mode & stat.S_IWOTH, "Unsafe local socket")
    return [cli, "--host=unix://"+str(socket), "--config=/var/empty/bolt-no-credentials"]


class Lab:
    def __init__(self, binary, folder):
        self.binary = binary
        self.work = folder
        self.docker = engine_args()
        self.env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C"}
        response = self.engine(["info", "--format", "{{.OSType}} {{.Architecture}} {{json .SecurityOptions}}"])
        require(response.startswith(b"linux x86_64 ") and b"name=rootless" in response and b"name=seccomp" in response,
                "The lab needs a rootless, seccomp-enabled Linux x86-64 engine.")

    def engine(self, args, payload=None, timeout=15):
        p = subprocess.run([*self.docker, *args], cwd="/", env=self.env, input=payload,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        require(p.returncode == 0, f"Local engine refused the {args[0]} fixture, exit {p.returncode}.")
        return p.stdout.strip()

    def disk(self):
        output = self.engine(["run", "--rm", "--pull=never", "--network=none", "--read-only",
                              "--user=65534:65534", "--ipc=none", "--tmpfs=/tmp:rw,exec,nosuid,nodev,size=8m,mode=1777",
                              "--tmpfs=/full:rw,noexec,nosuid,nodev,size=4096,mode=1777", "--cap-drop=ALL",
                              "--security-opt=no-new-privileges", "--log-driver=none", "--ulimit=core=0:0",
                              "--entrypoint=/bin/sh", "-i", ci.IMAGE, "-ec", DISK_TEST, "fault-lab", ci.EXECUTABLE],
                             payload=self.binary.read_bytes(), timeout=30)
        lines = output.splitlines()
        require(len(lines) == 9 and lines[-1] == b"DISK-FULL-CONFIRMED", "The volume did not reach ENOSPC.")
        result = []
        for index, size in ((0, 4096), (4, 0)):
            require(int(lines[index+1]) == size, "Unexpected disk fault position")
            for i in (index, index+2, index+3):
                e = json.loads(lines[i])
                require(e["event"] == "terminal" and e["status"] == "unresolved" and e["exit"] == 6
                        and "receipt" not in e, "Damaged evidence escaped the store")
            result.append(dict(bytes_retained=size, write=6, review=6, export=6))
        return dict(enospc=True, isolated_tmpfs_bytes=4096, checks=result)

    def verify_boundary(self, effect):
        require(ci.hex_id(effect, 32), "Unbound container identity")
        name = "bh-"+effect
        deadline = time.monotonic() + 6
        while True:
            # The name and effect of this synthetic task are both unpredictable
            # until the controller has acknowledged its own create request.
            response = self.engine(["container", "inspect", name])
            info, = json.loads(response)
            host = info["HostConfig"]
            require(info["Name"] == "/"+name and info["Image"] == ci.IMAGE
                    and info["Config"]["Labels"]["org.bolt.effect"] == effect and ci.hex_id(info["Id"]),
                    "Wrong test container")
            if info["State"]["Running"]:
                break
            require(time.monotonic() < deadline, "Fixture did not enter the running state")
        require(host["AutoRemove"] is True and host["NetworkMode"] == "none" and host["IpcMode"] == "none"
                and not host["PidMode"] and not host["Privileged"] and host["ReadonlyRootfs"]
                and not host["Binds"] and not host["Devices"] and not host["DeviceRequests"]
                and not info["Mounts"] and host["LogConfig"]["Type"] == "none"
                and host["CapDrop"] == ["ALL"] and not host["CapAdd"]
                and any(opt.startswith("no-new-privileges") for opt in host["SecurityOpt"])
                and info["Config"]["User"] == "65534:65534", "Unexpected live isolation settings")
        temp = host["Tmpfs"]["/tmp"].split(",")
        require({"noexec","nosuid","nodev","size=64m"} <= set(temp), "Unexpected scratch permissions")
        return info["Id"]

    def absent(self, effect):
        match = self.engine(["container", "ls", "--no-trunc", "--all", "--filter",
                             "label=org.bolt.effect="+effect, "--format", "{{.ID}}"])
        return not match

    def readback(self, folder, task, code, effect):
        log = folder/(task+".bolt")
        raw = log.read_bytes()
        for action in ("review", "export"):
            args = [self.binary, "--json", "--state", folder, action, task]
            if action == "export":
                args += ["--out", self.work/"forbidden"]
            p = subprocess.run(args, cwd=self.work, env=self.env, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=10)
            terminal = ci.decode(p.stdout)[-1]
            require(p.returncode == terminal["exit"] == code and not p.stderr
                    and not (self.work/"forbidden").exists() and log.read_bytes() == raw, "Unsafe restart")
            if code == 6:
                require(effect in terminal["reason"] and "receipt" not in terminal, "Lost effect identity")
        return len(raw)

    def interrupt(self, crash):
        folder = self.work/("crash" if crash else "cancel")
        prefix, effect, target, task = [], None, None, None
        phase = "baseline" if crash else "candidate"
        with subprocess.Popen([self.binary, "--json", "--state", folder, "demo", "--via", "recipe"],
                              env=self.env, cwd=self.work, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
            try:
                for line in p.stdout:
                    prefix.append(line)
                    event = json.loads(line)
                    if event["event"] == "plan":
                        task = event["task"]
                    if event["event"] == "guest_created" and event["phase"] == phase:
                        effect = event["effect"]
                        target = self.verify_boundary(effect)
                        require(p.poll() is None, "Controller exited before the interruption")
                        p.send_signal(signal.SIGKILL if crash else signal.SIGINT)
                        break
                tail, err = p.communicate(timeout=85)
            finally:
                if p.poll() is None:
                    p.send_signal(signal.SIGTERM)
                    p.wait(timeout=75)
        require(target and effect and ci.hex_id(task, 32) and not err, "Failure injection did not reach the selected guest")
        if crash:
            require(p.returncode == -signal.SIGKILL and b'"event":"terminal"' not in b"".join(prefix)+tail,
                    "An unacknowledged task emitted a verdict")
            size = self.readback(folder, task, 6, effect)
            # The guest has an independent watchdog and --rm. Never remove a
            # process or a carrier based on a name, or retry the missing action.
            wait_start = time.monotonic_ns()
            if not self.absent(effect):
                subprocess.run([*self.docker, "container", "wait", target], env=self.env, cwd="/",
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=75, check=False)
            # Docker's wait response covers process exit. Automatic removal
            # can complete later. Stay blocked until this exact label is absent.
            exited = time.monotonic_ns()
            checks = 1
            while not self.absent(effect):
                require(time.monotonic_ns()-exited < 8_000_000_000,
                        "The crashed task's carrier has not been reconciled.")
                time.sleep(0.1)
                checks += 1
            cleared = time.monotonic_ns()
            require(self.readback(folder, task, 6, effect) == size, "Restart changed after guest exit")
            return dict(phase=phase, signal="SIGKILL", terminal="missing", review=6, export=6,
                        exact_pending_effect=True, carrier_absent_after_wait=True, auto_retry=False,
                        wait_for_exit_us=(exited-wait_start)//1000, removal_probes=checks,
                        confirm_removal_us=(cleared-exited)//1000)
        event = ci.decode(b"".join(prefix)+tail)[-1]
        r = event["receipt"]
        require(p.returncode == event["exit"] == 130 and event["status"] == "cancelled"
                and r["before"]["reproduced"] and r["candidate"] and r["after"] is None
                and r["usage"]["guest_attempts"] == 2 and not r["unresolved_effects"]
                and r["trace"]["first_valid_candidate_us"] is None and self.absent(effect),
                "Stopped candidate showed a positive result or left its carrier")
        self.readback(folder, task, 130, effect)
        return dict(phase=phase, signal="SIGINT", terminal="cancelled", review=130, export=130,
                    private_patch_retained=True, carrier_absent=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--binary", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--live", action="store_true", required=True, help="Run the three disposable fault cases")
    args = p.parse_args()
    if args.out.exists():
        p.error("Select a fresh output file")
    require(platform.system() == "Linux" and platform.machine() == "x86_64", "Requires the Linux execution profile")
    with tempfile.TemporaryDirectory(prefix="bh-faults-") as temp:
        binary = Path(temp)/"bh"
        shutil.copyfile(args.binary, binary)
        binary.chmod(0o500)
        require(hashlib.sha256(binary.read_bytes()).hexdigest() == ci.EXECUTABLE, "Unreviewed release")
        lab = Lab(binary, Path(temp))
        result = dict(schema="bolt.faults/1", binary_sha256=ci.EXECUTABLE, image=ci.IMAGE, disk=lab.disk())
        print("Full-volume write and replay refusal passed.", flush=True)
        result["cancel"] = lab.interrupt(crash=False)
        print("Candidate cancellation and teardown passed.", flush=True)
        result["crash"] = lab.interrupt(crash=True)
        print("Controller crash, missing acknowledgment and blocked replay passed.", flush=True)
        result["inspected"] = ["image", "identity", "user", "capabilities", "scratch", "no host mounts",
                               "network off", "process namespace", "IPC off", "logging off", "automatic removal"]
        with args.out.open("x", encoding="utf-8") as dst:
            json.dump(result, dst, sort_keys=True, indent=2)
            dst.write("\n")


if __name__ == "__main__":
    main()
