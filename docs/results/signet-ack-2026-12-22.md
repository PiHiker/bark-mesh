# Slim ACKs on the Signet Ark gateway

December 22, 2026 · [All eight batches](signet-ack-2026-12-22.csv) · [Synthetic radio baseline](slim-ack-2026-12-22.md)

Station A combined **six of six** acknowledgements that could travel with the next immediate request. This saved three transmissions per four-call batch. Station B sent its acknowledgements separately while waiting for Ark over Tor.

| Four public `NextRoundTime` calls | Back to back | 350 ms between calls |
| --- | ---: | ---: |
| Clean batches | 2 | 2 |
| Transmissions per batch | 13 | 16 |
| Station A transmissions | 5 | 8 |
| Station B transmissions | 8 | 8 |
| BarkMesh bytes per batch | 393 | 408 |
| Median call time, excluding pauses | 434 ms | 462 ms |

The first request has no previous reply to acknowledge. The next three can each carry the prior acknowledgement in three bytes. A final standalone acknowledgement closes the exchange. That gives **18.75% fewer transmissions** and **15 fewer BarkMesh bytes** per batch. Byte counts exclude lower-layer framing. Both tests had bundling enabled. The pause deliberately put the next request outside the 12 ms opportunity to combine packets.

## Cache and background activity

The first `Handshake` and `GetArkInfo` pair used ten transmissions in 2.27 seconds. Repeating the identical pair took 11.34 ms in total and used zero radio packets. Station A's existing metadata cache served both calls. A single uncached `NextRoundTime` call used four packets.

One additional spaced batch recorded 20 packets. We could not attribute the four extra packets to a particular operation on the shared link. The CSV retains this batch as `extra_traffic`. We excluded it from the paired comparison and repeated it. Both stations' cumulative packet, byte and bundle counts matched the sum across all eight batches. There were no retries or reconnects.

## Scope

The probe submitted read-only requests to Station A's loopback relay. A had no external network interface. The two radios used Short Turbo, 219-byte frames, 16/12 windows, slim headers and hybrid TLS. B used its configured Tor route. We compared counters at idle boundaries and checked transmitted counts against the opposite radio's received counts.

Timing includes local RPC overhead, both radio directions and upstream delays on cache misses. We did not time Tor separately. Two clean batches per mode are too few to estimate payment latency. The probe made no payment, accessed no wallet and changed no station settings.

## Checking the radio window tool

December 23, 2026 · A separate 20-second measurement included four consecutive public `NextRoundTime` calls. The [read-only tool](../../test/radio_window.py) agreed with separately sampled monitor counters on both sides.

| Station | Sent | Received | Sent bytes | Received bytes | Combined ACKs | Retries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A | 5 | 8 | 181 | 212 | 3 | 0 |
| B | 8 | 5 | 212 | 181 | 0 | 0 |

The four calls took 3,124, 945, 694 and 811 ms respectively. The same packet count as the earlier batches came with a much longer wait on the first call. We did not isolate the source of the delay. A separate quiet window caught four background packets totaling 132 bytes, so link totals alone cannot identify a payment.

### Background traffic on December 23

A separate 250.5-second Signet observation with `--bursts` saw one group of four transmissions. A sent two packets totaling 49 BarkMesh bytes and B sent two totaling 83. Both receivers agreed on packets and bytes. There were no retries. A separate sample showed the station in the `chain` stage during this group. Eleven groups of the same size appeared about five minutes apart over the longer observation. The counters alone cannot identify the exact requests.

The tool first observed counters changing at 214.4 seconds and confirmed stable idle reports at 220.4 seconds. That six-second gap includes polling and the wait for stable reports. It cannot measure airtime or payment speed.
