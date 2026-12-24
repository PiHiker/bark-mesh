# One last fragment on Short Turbo

December 23, 2026 · [Radio measurements](short-turbo-recovery-2026-12-23.csv) · [Retry simulations](retry-notes.md) · [Window study](transport-2026-12-23.md)

**We recovered both a missing acknowledgement and a missing fragment.** The five-attempt control timed out at the sender even though the receiver had already delivered the message. Both policies delivered each test message once. The trial measured transport reliability with synthetic data. It did not time a payment.

| Controlled loss | Original five attempts | One extra fragment | Deliveries per message |
| --- | --- | --- | ---: |
| None, four exchanges per policy | 16 frames, 408 bytes | 16 frames, 408 bytes | 1 |
| First five acknowledgements suppressed | Sender timed out | Sixth attempt confirmed | 1 |
| Third fragment suppressed five times | Not run | Seven-fragment message completed | 1 |

The two radios ran Short Turbo on 2.8.3 alpha at hop limit 0, with 219-byte frames, windows of 16 and 12, hybrid TLS, slim headers and combined acknowledgements enabled. Isolated test processes had no wallet mounts or Internet access. A test hook suppressed selected frames before transmission. The surviving traffic crossed the physical link. This small test does not measure the frequency of natural loss.

For the clean comparison, the same connection alternated two exchanges at a time in original, new, new, original order. The receiver delayed replies by 80 ms so acknowledgements went separately. The frame and byte counts sum both stations' transport counters and exclude pairing and radio overhead. The loss tests used separate synthetic messages. The missing fragment belonged to a 1,250-byte request.

**What changes on a bad link.** After five attempts the sender may send one more fragment if exactly one remains pending, including a request for a lost acknowledgement. It keeps the same sequence number. If several gaps remain it stops. The extra attempt can cost one additional acknowledgement interval (10 seconds here) per affected window. Pairing, full headers and other presets keep their original retry budget.

**What stays the same.** No new payment is submitted. A missing acknowledgement still leaves the payment outcome uncertain. Check wallet history before taking further action.
