# Bolt vs Codex file tools

Elapsed **median / p95 in milliseconds**. Each condition has 100 interleaved trials after one warm-up, except the explicitly labeled three-cycle MCP check. All responses matched the generated sources. See [methods and quick command](../../docs/SEARCH.md).

Linux 6.18.64 · x86_64 · INTEL(R) XEON(R) PLATINUM 8573C · CPU quota `400000 100000` · `codex-cli 0.172.0-alpha.2` · `ripgrep 15.2.0 (rev e89fff89ac)`

The [three-cycle diagnostic](search/quick.txt) finished in **2.18 s** on this host. The [extended comparison](search/extended.txt) took **98.96 s** including source checks, binary hashing, two Bolt builds and fresh MCP integration sessions. Memory sampling ran separately. Only the extended run supplies the tables below.

## Open session

Bolt has already selected its approved sources. Codex is an initialized official app-server. Each measurement ends when the caller has the requested content. There is no model turn or network request.

| Operation | Bolt preview | Bolt pilot | Codex |
| --- | ---: | ---: | ---: |
| Find one literal and read the hit | 7.354 / 11.227 | 3.780 / 7.417 | 58.056 / 81.970 |
| Nine files · 99,000 bytes | 14.493 / 22.193 | 15.020 / 22.548 | 11.487 / 19.080 |
| One file · 128 KiB | 15.992 / 22.774 | 7.739 / 11.416 | 3.631 / 6.469 |

The search covers 61 files and 369,651 bytes. Codex runs the pinned ripgrep command in a read-only sandbox and reads the whole matching file via `fs/readFile`. The pilot returns an exact line with its search. The preview uses two tool requests. The Codex search alone already returns the matching line. Its time excluding `fs/readFile` was **55.768 / 78.961 ms**. The direct file calls include base64 decoding. Bolt rechecks the approved selection and creates references.

## Cost of a complete Bolt task

Complete time includes process launch, selection, tool calls, the final cited answer, a durable receipt and exit. A separate review after timing must find the same receipt. The two pilot modes use the same binary.

| Workload | Controller | Requests before answer | Open session | Complete |
| --- | --- | ---: | ---: | ---: |
| Find one literal and read the hit | Bolt preview | 2 | 7.354 / 11.227 | 38.737 / 54.350 |
| Find one literal and read the hit | Pilot · ordinary | 2 | 6.981 / 11.971 | 38.201 / 52.730 |
| Find one literal and read the hit | Pilot · requested | 1 | 3.780 / 7.417 | 34.277 / 51.897 |
| Nine files · 99,000 bytes | Bolt preview | 9 | 14.493 / 22.193 | 29.857 / 47.564 |
| Nine files · 99,000 bytes | Pilot · requested | 9 | 15.020 / 22.548 | 30.750 / 43.073 |
| One file · 128 KiB | Bolt preview | 11 | 15.992 / 22.774 | 30.472 / 38.379 |
| One file · 128 KiB | Pilot · ordinary | 11 | 16.918 / 23.297 | 31.850 / 42.823 |
| One file · 128 KiB | Pilot · requested | 4 | 7.739 / 11.416 | 21.732 / 33.664 |
| 60 hits · read the first line | Bolt preview | 2 | 7.946 / 12.554 | 37.164 / 50.161 |
| 60 hits · read the first line | Pilot · ordinary | 2 | 8.030 / 12.529 | 37.166 / 51.940 |
| 60 hits · read the first line | Pilot · requested | 2 | 7.752 / 11.512 | 36.985 / 44.108 |

A request for the exact matching line saves one decision only when there is a unique short match. With 60 hits all modes return 24 locations and a total, then read the first hit. The large file is 2,048 lines of 64 bytes. The preview needs 11 reads, the pilot four and Codex one.

## Same binary with and without the request

| Workload | Faster lookup | Faster complete task |
| --- | ---: | ---: |
| Find one literal and read the hit | 92/100 | 68/100 |
| One file · 128 KiB | 99/100 | 92/100 |
| 60 hits · read the first line | 56/100 | 52/100 |

## Codex calling Bolt through MCP

Three measured fresh sessions per mode after one warm-up. These medians check integration. The whole process includes Codex launch, discovery, an ephemeral thread, all tool calls and shutdown. Each session used a fresh empty profile and never requested inference.

| Controller | Client decisions | Lookup median, ms | Complete median, ms |
| --- | ---: | ---: | ---: |
| Bolt preview | 3 | 16.396 | 2868.423 |
| Pilot · ordinary | 3 | 18.400 | 2934.841 |
| Pilot · requested | 2 | 15.752 | 2941.811 |

## Controller memory when reading 128 KiB

Median / p95 KiB of proportional set size (PSS) across 100 further tasks in each mode. The pilot modes share ten distinct copies of the pilot executable. Each copy ran ten times per mode. The preview used its own ten copies. The controller peak is sampled. These figures exclude the client and the guest.

| Build | First prompt | After last read | Anonymous after | Sampled peak |
| --- | ---: | ---: | ---: | ---: |
| Preview | 2,632 / 2,632 | 2,736 / 2,736 | 304 / 304 | 2,744 / 2,744 |
| Pilot · 12 KiB | 2,508 / 2,512 | 2,612 / 2,620 | 300 / 308 | 2,620 / 2,624 |
| Pilot · 32 KiB | 2,508 / 2,512 | 2,592 / 2,596 | 280 / 284 | 2,624 / 2,628 |

## Evidence

- [All timing trials](search/files.jsonl), [quick check](search/quick.jsonl) and [memory observations](search/pages-memory.jsonl)
- [Rust tests](search/pilot-tests.txt) and [offline comparison audit](../../scripts/check_search.py)
- [Wider reads](../../experiments/read-window.patch) and [single-hit citations](../../experiments/search-citation.patch)
- Linux pilot SHA-256 `4ce8e7f149a8ad7b534c7b46f8a0de586bc72238d6c8b244b41a4d192bbce07e`

One host and synthetic selections. No model quality, end-to-end coding speed, billing or native Mac and Windows comparison.
