# syntax=docker/dockerfile:1
FROM alpine:3.22@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f AS image
RUN --mount=type=secret,id=proxy_ca \
    cat /etc/ssl/certs/ca-certificates.crt /run/secrets/proxy_ca 2>/dev/null > /tmp/build-ca.crt || test -s /tmp/build-ca.crt; \
    SSL_CERT_FILE=/tmp/build-ca.crt apk add --no-cache linux-virt=6.12.123-r0 python3=3.12.16-r0 nodejs=22.24.0-r0 build-base=0.5-r3 cpio=2.15-r0 gzip=1.14-r2 && rm /tmp/build-ca.crt
COPY init.c meter.c driver.py driver.cjs precompile.py pack.sh /build/
ARG PRECOMPILE=0
RUN sh /build/pack.sh
FROM alpine:3.22@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f AS emulator
RUN --mount=type=secret,id=proxy_ca \
    cat /etc/ssl/certs/ca-certificates.crt /run/secrets/proxy_ca 2>/dev/null > /tmp/build-ca.crt || test -s /tmp/build-ca.crt; \
    SSL_CERT_FILE=/tmp/build-ca.crt apk add --no-cache qemu-system-x86_64=10.0.0-r1 && rm /tmp/build-ca.crt
COPY --from=image /boot/vmlinuz-virt /vm/linux
COPY --from=image /out/ /vm/
COPY --chmod=0555 boot.sh /vm/boot
USER 65534:65534
ENTRYPOINT ["/vm/boot"]
