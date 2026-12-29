ARG ARM_LAB=bolt-arm-vm:lab
FROM ${ARM_LAB}
COPY --chmod=0444 wine.cpio.gz /vm/
COPY --chmod=0555 boot init /vm/
USER 65534:65534
ENTRYPOINT ["/vm/boot"]
