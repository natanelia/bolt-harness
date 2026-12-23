#!/bin/sh
set -eu
set -- -Os -static -Wall -Wextra -Werror
if [ "${CHECKPOINT:-0}" = 1 ]; then set -- "$@" -DBOLT_CHECKPOINT; fi
cc "$@" /build/init.c -o /work/init
mkdir -p /out
cc -Os -static -Wall -Wextra -Werror /build/meter.c -o /out/meter
for lang in py js; do
  root="/work/$lang"
  mkdir -p "$root"/src "$root"/dev "$root"/proc "$root"/tmp "$root"/usr/bin "$root"/usr/lib "$root"/lib
  cp /work/init "$root"/init
  if [ "$lang" = py ]; then
    cp /build/driver.py "$root"/
    runtime=/usr/bin/python3
    cp -a /usr/lib/python3.12 "$root"/usr/lib/
    find "$root"/usr/lib/ -name '*.pyc' -delete
    if [ "$PRECOMPILE" = 1 ]; then python3 -I -S -B /build/precompile.py "$root" "${CHECKPOINT:-0}"; fi
    cp -L /usr/lib/libpython3.12.so.1.0 "$root"/usr/lib/
  else
    cp /build/driver.cjs "$root"/
    runtime=/usr/bin/node
  fi
  chmod 0444 "$root"/driver.*
  cp -L "$runtime" "$root/usr/bin/"
  ldd "$runtime" | awk '{for(i=1;i<=NF;i++)if($i ~ /^\//)print $i}' | sort -u | while read -r lib; do
    mkdir -p "$root$(dirname "$lib")"
    cp -L "$lib" "$root$lib"
  done
  cp -L /lib/ld-musl-x86_64.so.1 "$root/lib/ld-musl-x86_64.so.1"
  ln -sf ld-musl-x86_64.so.1 "$root/lib/libc.musl-x86_64.so.1"
  (cd "$root" && find . -exec touch -h -d @1700000000 {} + && find . | sort | cpio --quiet --reproducible -o -H newc | gzip -n -1 > /out/$lang.gz)
done
