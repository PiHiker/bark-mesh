# Station wakeups on two radios

December 22, 2026 · [216 timed exchanges](wake-radio-2026-12-22.csv)

Station A handled incoming messages sooner in 107 of 108 pairs. The gain on the radio was smaller. Chat round trips improved in 35 of 54 pairs. Mailbox round trips improved in 26 of 54, with two long waits in the event condition. There were zero link retries or reconnects in either condition.

| Time in milliseconds | Poll median | Event median | Poll p95 | Event p95 |
| --- | ---: | ---: | ---: | ---: |
| Chat handling delay on A | 120.394 | 0.075 | 184.137 | 0.275 |
| Chat round trip | 342.048 | 327.766 | 996.868 | 375.423 |
| Mailbox handling delay on A | 29.117 | 0.078 | 46.555 | 0.419 |
| Mailbox round trip | 297.995 | 303.515 | 353.462 | 386.626 |

The first 14 chat pairs showed a larger median gain (385 to 319 ms) than the 40-pair repeat (333 to 331 ms). The two slowest event-driven mailbox exchanges took 673 and 1,307 ms. These small samples describe this bench. They do not establish a payment speedup or predict tail latency on a different link.

## What the radios measured

Two Meshtastic radios ran Short Turbo with firmware 2.8.3 alpha, a 219-byte frame limit, slim headers, wide acknowledgements and zero hops. The acknowledgement windows were 16 on A and 12 on B. Both conditions used the same authenticated hybrid TLS link within each run. Only the station loop's wakeup behavior varied.

Station B sent either a synthetic chat message or a mailbox-ready notice. Station A answered with a two-byte test receipt. B measured the entire exchange on its own clock. A separately measured the delay between its local notification and handling it. No measurement requires agreement between station clocks. The test included no wallet operations, Ark calls or Tor round trips.

Polling waited up to 200 ms for chat with watches disabled and 50 ms for mailbox alerts with watches enabled. In the event condition a local socket woke the waiting loop, with a 200 ms timer fallback. The first run alternated order for 14 pairs of each kind. The next two runs added 40 pairs each for mailbox and chat, respectively. Each used a balanced, randomized order and the same pre-send pause for both exchanges in a pair.

## Reading the data

Match rows by `run`, `kind` and `pair`. The `index` field gives transmission order within a run. Each pair has one `poll` and one `event` row. `dispatch_ms` measures Station A's local delay and `turn_ms` measures Station B's round trip. `retries_to_date` is cumulative across both ends in that run. Medians pool individual observations by mode. The 95th percentile uses the nearest rank. All measurements are retained, including stalls.
