# Bolt 5.0.0-alpha.13 downloads

[Portable app checksums](SHA256SUMS) · [Mac installer](installer.json) · [Linux install test](app-install.json) · [Release verification](gate-replay.json) · [LLVM readback](readback.json)

The [Linux app](app-install.json) ran in a disposable home with networking disabled. Its executable matched the one used for the [Bedrock checks](../terminal/auth.json) byte for byte. A second run from the portable app produced the same 41-case report, including the independent four-request SDK comparison. These are offline results. No real account, SSO tenant or model entitlement was tested.

| Download | Bytes | Checked on this host |
| --- | ---: | --- |
| Linux x86-64 app | 4,350,653 | Native Linux, including the terminal and offline setup |
| Linux ARM64 app | 4,045,757 | Linux ARM64 under emulation |
| Universal Mac installer | 8,238,071 | Rebuilt twice, inspected the payload and tested installation guards |
| Universal Mac app | 8,252,256 | File structure and identity of both executable slices |
| Windows x86-64 app | 4,640,306 | Wine on Linux |
| Windows ARM64 app | 4,371,385 | ARM Wine on emulated Linux |

For the [Mac installer](../../../docs/MAC_INSTALLER.md), the SHA-256 digest is `f7d3b37ab7a7088a30f9c525001d747f415f3561d43c924a7d88af6c5293fa69`. This unsigned, unnotarized preview preserves any existing `/usr/local/bin/bh`. Use the portable app in a new directory if a command already exists. Native macOS and Windows behavior still needs testing.

The package source is commit `1abd5194142a7098aaf9410165848b791a345a34`. The controller was built from `1585cc90347dada6602b51d2e6c4bed9602e09e0`. See the [frozen inputs and reproduction commands](../README.md#platform-checks) for their relationship. Treat the comparison data from [alpha.12](../../alpha12/RESULTS.md) as historical.
