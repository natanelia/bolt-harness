# syntax=docker/dockerfile:1
FROM alpine:3.22@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f AS image
RUN --mount=type=secret,id=proxy_ca \
    cat /etc/ssl/certs/ca-certificates.crt /run/secrets/proxy_ca 2>/dev/null > /tmp/build-ca.crt || test -s /tmp/build-ca.crt; \
    export SSL_CERT_FILE=/tmp/build-ca.crt; set -eu; \
    apk add --no-cache qemu-system-aarch64=10.0.0-r1 cpio=2.15-r0 gzip=1.14-r2 tar=1.35-r3; \
    mkdir /arm /extract /vm; cd /arm; \
    apk fetch --keys-dir /usr/share/apk/keys/aarch64 --no-cache --arch aarch64 --output /arm linux-virt=6.12.123-r0 busybox-static=1.37.0-r24; \
    apk verify --keys-dir /usr/share/apk/keys/aarch64 /arm/*.apk; \
    for pkg in /arm/*.apk; do tar --ignore-zeros -xzf "$pkg" -C /extract; done; \
    cp /extract/boot/vmlinuz-virt /vm/linux; \
    cp /extract/bin/busybox.static /vm/busybox; chmod 0555 /vm/*; \
    rm -rf /tmp/build-ca.crt /arm /extract
COPY --chmod=0555 boot init /vm/
USER 65534:65534
ENTRYPOINT ["/vm/boot"]
