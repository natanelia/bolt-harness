# syntax=docker/dockerfile:1
FROM alpine:3.22@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f AS compiler
RUN --mount=type=secret,id=proxy_ca \
    cat /etc/ssl/certs/ca-certificates.crt /run/secrets/proxy_ca 2>/dev/null > /tmp/build-ca.crt || test -s /tmp/build-ca.crt; \
    SSL_CERT_FILE=/tmp/build-ca.crt apk add --no-cache linux-virt=6.12.123-r0 python3=3.12.16-r0 nodejs=22.24.0-r0 build-base=0.5-r3 cpio=2.15-r0 gzip=1.14-r2 && rm /tmp/build-ca.crt
COPY init.c meter.c driver.py driver.cjs precompile.py pack.sh /build/
FROM compiler AS image
ARG PRECOMPILE=0
RUN --mount=type=tmpfs,target=/work sh /build/pack.sh

FROM compiler AS stage
COPY archive.h checkpoint.h /build/
RUN --mount=type=tmpfs,target=/work PRECOMPILE=1 CHECKPOINT=1 sh /build/pack.sh
COPY --chmod=0444 freeze.sh /out/freeze.sh

FROM alpine:3.22@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f AS qemu
RUN --mount=type=secret,id=proxy_ca \
    cat /etc/ssl/certs/ca-certificates.crt /run/secrets/proxy_ca 2>/dev/null > /tmp/build-ca.crt || test -s /tmp/build-ca.crt; \
    SSL_CERT_FILE=/tmp/build-ca.crt apk add --no-cache qemu-system-x86_64=10.0.0-r1 && rm /tmp/build-ca.crt

# Experimental. The builder gets only the kernel, blank initramfs and a
# fixed script. At task time the guest has no monitor or checkpoint writer.
FROM qemu AS checkpoint
COPY --from=stage /out/meter /vm/meter
COPY --chmod=0555 restore.sh /vm/boot
RUN mkdir /vm/states && chown 65534:65534 /vm/states
USER 65534:65534
RUN --network=none --mount=type=tmpfs,target=/tmp \
    --mount=type=bind,from=stage,source=/boot,target=/boot \
    --mount=type=bind,from=stage,source=/out,target=/out \
    sh /out/freeze.sh py && sh /out/freeze.sh js
ENTRYPOINT ["/vm/boot"]

FROM qemu AS emulator
COPY --from=image /boot/vmlinuz-virt /vm/linux
COPY --from=image /out/ /vm/
COPY --chmod=0555 boot.sh /vm/boot
USER 65534:65534
ENTRYPOINT ["/vm/boot"]
