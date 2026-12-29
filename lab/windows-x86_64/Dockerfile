# syntax=docker/dockerfile:1
FROM alpine:3.22@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f AS image
RUN --mount=type=secret,id=proxy_ca \
    cat /etc/ssl/certs/ca-certificates.crt /run/secrets/proxy_ca 2>/dev/null > /tmp/build-ca.crt || test -s /tmp/build-ca.crt; \
    SSL_CERT_FILE=/tmp/build-ca.crt apk add --no-cache qemu-aarch64=10.0.0-r1 wine=10.7-r0 && rm /tmp/build-ca.crt
USER 65534:65534
WORKDIR /tmp
ENV HOME=/tmp WINEDEBUG=-all WINEPREFIX=/tmp/test-wine
