# How compression works

The [December 22 compression tests](results/compression-2026-12-22.md) compare two ways to find shared bytes in cached proofs. The gateway can search a smaller cache entry densely or sample a larger source at regular intervals. Both use the existing range decoder. A proof with mostly new data may still need the same number of packets.

**December 23 · Reuse short matches in a proof.** The gateway can now check more offsets in a large source, then index the remaining gaps in the reply. Two synthetic replies each fell from 62 to 36 data fragments over Short Turbo. A mostly new 7 KiB tail saw no gain. [Radio chart, CPU cost and offline data](results/mailbox-gaps-2026-12-23.md)

**Filtered DEFLATE.** In a [600-message follow-up](results/mailbox-filter-2026-12-23.md), 102 synthetic replies saved one more fragment each. The other 498 were byte-identical. The full sample saved 0.39% of data fragments.

**Portable CPU acceleration.** Updated station images default to `BM_CPU=auto`. Each station uses the bundled portable C matcher after a startup self-test and falls back to Python if unavailable. Set `BM_CPU=off` for Python only. No AVX2 requirement or peer negotiation. The station checks matches locally before sending.

In the [240-reply lab comparison](results/native-match-2026-12-23.md#portable-gap-search), moving the gap scan into C cut mean encoding CPU time from 20.13 to 15.93 ms. Python averaged 54.22 ms. All three produced identical bytes and the same 10,446 estimated data fragments.

BarkMesh packs messages **before encryption**. On the default link a 154-byte payload spills into a second packet. Saving even one byte at that boundary saves a transmission and normally an acknowledgement.

| What the stations know | What crosses the link |
| --- | --- |
| Both remember the same payment outputs | One byte per selected output plus a full SHA-256 digest and a compact header. In v3, one list can combine mailbox outputs and previously registered change. B restores the original order and checks the digest before forwarding. |
| A and B remember the same recent registrations | An eight-byte hint lets B check for matching history. With compact mailbox support on both stations, B can compress up to four payments together. Earlier peers retain the single-payment format. Mixed notices travel unchanged. |
| A includes a digest from the last round check | B asks Ark again. An identical answer needs only a short confirmation. For a small change, B can use the previous reply as a DEFLATE dictionary and include a digest of the new reply. |
| B has lost the previous round reply | v3 can send an independent raw DEFLATE stream even when A supplied a digest. Selected Ark lookup and cosigning replies can also use fresh streams. Compression must save at least one data fragment. |
| A repeats a Signet Bitcoin block scan | B reads Esplora again. A matching list needs just a digest in the request and an empty acknowledgement. A single block change can fit in a 133-byte reply. |
| Bark needs a transaction confirmation | B packs binary identifiers separately from the JSON structure. It can bundle the current chain height and block ID with the reply, saving two radio round trips. |

[See measured and synthetic large-proof comparisons](results/mainnet-proofs.svg). The chart labels the first live payment data separately from invented repeat scenarios. Packet counts exclude acknowledgements and retries.

**Large wallet scans.** Four concurrent script-history pages share a request. When their reply grows beyond the default limit, an opted-in large-proof pair compares literal bytes with a compressed reply. If the combined reply exceeds the bounded large limit, A asks for each real page individually. A failed page remains an error.

**Idle proof reuse.** When both TLS helpers negotiate session proof reuse, a pause in radio traffic no longer expires the last four mailbox output lists and four registration entries. New entries can still evict old ones. Reconnecting clears all session slots. By default the cache stays in RAM and retains no mailbox envelopes. Without negotiation, the previous time limits apply. In an offline test after four simulated hours, one matching 12 KB output needed 34 encoded bytes instead of 12,005 (one estimated fragment instead of 58 at 219 bytes with slim headers).

### Recent blocks over two radios

![Three Signet scans. Recent block lookups used 1,371 application bytes on the first read and 34 on each repeat.](results/chain-scan-2026-12-22.svg)

[Three physical radio scans](results/chain-scan-2026-12-22.csv) used the Signet Bitcoin option, 219-byte frames and slim headers. Station A had only loopback and radio. The initial `/blocks` request and compressed reply used 8 + 1,363 bytes. The two unchanged checks used 34 + 0 bytes each. The empty reply still has a radio frame. These sizes exclude framing, encryption and acknowledgements. The full scan times include other reads and cannot isolate the time saved by compression.

Each v3 peer keeps one recent block list in RAM for up to 15 minutes after a successful read. B checks Esplora every time. When one block advances, replaces the tip or rolls out, B can send the changed fields and a SHA-256 digest. It first checks that A can reconstruct the original response byte for byte. A verifies the result too. Other changes can use DEFLATE or a complete reply. No script history, balance or transaction status is skipped.

If the gateway reports that a compressed lookup is unavailable, A retries once with a full request. If both reads fail, A reports the error and discards the old reference. Once the gateway has handled a compressed lookup in this session, the next read can use a fresh reference immediately. For gateways with unknown support, a successful fallback delays the next compression attempt by one minute. Repeated fallbacks double the delay up to one hour. A only tries again during a requested scan, so recovery adds no background radio traffic.

In the [offline TLS test](../test/test_gateway.py), a first read used eight data packets. A repeat, a one-block advance, a replacement tip and a one-block rollback each used two, counting both directions without acknowledgements. The changed-block cases were simulated. Run `PYTHONPATH=app python3 test/measure.py --blocks-sweep` with the gateway dependencies installed to reproduce the synthetic size comparison.

### Optional proof cache across restarts

**Update both stations together before using combined proof slots.** With `BM_PROOF_CACHE=1` and `BM_LARGE_RPC=1`, a large payment can reuse bytes from several registered rounds in one patch. Both stations order the shared slots by digest and combine them in memory if they fit within 512 KiB. This leaves the four saved slots unchanged. Older cache implementations cannot reconstruct a combined reference.

Gateway mode defaults to `BM_PROOF_CACHE=0`. Set `BM_PROOF_CACHE=1` on both stations and rebuild both helpers to retain up to four successful registration lists per station. With large RPCs enabled, each list can be up to 512 KiB. The first eligible call on a new connection offers up to four SHA-256 digests inside hybrid TLS when A has saved entries. B returns a one-byte selection mask. Only matching, locally verified lists enter the new session in the agreed order. Missing or damaged snapshots fall back to ordinary encoding. With a peer that lacks this feature neither side loads or saves proofs.

Both stations retain **unencrypted payment proof data** in private mode-0600 files under `/state/proofs-v1-<network>-<side>.bin`. Keep the state volume and backups private. Storage is scoped to network, side and both TLS certificates. Rotating either certificate prevents reuse. Turning the setting off stops reuse but leaves existing files in place. To erase this history, stop the stations and remove only the proof snapshots and any leftover `.proofs-*` temporary files from both station state directories. Do not delete the journal or wallet. The cache excludes mailbox envelopes, authorizations, keys used for signing and chat.

A matching registration can use one data fragment **after** the inventory exchange. A synthetic restart test reduced a 35,814-byte mailbox reply to 1,899 encoded bytes (nine estimated slim fragments at 219 bytes). Proof similarity and cache overlap determine the result. This feature does not change the five-minute mailbox polling schedule.

### Large payment proofs

Set `BM_LARGE_RPC=1` on **both updated stations** before starting the pair. The gateway and Barkd may exchange a raw Ark proof up to 512 KiB locally when its encoded radio message fits the separate 128 KiB cap. The default profile caps both at 16 KiB. Radio frame size stays unchanged. Large payment inbox replies, cosign requests and delivery requests use independent compressed streams when they save a fragment. The codec compares DEFLATE with fixed-memory LZMA2 where applicable. Exact references and range patches reuse recent proof bytes within the authenticated session, including changed deliveries that contain a registered proof. Patches can compress their own instructions and find 32-byte matches. Receivers bound decompression and verify proof digests. A first delivery can take minutes. The progress bar restarts for each radio block.

On the large-proof profile, follow-up Esplora history pages can also pass through a bounded compressed reply. This keeps wallet scans with more than one history page from hitting the 16 KiB response limit. The follow-up path has offline tests; it has not yet been exercised with a busy Mainnet wallet over the radios.

Five **synthetic** patch cases show what the latest codec changes can save before radio acknowledgements or retries. These are constructed inputs, not Mainnet payment timings:

| Constructed change | Earlier encoding | Updated encoding | Estimated data packets |
| --- | ---: | ---: | ---: |
| Repeated 10 KiB literal | 10,101 B | 129 B | 53 → 1 |
| Reordered 58-byte spans | 60,073 B | 10,088 B | 314 → 53 |
| Changed large delivery | 38,574 B | 629 B | 202 → 4 |
| Cosign with cached 96 KiB proof | 96,197 B | 292 B | 502 → 2 |
| Cosign with cached 4.5 KiB output | 4,873 B | 462 B | 26 → 3 |

**Shared history cut mailbox reply sizes by 89.3% to 91.7%** compared with ordinary compression on four Signet receipts. The gateway encoded each reply both ways and sent the smaller payload. A verified the reconstructed reply. Payments without matching history may see no savings.

[![Mailbox replies for four transfers to A. Payloads of 4,004 to 5,378 bytes fell to 427 to 449 bytes, an estimated three data packets each.](results/mailbox.svg)](results/mailbox.svg)

[Reply sizes in bytes](results/mailbox.csv) · [Packet estimates and limits](results/history.md#payment-timing-over-two-radios) · [Regenerate the charts](results/history.md#reproduce-the-charts)

BarkMesh can split a DEFLATE stream into blocks around repeated output data. This lets the compressor handle new bytes separately. It keeps the split only if it saves a whole packet. A separate setting handles messages that spill 64 bytes or less into the last packet. [Reproduce both comparisons](results/history.md#checking-packet-boundaries).

References last only for the authenticated session. A missing or mismatched output reference fails verification. The receiver limits decompression and restores the original bytes. [Reproduce the offline comparisons](results/history.md#reproduce-the-results) with synthetic inputs.
