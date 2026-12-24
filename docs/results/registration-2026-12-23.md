# Skipping a redundant compression pass

December 23, 2026 · Offline · Python 3.13 · 219-byte frames · Short headers · Portable C

A registration can combine outputs from a mailbox with outputs already registered on the same link. The previous encoder tried LZMA2 before checking those combined slots. A single fragment is already the minimum. The encoder now skips the long compression pass if DEFLATE or a validated reference already fits one fragment.

| Generated case | Pairs | Median CPU before | Median CPU after | Total fragments per variant |
| --- | ---: | ---: | ---: | ---: |
| Mixed slots | 96 | 12.167 ms | 1.800 ms | 96 |
| Changed final byte | 48 | 20.655 ms | 21.825 ms | 7,308 |
| Mailbox alone | 96 | 0.553 ms | 0.571 ms | 96 |
| Repeated bytes | 96 | 1.915 ms | 0.359 ms | 96 |

Both versions produced identical bytes in all 336 pairs and every decode matched the input. The mixed case saved about 10 ms of median CPU time. The changed-byte and mailbox-only controls were slightly slower in this run. No reduction in radio traffic or payment latency was measured.

## Method

With large RPCs and compact metadata enabled, we compared the prior and updated protocol v3 registration encoders in one process. Each call used a fresh in-memory cache. Python's random generator used seeds 331–426 and two equal-sized outputs cycling through 9,500, 19,000, 36,000 and 63,000 bytes each. The first was in the mailbox and the second in registered history. Variant order alternated every four seeds.

The mixed case registered both. The miss flipped the last bit of the second output for the first 48 seeds. The mailbox-only case registered the first. The compressible control used repeated x and y bytes instead. CPU timing covered encoding and metadata compaction. Decoding and cache setup were outside the timer. The [regression test](../../test/test_packing.py) checks both a hit and a changed byte.

See [Short Turbo](short-turbo-2026-12-23.md) for the separate physical test, which predates this change.
