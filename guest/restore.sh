#!/bin/sh
# Each invocation receives a new read-only state and new private RAM.
set -eu
umask 077
case "$1" in py|js) ;; *) exit 2;; esac
payload=/tmp/bolt-input
printf 'BOLT/1%016d' "$(date +%s)" > "$payload"
dd if=/dev/urandom bs=64 count=1 >> "$payload" 2>/dev/null
test "$(wc -c < "$payload")" -eq 86
# Read one extra byte to reject overflow without accepting a truncated archive.
head -c 524289 >> "$payload"
test "$(wc -c < "$payload")" -le 524374
exec /vm/meter /usr/bin/qemu-system-x86_64 \
  -no-user-config -nodefaults -machine pc -accel tcg,tb-size=32 -cpu max -smp 1 -m 256 \
  -display none -monitor none -serial stdio -nic none -no-reboot \
  -fw_cfg "name=opt/bolt/input,file=$payload" -incoming "file:/vm/states/$1"
