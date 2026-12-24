# Pre-release guest observations

These logs came from the earlier controller at `249fd296002ba89ee9c817bb3c45f9a8f41a4798`. They provide evidence about contention and do not certify the later sign-in build.

In [the first attempt](guest-imports-during-build.txt), the Python and JavaScript fixtures finished. The TypeScript fixture returned incomplete or invalid observations while compiler and model-checking jobs ran on the host. The guest test failed after 81.74 seconds. No result was certified. The log establishes the missing evidence. It does not isolate a cause.

A [separate run on a quiet host](guest-imports.txt) finished all three languages. Both attempts are retained. The [release test](../guest-imports.txt) and [stale-link checks](../lanes/) use the later build.
