# Rechecking the alpha.7 measurements

The six executables were built from Git commit `53bdf0057afe1e4dee4fb6612ca5285e624343dc`. The source bundle also includes documentation, evidence and website work through `dc22f74763b81b0489fb693bbc86ed626795dba0`. The independently tracked inputs in [inputs.json.gz](inputs.json.gz) let later versions recompute that build's checker identity without executing old source.

Run `python3 -EsB scripts/check_alpha7.py` from the repository root. Add `--binary PATH` to compare the Linux x86-64 alpha.7 executable bytes. An executable built for another version is ineligible. For the later session and recovery measurements, run `python3 -ISB scripts/audit_resume.py`. See the [recovery study](../development/terminal/resume.md).

The [platform audit](../../scripts/audit_platforms.py) pins the compressed data by SHA-256, reconstructs the original checker inputs and verifies the checker, checkpoint image and smoke script digests. A checkout still labelled alpha.7 must match those inputs directly. A later version can replay the historical reports only under the original identities. The lanes and repair tools check external reports against the current source. A local archive supports consistency checks. It cannot establish who created a build or how well it works on a different machine.
