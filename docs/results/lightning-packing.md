# Lightning invoice packing

On January 1, 2027, two nearby Meshtastic radios carried the same eight synthetic Lightning exchanges with packing off and on. **Data fragments fell from 51 to 45. Total radio time was essentially unchanged.** No wallet, payment, Tor connection or Ark server participated. For real payments, see the [Mainnet Lightning receipts](README.md#mainnet-lightning-receive).

## Two-radio comparison

Both stations used a Signet profile, hybrid TLS, 219-byte frames, slim headers, direct radio delivery and acknowledgement windows of 16 at A and 12 at B. Each request went from A to B. A checked the restored reply and B checked the restored request. Short and longer invoices used synthetic data without valid signatures or checksums. The longer example included two routing hints.

| Invoice | Message carrying the invoice | Data fragments, off → on | Radio round trip, off → on |
| --- | --- | ---: | ---: |
| Short | Initiate payment | 2 → 2 | 502 → 472 ms |
| Short | Return invoice | 2 → 1 | 499 → 352 ms |
| Short | Return status | 2 → 1 | 499 → 343 ms |
| Short | Prepare claim | 15 → 15 | 2,397 → 2,944 ms |
| Longer | Initiate payment | 3 → 2 | 628 → 493 ms |
| Longer | Return invoice | 3 → 2 | 618 → 507 ms |
| Longer | Return status | 3 → 2 | 635 → 512 ms |
| Longer | Prepare claim | 13 → 12 | 2,452 → 2,618 ms |

The table counts the direction carrying the invoice. Those messages used 43 → 37 data fragments. Each comparison also carried eight single-fragment messages in the opposite direction. Counts exclude handshake, acknowledgements and retries. The timer at A covers the request and reply, including any retransmission delay. The measured round trips sum to 8.230 → 8.241 seconds. A retry occurred during the longer packed claim. The two unchanged messages kept their original bytes.

This is one observation per condition. The test alternated which encoding ran first. An initial run stopped after 15 exchanges because the fixture closed B before the last transmission finished. We corrected the fixture to wait for acknowledgement and repeated all 16 exchanges. The table uses only that complete repeat. [Measurements](lightning-packing.csv)

## Offline comparison

We generated 60,000 synthetic BOLT11-shaped strings, evenly split between Mainnet and Signet prefixes, with five profiles covering short descriptions, longer descriptions and route hints. Each string appeared in all four message types. The relay restored all 240,000 messages byte for byte. At a 219-byte frame size with slim headers, 163,118 messages saved at least one data fragment. The rest retained their original bytes.

| Message | Modeled fragments without packing | With packing | Reduction |
| --- | ---: | ---: | ---: |
| Initiate payment | 186,665 | 139,290 | 25.4% |
| Return invoice | 157,186 | 114,489 | 27.2% |
| Return status | 157,566 | 115,682 | 26.6% |
| Prepare claim | 1,226,614 | 1,182,075 | 3.6% |
| **Total** | **1,728,031** | **1,551,536** | **10.2%** |

The model counts only the message containing the invoice. It adds the application header and one TLS record overhead, then rounds up to 211-byte fragments. The estimate omits acknowledgements, additional TLS records and retransmissions. Proof bytes dominate claim preparation and pass through unchanged. This synthetic mix does not predict the distribution of real payments.

See [configuration](../experimental-rails.md#invoice-packing) and the [wire format](../../PROTOCOL.md#invoice-packing).
