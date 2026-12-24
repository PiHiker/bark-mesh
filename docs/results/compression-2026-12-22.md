# BarkMesh mailbox compression results

**December 22, 2026 · Offline benchmark · 1,600 fresh synthetic messages**

The revised gateway encoder saved data fragments on **276 messages** and used the same number on the other **1,324**. The original decoder restored every message byte for byte. The biggest improvement came when a large cache entry already contained many short pieces of the reply. Those messages averaged **28.6 fragments**, down from **105.5**.

The difficult case for everyday use remains a proof containing about 7 KiB of new data. It still needed **35 fragments**. The results support testing the changes on Signet radios. They do not establish a payment speedup or a sub-ten-second receive time.

## What changed

1. **Keep a smaller cache entry in contention.** A combined entry can win the first search but exceed the 64 KiB limit for indexing every byte. The encoder now remembers the best smaller entry from the same search. If its initial encoding is within twice the size of the leader, the encoder searches that smaller entry at every byte offset.
2. **Check large sources every 16 bytes.** When there is no competitive small entry, the encoder can search a source up to 256 KiB at 16-byte intervals. This helps find short shared spans that begin between the original 32-byte probes.

The extra pass applies to messages up to 64 KiB when the first result exceeds eight estimated fragments. Only one additional index is built. A replacement must save at least one whole fragment. Both changes use the existing range format and hash checks.

## Fresh comparison

Each row covers 160 messages. Fragment and CPU figures are means per message. The final column gives the 95th percentile of revised encoding CPU time. The [aggregate CSV](compression-2026-12-22.csv) includes byte totals and maximum times.

| Message pattern | Improved | Fragments before → after | Reduction | CPU ms before → after | Revised p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Short matches in a large source | 160 | 105.5 → 28.6 | 72.9% | 26.7 → 39.8 | 41.4 |
| Reordered blocks | 50 | 20.3 → 11.0 | 45.8% | 66.9 → 68.9 | 73.9 |
| Single-byte edits between blocks | 66 | 68.7 → 47.6 | 30.7% | 77.1 → 82.3 | 87.3 |
| About 7 KiB of new data | 0 | 35.0 → 35.0 | 0.0% | 59.0 → 59.1 | 62.1 |
| Warm cache | 0 | 8.0 → 8.0 | 0.0% | 42.4 → 42.2 | 44.3 |
| Two cached rounds | 0 | 9.0 → 9.0 | 0.0% | 44.8 → 45.9 | 48.1 |
| Cached and new data | 0 | 8.0 → 8.0 | 0.0% | 49.6 → 49.7 | 53.5 |
| Repeated tail | 0 | 13.0 → 13.0 | 0.0% | 56.1 → 59.2 | 64.3 |
| Duplicate anchors | 0 | 9.0 → 9.0 | 0.0% | 19.6 → 19.8 | 21.2 |
| Random data, empty cache | 0 | 180.0 → 180.0 | 0.0% | 5.5 → 5.4 | 5.7 |

**CPU tradeoff.** Large-source encoding cost an extra 13 ms on average. Every family’s p95 stayed below 100 ms on the benchmark machine, but the slowest single-byte edit case reached 112.8 ms. Station hardware still needs a timing check. The ten synthetic patterns were equally weighted, so a combined percentage would depend on an artificial traffic mix.

## How the comparison was run

| Stage | Scope | Purpose |
| --- | --- | --- |
| [Overnight search](../../test/overnight.py) | 335,544 cases, 96,301,128 checks, 7.5 hours | Explore anchor spacing, source combinations, compression levels and experimental formats. Every fifth batch was held out. |
| [Round 2](../../test/sweep_round2.py) | 400 cases, 68,000 checks, 40 batches | Compare anchor chains, spacing, one-byte lookahead, minimum matches and DEFLATE block splitting with the current decoder. Eight batches were held out. |
| Fresh comparison | 1,600 previously unused cases | Compare the selected changes together against the original encoder and decode both outputs with the original decoder. |

The search counts include multiple encodings of the same message. Experimental variable-length instructions and cache-pair references are excluded from the reported gains. DEFLATE block splitting saved no further fragments over the best unsplit candidates on the Round 2 holdout. Zopfli was unavailable in the offline image.

The fresh comparison used the encoder from commit `50e08e7` and the revisions through `b7fb26a`. For sample index `i` from 0 through 1,599, the generator used `FAMILIES[i % 10]` from Round 2 and seed `700000 + i`. Both encoders received the same synthetic cache entries in the same order, with protocol v3, compact mailbox replies, session proofs and large RPC support enabled. The benchmark used eight workers and recorded process CPU time around encoding only.

For 219-byte frames, the slim header leaves 211 bytes per data fragment. The estimate is `ceil((encoded bytes + 31) / 211)`, allowing for the application frame and one unpadded TLS record. It excludes acknowledgements, retries, airtime, Tor latency and wallet processing. No live wallet or radio data was used.

## Lightning follow-up

The separate BOLT11 review covered failed sends, wakeups, session cleanup and configuration. The local changes require a matching failed movement and evidence of recovered funds before releasing a debit. A pending response cannot trigger a wakeup. Later hints can trigger another check after a short cooldown. Closing the session cancels outstanding waits, and setup checks both peers’ settings.

These changes were tested offline. The [earlier two-radio Signet test](../../CHANGELOG.md#automatic-lightning-checks-on-signet) recorded one incoming wakeup and a return payment confirmed by fallback checks. The cause of the missing outbound wake remains unverified. The mailbox benchmark supplies no evidence of faster Lightning settlement.

## Follow-up on physical radios

The [paired radio comparison](../../CHANGELOG.md#four-signet-payments-and-a-radio-comparison) measured four synthetic cases after the offline run. All eight replies decoded exactly. Three patterns transferred in fewer fragments. The new-data tail stayed at 35. The [radio CSV](proof-radio-2026-12-22.csv) includes actual and estimated fragment counts, time and encoding cost. The live Ark payment used a much smaller proof, so these synthetic results cannot be attributed to that payment.
