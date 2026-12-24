# Long Fast relay check

December 23, 2026 · [Measurements by direction](long-fast-hops-2026-12-23.csv)

**All nine encrypted round trips completed directly.** Across 18 received application frames, none showed a consumed relay hop. The test did not establish whether the other radios heard or repeated a copy. It does not demonstrate a physical two-relay route.

| Hop limit | Completed | Median round trip | Received via relays |
| ---: | ---: | ---: | ---: |
| 0 | 3 of 3 | 3.74 s | 0 of 6 |
| 1 | 3 of 3 | 3.44 s | 0 of 6 |
| 2 | 3 of 3 | 3.13 s | 0 of 6 |

Both lab endpoints used Long Fast, firmware 2.8.3 alpha, 219-byte frames and a single established hybrid TLS connection for synthetic requests and replies. Meshtastic PKI remained enabled. The test stations ran without wallet mounts or Internet access. The other radios were left untouched. Each round trip was timed by the initiator. The samples are too small to rank hop limits by speed.

The [Meshtastic packet definition](https://github.com/meshtastic/protobufs/blob/master/meshtastic/mesh.proto) describes the difference between the starting and remaining hop limits. With a starting limit of 2, a remaining limit of 2 indicates direct delivery, 1 indicates a relay, and 0 indicates two relay decrements. The [routing algorithm](https://meshtastic.org/docs/overview/mesh-algo/) permits forwarding but does not require a packet to reach the destination through a relay.

The endpoints reported zero test retries. Their final cumulative counters differed by one frame in the A to B direction at separate sampling times. We did not use those totals to infer a route or to claim zero frame loss. Each of the nine application requests and nine replies had its own matching hop observation.

## Offline check with no direct path

A separate test used the BarkMesh transport, the hybrid TLS helper and the radio send interface with two simulated forwarders in series. Hop limits 0 and 1 prevented pairing. At 2, three exchanges with request sizes of 8, 256 and 3,800 bytes all arrived byte for byte in both directions. This checks the software path only. It does not test Meshtastic firmware forwarding, RF conditions or radio airtime.
