#!/bin/sh
set -eu
case "$1" in py|js) ;; *) exit 2;; esac
dd if="/vm/$1.gz" of=/tmp/session.cpio bs=512 conv=sync 2>/dev/null
cat >> /tmp/session.cpio
exec /vm/meter /usr/bin/qemu-system-x86_64 \
  -no-user-config -nodefaults -machine pc -accel tcg,tb-size=32 -cpu max -smp 1 -m 256 \
  -display none -monitor none -serial stdio -nic none -no-reboot \
  -kernel /vm/linux -initrd /tmp/session.cpio \
  -append "console=ttyS0 quiet loglevel=0 rdinit=/init panic=-1 random.trust_cpu=on"
