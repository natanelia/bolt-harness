#!/bin/sh
# Image build only. A clean boot stops before the first task or interpreter.
# No task input, outbound network or host directory is available in this step.
set -eu
umask 077
case "$1" in py|js) ;; *) exit 2;; esac
cd /tmp
mkdir "$1"
cd "$1"
mkfifo requests
exec 3<>requests
/usr/bin/qemu-system-x86_64 \
  -no-user-config -nodefaults -machine pc -accel tcg,tb-size=32 -cpu max -smp 1 -m 256 \
  -display none -monitor none -serial file:console -nic none -no-reboot \
  -kernel /boot/vmlinuz-virt -initrd "/out/$1.gz" \
  -append "console=ttyS0 quiet loglevel=0 rdinit=/init panic=-1 random.trust_cpu=on init_on_free=1" \
  -qmp stdio < requests > replies 3>&- &
pid=$!
# Ensure an unsuccessful build cannot leave a partial checkpoint installed.
trap 'kill "$pid" 2>/dev/null || true; tail -c 1200 console replies || true' EXIT
echo '{"execute":"qmp_capabilities"}' >&3
n=0
while ! grep -qs 'BOLT/BUILDER READY' console; do
    kill -0 "$pid"
    n=$((n+1))
    test "$n" -lt 600
    sleep 0.1
done
printf '{"execute":"migrate","arguments":{"uri":"file:/vm/states/%s.partial"}}\n' "$1" >&3
n=0
while ! grep -qs '"status": "completed"' replies; do
    kill -0 "$pid"
    if grep -qs '"error":\|"status": "failed"' replies; then exit 1; fi
    n=$((n+1))
    test "$n" -lt 200
    sleep 0.1
    echo '{"execute":"query-migrate"}' >&3
done
echo '{"execute":"quit"}' >&3
wait "$pid"
trap - EXIT
test -s "/vm/states/$1.partial"
chmod 0400 "/vm/states/$1.partial"
mv "/vm/states/$1.partial" "/vm/states/$1"
