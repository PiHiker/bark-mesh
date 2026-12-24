# Fewer radio frames after pairing

December 23, 2026 · [Physical radio results](record-sizing-radio-2026-12-23.csv) · [Offline results](record-sizing-simulation-2026-12-23.csv)

The first few writes of a new connection can split into several TLS records. Each extra record adds framing bytes. If records arrive separately, the radio can also start an additional acknowledgement window. BarkMesh now disables adaptive record sizing in the Go helper so it can write a larger record immediately. There is no waiting for another message. Both peers still authenticate with hybrid TLS 1.3.

## Two Short Turbo radios

We chose a 1,657-byte request and a 2,490-byte reply near packet boundaries. With a 219-byte frame and an eight-byte slim header, the first message plus 31 bytes of framing fills eight fragments. The reply fits in twelve. The old helper needed nine and thirteen respectively.

| Run | Record sizing | Request + reply fragments | ACKs | Total frames | Bytes | Round trip |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | Adaptive | 9 + 13 | 3 | 25 | 4,457 | 3.885 s |
| 2 | Fixed | 8 + 12 | 2 | 22 | 4,389 | 3.494 s |
| 3 | Fixed | 8 + 12 | 2 | 22 | 4,389 | 3.923 s |
| 4 | Adaptive | 9 + 13 | 4 | 26 | 4,465 | 4.735 s |

**51 → 44 total transmissions across two exchanges per setting.** Both endpoints agreed on all packet and byte totals. No retries occurred. The timing ranges overlap. Four deliberately selected samples cannot establish a typical speedup.

Each run started a fresh paired session on firmware 2.8.3 alpha, with zero hops, windows of 16 on A and 12 on B, and acknowledgement bundling enabled. The two test processes had no Internet access or wallets. A timed the call until receipt of the exact reply. Counters include the final acknowledgement and exclude pairing, Meshtastic headers and radio overhead. The synthetic messages exclude Ark, Tor, wallet verification and settlement.

## Simulated serial link with the real TLS helper

A separate comparison used a short request to enable slim replies, followed by four identical replies per session. We tested ten lengths from 128 through 65,536 bytes with ten seeds, alternating helper order between seeds. Matched rows share the same cycle, size and reply position. Every payload was checked byte for byte.

Across 400 paired replies, the total fell from 32,465 to 32,360 transmissions (0.32%). The change saved frames in 72 comparisons and tied in 328. Smaller or already warm messages often saw no benefit. These counts exclude the opening request and pairing. This experiment used no injected loss.

Rebuild the helper before testing. The regression test in `test/test_gateway.py` fills exactly eight and twelve slim fragments at each frame size. Run `./bm test-frames` after following the [test setup](../testing.md#tests).
