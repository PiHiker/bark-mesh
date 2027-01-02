# Lab results

[Full timeline](#measurement-log) · [Mainnet chart](README.md#short-turbo-on-mainnet) · [Signet chart](README.md#short-turbo-on-signet)

[Dated test notes](#measurement-log) · [Payment times](#payment-timing-over-two-radios) · [Pairing](#pairing-with-wider-windows) · [Automatic renewal](#automatic-renewal-over-two-radios) · [Funded Signet tests](#funded-signet-tests) · [Radio comparison](#two-radio-compression-comparison) · [Compression measurements](#compression-progress) · [Reproduce the results](#reproduce-the-results)

### Early gateway timings

The first 11-sat Signet send from A to B timed out during registration. A later sync completed the original payment. The interruption prevents a useful end-to-end timing. The return from B to A took roughly 270 seconds.

With early compression and automatic recovery, the next Long Fast pair took about **200 seconds A → B** and **240 seconds B → A**, from the offer until both station reports updated. Both completed without manual intervention.

[![Approximate early Long Fast timings followed by medians of the later measured transfers, grouped by radio preset and direction.](peer-history.svg)](peer-history.svg)

The [early estimates](early-payments.csv) are excluded from the 18 timed transfers below. Later medians use the time from offer creation to the later of verified debit and credit. Long Fast has two timed transfers each way. Medium Fast has seven each way. The chart shows the fastest individual runs separately. Different histories, retries, software and radio presets prevent attributing the entire change to compression.

### Payment timing over two radios

The radios were close together on a bench. Runs 1–2 used Long Fast with a window of two and separate acknowledgements. Runs 3–4 used Long Fast and runs 5–18 used Medium Fast, all with a window of four and combined acknowledgements enabled. The two slowest Medium Fast runs each took 55 seconds. They recorded two and three retries across both radios. Field performance remains unmeasured.

**The last four Signet peer payments in the original 18 verified in 19 to 55 seconds.** Each sent 11 test sats over the same Medium Fast link. A was mesh-only and B provided the gateway. Both used 208-byte frames, a window of four and combined acknowledgements. Neither reconnected.

[![All 18 Signet payment times in trial order. Four Long Fast payments took a median of 112.5 seconds and 14 Medium Fast payments took a median of 37 seconds.](payments.svg)](payments.svg)

| Transfer | Offer to verification | Submission to verification | Retries across both radios |
| --- | ---: | ---: | ---: |
| A → B, first | 45 s | 43 s | 0 |
| B → A, first | 25 s | 22 s | 0 |
| A → B, repeat | 55 s | 52 s | 3 |
| B → A, repeat | 19 s | 17 s | 0 |

Median time from offer creation was 35 seconds, up from 21.5 seconds in the previous four tests. All 14 Medium Fast payments in this sample verified within a minute, with a median of 37 seconds. The first registration on the repeat A → B transfer fit in 34 bytes. Its observation window also included three radio retries. Background traffic can contribute to those counts.

[![Four mailbox replies shrank by 89.3 to 91.7 percent with shared registration history.](mailbox.svg)](mailbox.svg)

| Return to A | Original reply | Ordinary encoding | Sent with shared history | Reply bytes saved | Estimated data packets |
| --- | ---: | ---: | ---: | ---: | ---: |
| First | 5,955 B | 4,920 B | 443 B | 91.0% | 26 → 3 |
| Repeat | 6,519 B | 5,378 B | 449 B | 91.7% | 29 → 3 |
| Previous session, first | 4,827 B | 4,004 B | 427 B | 89.3% | 22 → 3 |
| Previous session, repeat | 5,391 B | 4,462 B | 438 B | 90.2% | 24 → 3 |

The savings column uses the ordinary compressed size as its baseline. For example, sending 443 bytes instead of 4,920 saved 91.0%. B computed both encodings for each actual reply and transmitted only the smaller one. A verified the full reconstructed bytes. The eight-byte hint grew the request from 153 to 161 bytes, still one packet. Packet counts assume 208-byte frames and one unpadded TLS record. They cover only the mailbox reply and omit acknowledgements, retries and other payment steps. These figures measure the total benefit of shared history. The live counters cannot isolate the additional DEFLATE setting. Payments without shared history may see no reduction.

#### Reproduce the charts

The [comparison chart](compare.svg) reads [peer payments](payments.csv), [matched radio calls](preset-radio.csv) and [Mainnet receipts](short-turbo-mainnet.csv). The [Ark payment chart](evolution.svg) groups the trials in the [dated measurement log](#measurement-log) by their start and end events. The [data reuse chart](shared-history.svg) reads [generated replies](short-turbo-2026-12-23.csv), [radio comparisons](radio-comparison.csv) and [encoder measurements](proof-radio-2026-12-22.csv). The [Mainnet stages](short-turbo-mainnet.svg) use [four Short Turbo pairs](short-turbo-mainnet.csv). The [window comparison](short-turbo-managed.svg) reads [six synthetic transfers](short-turbo-managed.csv).

The [Medium Fast chart](radio-bench.svg) reads [two Signet payments](signet-check.csv) and [four synthetic radio exchanges](radio-comparison.csv). The mailbox comparison counts data packets in the reply. The registration comparison counts data packets in the request.

The charts use [early estimates](early-payments.csv), [payment timings](payments.csv), [payments during renewal testing](renewal-payments.csv), [mailbox sizes](mailbox.csv) and [pairing observations](pairing.csv). Run numbers refer to payment order across sessions. In the payment CSVs, `ack_window` is the maximum group after pairing and `combined_acks` records whether a reply can carry an acknowledgement. Retry counts cover both radios during each observation window.

Run the [chart generator](charts.py) from the repository root with Python 3. It uses only the standard library and works offline.

```sh
python3 docs/results/charts.py
```

#### Earlier timing trials

In the immediately preceding session, the first pair took 39 seconds from A to B and 24 seconds back. The repeat took 19 seconds each way.

Four earlier peer payments on Signet finished in **16 to 48 seconds** using the Medium Fast modem preset. Each test started on a paired link. A was mesh-only and B provided the gateway. The stations used 208-byte frames, a window of four and combined acknowledgements.

| Preset and run | A → B from offer | B → A from offer | A → B from submission | B → A from submission |
| --- | ---: | ---: | ---: | ---: |
| Long Fast | 99 s | 120 s | 92 s | 115 s |
| Medium Fast, first pair | 48 s | 38 s | 45 s | 36 s |
| Medium Fast, same session | 16 s | 39 s | 14 s | 36 s |

Both clocks stop at the later of the verified debit and credit. Offer creation includes the address exchange. The dashboard starts its timer at submission to Bark. Neither measure includes pairing or operator time. The fastest send reused an output from the previous receipt. Its first registration fit in 34 bytes. The other first registrations needed more than one data packet.

These are individual observations on a short link. The preset, prior outputs, message sizes and retries affect timing. The sample cannot isolate a speedup from software alone or predict performance at longer distances.

### Pairing with wider windows

At 208 bytes the configured window now applies after the first ClientHello fragment. A replacement handshake probes a missing receipt within two acknowledgement intervals, before the candidate expires after three idle intervals. The 200-byte profile still acknowledges pairing fragments individually.

| Simulated 208-byte pairing | Window 2 | Window 3 | Window 4 |
| --- | ---: | ---: | ---: |
| Unique data packets | 22 | 22 | 22 |
| Standalone acknowledgements, no loss | 13 | 10 | 8 |
| Total transmissions, no loss | 35 | 32 | 30 |
| Total with the first transmission dropped at each end | 37 | 34 | 32 |

Ten trials per setting produced the same counts. A separate reconnect test dropped one transmission at a time at each of 32 positions with a window of three and 30 positions with a window of four. All 62 replacement sessions paired and delivered a test message.

**Physical radio check.** In the first paired report after restarting both stations, each had sent 15 packets and received 15, for 30 transmissions total. Neither retried. A paired in 27.0 seconds and B in 25.3 seconds, compared with 34.0 and 32.5 seconds in the prior session. These times are separate from the payment measurements.

[![Hybrid TLS pairing on Medium Fast. Station A improved from 34 to 27 seconds and B from 32.5 to 25.3 seconds.](pairing.svg)](pairing.svg)

### Automatic renewal over two radios

**Next available round.** With nine blocks left before the earliest expiry, mesh-only Station A automatically requested a delegated Signet renewal over Meshtastic. The gateway accepted one submission. A checked the round, matched the successful refresh in wallet history and verified spendable replacements for all nine inputs. The earliest expiry advanced **135 blocks**. About **13½ minutes** elapsed from the initial check through verification, including two waits between checks. This was a separate run from the [manually approved renewal](#funded-signet-tests).

**Payments and change.** We sent 11 Signet sats in each direction twice on the bench. Both sessions used Medium Fast, 208-byte frames, a four-packet window and combined acknowledgements. All four transfers reconciled on both stations with zero observed retries. Both returns exceeded the one-minute target, measured from the offer to the later of debit and credit verification. The [four rows](renewal-payments.csv) also show the shorter times measured from submission.

[![The first pair verified in 26 and 67 seconds. The second pair verified in 22 and 61 seconds.](renewal-payments.svg)](renewal-payments.svg)

**Future rounds.** After the first pair, only three of four outputs had a scheduled round. The smaller remainder could not form a refresh by itself. Naming every input in advance limited how [Bark grouped the outputs](https://gitlab.com/ark-bitcoin/bark/-/blob/bark-0.9.3/bark/src/refresh/planner.rs#L426-430). BarkMesh now lets Bark select small companion inputs and checks coverage against the entire spendable set. After the update A recognized the partial schedule without repeating the request. The second pair changed the spendable set again.

A detected that change automatically. A separate check of Bark's records matched **all four current outputs** to one future round, including the smaller receipt. The round was scheduled **24 blocks before the earliest expiry**. Execution of that future round remains unverified.

**Recovery caveat.** During the 61-second return, about 32 seconds elapsed between A starting a recovery mailbox update and B reporting an error. The payment verified. [Bark stores the output separately](https://gitlab.com/ark-bitcoin/bark/-/blob/bark-0.9.3/bark/src/vtxo/mod.rs#L322-342) and [can retry recovery registration during a full sync](https://gitlab.com/ark-bitcoin/bark/-/blob/bark-0.9.3/bark/src/lib.rs#L2942-2980). This test did not confirm a later recovery upload or a restore from seed.

### Scheduled renewal tests

These offline tests use the Go hybrid TLS helper, simulated radios and wallet and Ark fixtures. Six repetitions covered 200-byte and 208-byte frames with a four-packet acknowledgement window.

- A scheduled a future renewal, paid 11 simulated sats to B and reconnected. B paid 7 back. Both wallets verified each transfer. A reconciled its spent input and scheduled the changed funds.
- In a separate test, A lost the scheduling reply. After reconnecting it recovered the target block from Bark, waited for a confirmed funding transaction and verified the new expiry. Each run made exactly one submission.
- The offline suite also checks expired inputs, unresolved payments, wallet startup, partial schedules, restart recovery and Mainnet exclusion. The funded test below predates automatic scheduling.

After [setting up the tests](../testing.md#tests), run the two relay scenarios from the project root.

```sh
export PYTHONPATH=app:output/relay-libs:test
for size in 200 208; do
  BM_FRAME_BYTES=$size python3 -m unittest \
    test_gateway.RelayTest.test_pay_both_ways_while_scheduled_then_reconcile_change_over_radio \
    test_gateway.RelayTest.test_scheduled_refresh_recovers_lost_submission_through_new_tls_session
done
```

### Mainnet wallet initialization over two radios

A started with only loopback, a physical radio and an empty wallet directory. B forwarded requests through Tor. The pair used mutually authenticated hybrid TLS, 208-byte frames and a four-packet window. The first build could reach Ark but blocked part of the initial chain scan. With both stations updated, Bark completed wallet creation and the network check in **98.4 seconds after pairing**. The gateway had no wallet. No wallet was initialized online and copied to A.

The initial scan sent 13 batches of four script-history queries. Each 130-byte request held four binary hashes and two framing bytes. Each empty-history batch came back in 24 bytes after actual lookups. This measures one new wallet on a bench. Recovery of a used wallet can require substantially more data.

The [large-proof chart](mainnet-proofs.svg) separates six live payloads from four synthetic compression cases. In the first funded Mainnet inbox check, a **96,470-byte** Ark response was compressed to **29,951 bytes** for the radio link. Two subsequent registrations carried **30,067** and **28,692 bytes** from **96,466-byte** source messages. A later registration in the return sent **2,412 bytes** from a **96,466-byte** source message. A second funded inbox check carried **138,356 → 39,525 bytes** for the first proof and **138,352 → 57 bytes** for the cached registration. These are payload sizes, not complete transaction times.

The funded 21-sat payment arrived at A and was returned through the same radio gateway. A USB interruption left the original send uncertain; Bark resumed its saved action after reconnection. The wallet later showed exactly one successful 21-sat debit to the return destination and one successful inbound credit. The station journal reconciled the debit as sent. No second send was submitted. This verifies one real payment and its recovery path; it does not establish a general Mainnet reliability rate.

### Read-only Mainnet check

Two simulated radios used the hybrid TLS helper with 208-byte frames, a four-packet window and combined acknowledgements. Station B relayed public requests over Tor to the live Mainnet services. No wallet, payment address or funds were involved.

Ark completed the handshake and identified its network as Bitcoin Mainnet. The chain adapter matched the Bitcoin genesis hash, read the tip height, verified the block header against the tip hash and retrieved fee estimates. No simulated radio packets needed a retry.

The accompanying payment request, approval, reconnect and delegated renewal tests used simulated wallets and services. This read-only check did not test settlement or renewal.

### Funded Signet tests

In separate tests before the v3 comparison, a mesh-only Bark wallet used two physical radios and an Internet-connected gateway. The wallet signed locally. These tests used Signet funds.

| Operation | Observed result | What the measurement covers |
| --- | --- | --- |
| Receive from a faucet | 269 s, 145 s and 92 s | Request to verified credit in three separate runs. The first also processed previous renewal work. |
| Receive with indexed registration | 119 s | First observed waiting state to verified credit. The 2,261-byte registration took 36 bytes in one data packet. |
| Pay an external Ark address | 85 s | Approval to verified sender debit. Recipient pickup was outside the test. |
| Delegated renewal | Earliest expiry advanced 108 blocks | Bark verified spendable replacement outputs after an approved round. |

The builds, starting states and radio conditions differed. In the 92-second receive, the mailbox reply took nine data packets and the 2,586-byte registration fit in one at 110 bytes. In the indexed run the mailbox reply took ten. A one-packet registration is only one step of receiving a payment.

### ArkFaucet to Station A

**One 500-sat Signet receipt took 33 seconds** from the [ArkFaucet](https://arkfaucet.com/) request to the matching credit in A's history. A's balance increased by 500 sats. The faucet confirmed the request after 7.9 seconds. The paired bench radios used Medium Fast, 208-byte frames, a four-packet window and combined acknowledgements. The observation window included two retries and no reconnects.

B reached the faucet over the configured Tor route. A checked the mailbox through B over Meshtastic. The 836-byte reply took 727 bytes. A referenced the received output to reduce its 834-byte registration to **34 bytes**. The recovery update for this payment succeeded. That result does not confirm recovery of the earlier failed update.

After the receipt, Bark reported all five spendable inputs in a future round 24 blocks before the earliest expiry. Execution remains unverified. This run used the existing single-payment mailbox format and predates the following compression changes.

### Signet payments after the compression update

Station A had only a radio link. Station B relayed requests over Tor. The two bench radios paired using hybrid TLS on Medium Fast with 208-byte frames, a four-packet window and combined acknowledgements. Pairing took 30 transmissions and finished before the first offer. A reported 28.4 seconds and B reported 26.6 seconds.

| Direction | Amount | From offer | From submission to Bark | Radio retries |
| --- | ---: | ---: | ---: | ---: |
| A → B | 11 Signet sats | 24 s | 21 s | 0 |
| B → A | 11 Signet sats | 22 s | 19 s | 0 |

Both clocks stop when the later of the debit and credit verifies. After each payment both balances matched the expected change with no pending debits. Neither station reconnected. These are two observations on a short link. The payment histories differed from earlier runs, so the timing change cannot be attributed to compression alone.

For the return, B compared **1,744 bytes** with ordinary compression against **350 bytes** using shared history. A verified the full 1,997-byte mailbox reply. The 1,995-byte registration request fit in **34 bytes** and the recovery update succeeded. The counters measure the benefit of shared history across both encoders. The [separate radio comparison](#compact-replies-over-two-radios) isolates the new format.

**Renewal check.** At startup an early inventory check failed while Bark was starting. After both payments, an operator status check detected changed outputs. The radio transmit counters then stayed flat for 292 seconds. At the next automatic check B relayed one successful renewal submission. Bark's records matched all five spendable outputs to a delegated round scheduled 24 blocks before the earliest expiry. The round was still pending when measured.

### Compact mailbox replies

With matching registration history, the new format binds the ordered source digests and the complete original reply in one SHA-256 commitment. Each station builds the same dictionary from at most four recent registrations in its TLS session. Only the last 32 KiB enter DEFLATE. A single payment carries a variable-width checkpoint. A batch keeps the original message boundaries, checkpoints and pagination flag. Mixed notices bypass compression.

| Payments waiting | Previous reply | Compact reply | Data packets at 208 B |
| ---: | ---: | ---: | ---: |
| 1 | 335 B | 285 B | 2 → 2 |
| 2 | 4,644 B | 543 B | 25 → 3 |
| 3 | 6,965 B | 804 B | 37 → 5 |
| 4 | 9,286 B | 1,059 B | 49 → 6 |

These synthetic messages each share 2,100 bytes with a different recent registration and add 210 new bytes. The earlier encoder could use shared history for only one message. The packet counts assume a single unpadded TLS record. A separate test measured **49 and 6** data packets through the real TLS helper on a warm simulated link. The receiver reconstructed the original four-message batch in both cases. A fresh session, unrelated history or a larger checkpoint can reduce the savings.

```sh
PYTHONPATH=app:output/relay-libs:test python3 test/measure.py --mailbox-sweep
```

### Compact replies over two radios

**The compact reply used 88% fewer data packets.** Two physical Meshtastic radios on the bench exchanged the four-message sample above in a single hybrid TLS session. Each read sent the same 161-byte request. Station A reconstructed the full reply byte for byte with each encoding. The test used synthetic data with matching history, no wallets and no upstream connection.

| Exchange in test order | Request data packets | Reply data packets | Total transmissions | Round trip |
| --- | ---: | ---: | ---: | ---: |
| Registration, previous (203 B) | 2 | 1 | 4 | 2.74 s |
| Registration, split DEFLATE (160 B) | 1 | 1 | 3 | 2.30 s |
| Mailbox, compact (1,059 B) | 1 | 6 | 10 | 9.77 s |
| Mailbox, previous (9,286 B) | 1 | 49 | 64 | 73.38 s |

Both radios used Medium Fast, 208-byte frames, a four-packet window and combined acknowledgements. Total transmissions include standalone acknowledgements. Neither radio retried a packet. Round trips start when A sends the request and stop when A verifies the response. Payment processing and pairing are outside this measurement.

In the first session the test stopped waiting for the previous mailbox encoding after 55 seconds. We increased the test timeout and repeated all four exchanges. The table shows that complete run. The [registration comparison](#checking-packet-boundaries) used the same output in both requests.

### Two-radio compression comparison

Two physical Meshtastic radios carried synthetic Ark messages over one authenticated hybrid TLS session. The radios used a 208-byte frame limit and a two-packet acknowledgement window. Pairing took 94.85 seconds, with 22 data packets and no retries. The comparison selected the v2 and v3 encodings inside that same session. The test ran without an upstream connection or a funded wallet.

| Message and encoding, in test order | Request packets | Reply packets | Retries | All transmissions | Round trip |
|---|---:|---:|---:|---:|---:|
| Round status, v3 | 1 | 2 | 0 | 5 | 12.91 s |
| Round status, v2 | 1 | 17 | 2 | 31 | 116.02 s |
| Round status, v3 repeat | 1 | 2 | 0 | 5 | 12.74 s |
| Registration, v3 | 1 | 1 | 0 | 4 | 5.02 s |
| Registration, v2 | 5 | 1 | 2 | 12 | 36.20 s |

The receiver checked every reconstructed byte. Request and reply columns count data packets only. The total includes acknowledgements and retries. Time runs from request to reconstructed reply, excluding pairing.

- **Status reply.** The fixture repeated the byte values 0 through 255 twelve times. A sent a digest and B had no matching cached reply. The reply fell from 3,072 to 300 bytes, saving **15 of 17 reply packets (88%)**.
- **Registration request.** Both stations already knew a mailbox output and previously registered change. The request fell from 772 to 36 bytes, saving **four of five request packets (80%)**.

Both v2 exchanges needed two retries. Radio conditions and retry counts affect elapsed time. These five exchanges cannot predict the duration of a payment or renewal. The 17-packet baseline applies to a conditional v2 request with a missing cache entry. A first, unconditional v2 query can already use independent compression.

### Checking packet boundaries

**Split DEFLATE blocks.** The encoder probes up to three positions for a long repeated span and tries block boundaries around that span. DEFLATE can store adjacent random bytes separately while encoding the repetition as a match. A synthetic registration fell from 203 to 160 bytes, which the TLS test measured as two packets falling to one at 208 bytes.

With the earlier memory-level optimization enabled in both runs, 745 of 10,560 synthetic messages saved one data packet. None grew. The total fell from **96,595 to 95,850 data packets (0.77%)** and saved **32,584 payload bytes**. The estimate excludes acknowledgements and retries. These figures cover 200-byte and 208-byte frames and keep the earlier mailbox format to isolate the effect of block splitting. The extra encoding uses more CPU when a long match is found.

```sh
PYTHONPATH=app:output/relay-libs:test python3 test/measure.py --split-sweep
```

**Earlier memory-level comparison.** The following experiment disables block splitting.

The sender tries a second DEFLATE setting for output registrations and mailbox deltas when a message spills at most 64 bytes into the final packet. It compares zlib memory levels 8 and 5 for independent streams, or 8 and 2 with a dictionary. The alternate stream must save at least one data fragment. Existing decoders can read both streams.

| Frame size | Message | Synthetic cases | Saved one packet | Added packets |
| --- | --- | ---: | ---: | ---: |
| 200 B | Registration | 1,920 | 92 | 0 |
| 200 B | Mailbox reply | 1,440 | 60 | 0 |
| 208 B | Registration | 1,920 | 81 | 0 |
| 208 B | Mailbox reply | 1,440 | 55 | 0 |

A 208-byte example went from 587 to 539 bytes for a registration. A mailbox reply went from 546 to 542 bytes. Each change saved the fourth packet. The sweep varies the lengths of repeated and new data. The mailbox cases use a synthetic 128-byte query body with room for the history hint at both frame sizes. These frequencies describe the fixtures only.

After [setting up the tests](../testing.md#tests), run the comparison from the repository root.

```sh
PYTHONPATH=app:output/relay-libs:test python3 test/measure.py --output-sweep
```

### Compression progress

With the default settings, one fewer fragment saves one radio transmission and one acknowledgement in a loss-free exchange. The packet budget is 200 bytes. After 16 bytes of fragmentation metadata, 9 bytes of application framing and 22 bytes for an unpadded TLS record, **153 payload bytes fit in one data packet**.

The [offline benchmark](../../test/measure.py) covers 26 synthetic examples at the default 200-byte frame size. Together they went from **42,466 to 9,606 payload bytes** and from **252 to 67 minimum data fragments**. Each example counts once. The examples use different baselines and include alternative replies to the same query, so these totals describe the fixture set only.

Sizes exclude framing. The last column gives the minimum outgoing data fragments for one unpadded TLS record per message, excluding handshakes, acknowledgements and retransmissions. The learned chain check counts requests and replies together.

| Message | Technique | Before | After | Fragments |
| --- | --- | ---: | ---: | ---: |
| Address request | Binary identifiers and five-bit address characters | 184 B | 107 B | 2 → 1 |
| Long chat | UTF-8 in place of Base64 | 194 B | 135 B | 2 → 1 |
| Payment offer or notice | Binary ID, amount and absolute deadline | 52 B | 27 B | 1 → 1 |
| Cosign request near a boundary | Two-byte known client and method header | 165 B | 153 B | 2 → 1 |
| Mailbox read | One-byte code for known client headers | 166 B | 153 B | 2 → 1 |
| Mailbox reply | Bounded compression of recognized outputs | 3,023 B | 2,526 B | 17 → 14 |
| Register a received output | Exact reference to a recent mailbox output | 2,536 B | 34 B | 14 → 1 |
| Deliver a payment | Reuse a matching part of a registered output | 3,014 B | 110 B | 17 → 1 |
| Register a related output | Previous registration as a dictionary with one SHA-256 commitment | 2,961 B | 693 B | 17 → 4 |
| Reordered payment outputs | Full digest and two one-byte selectors | 2,628 B | 36 B | 15 → 1 |
| Mailbox output and registered change | v3 selectors across both session caches | 772 B | 36 B | 5 → 1 |
| Two outputs with shared history | Independent v3 compression of a lookup reply | 7,046 B | 3,300 B | 39 → 19 |
| Round status after gateway cache miss | Independent v3 reply to a conditional poll | 3,072 B | 300 B | 17 → 2 |
| Registration near a boundary | Raw delta, single commitment and compact metadata | 555 B | 502 B | 4 → 3 |
| Raw transaction query | Binary ID with fixed route | 73 B | 34 B | 1 → 1 |
| Block header query | Binary ID with fixed route | 79 B | 34 B | 1 → 1 |
| Bitcoin block header | Carry the binary header and reconstruct the hexadecimal text | 162 B | 80 B | 2 → 1 |
| Fee estimates | Compress one public JSON response with a fresh DEFLATE stream | 294 B | 147 B | 2 → 1 |
| First funding lookup | Separate binary identifiers from the compressed JSON structure | 1,756 B | 502 B | 10 → 3 |
| Funding confirmation arrives | Use matching transaction data as a DEFLATE dictionary | 1,878 B | 138 B | 11 → 1 |
| Same confirmation | Acknowledge an exact match after a fresh lookup | 1,878 B | 0 B | 11 → 1 |
| New confirmation with fresh chain data | Reuse the binary block hash in the delta dictionary | 1,878 B | 114 B | 11 → 1 |
| Same confirmation with fresh chain data | Send the tip and block hash alongside the match | 1,878 B | 38 B | 11 → 1 |
| One-byte round status change | Bounded raw DEFLATE and full digest | 3,036 B | 69 B | 17 → 1 |
| First round status with repeating bytes | Independent raw DEFLATE stream | 3,072 B | 300 B | 17 → 2 |
| Learned height and block ID | Bundle two fresh reads in one exchange | 114 B | 38 B | 4 → 2 |

A separate mixed-mailbox test reduced an 834-byte registration to 34 bytes, or five data packets to one. The station retained the matching payment output and skipped unrelated notices.

**Recurring chain check.** A six-digit height and the matching block ID originally cost 114 bytes across two requests and two replies. After learning the pattern, a two-byte request and a 36-byte reply replace the four messages. The first pair still takes four data packets. A simulated TLS run measured four, then two, then two, with fresh upstream reads each time.

**Packet boundaries.** A raw stream with a one-byte marker saves five bytes on eligible mailbox and JSON responses. Two test cases dropped from 154 to 149 bytes, each saving a packet. The larger mailbox in the table still takes 15 data packets.

The Esplora examples include a two-byte HTTP status in the original size. The packed reply implies success. Errors and raw transactions stay unchanged. Only a successful full transaction lookup may decode to as much as 256 KiB of JSON. Every encoded message remains capped at 16 KiB. The first two confirmation rows show the older format with separate height and block ID checks. The next two include those checks in one response.

For a funding lookup, the request shrinks from 69 bytes to 34 by carrying a binary transaction ID. A repeat query adds a 32-byte digest and still fits in one packet. B always fetches fresh transaction data. Each peer keeps at most one public transaction response for 15 minutes within a TLS session. On a match, a changed response can use the previous bytes as a dictionary. An identical response still costs one encrypted acknowledgement packet. A missing reference falls back to a self-contained reply.

For the first reply, ordinary DEFLATE produced 708 bytes in the sample. A preset dictionary of common Esplora fields reduced that to 584 bytes. Moving hexadecimal values into a separate binary section brought it to 512 bytes. Omitting the zlib wrapper reduced it to 502 bytes, including a digest checked after reconstruction. Bark receives the original JSON bytes.

**Signet check** — a read-only test fetched a public block header through Tor. It crossed the simulated radio in one hybrid TLS data packet. The reconstructed header matched the requested block ID. Fee tables change over time, so the table uses a fixed synthetic sample.

#### Fewer packets on an established link

The original dictionary format used 737 bytes and five data packets. The compact format binds the method, the full hash of the previous registration and the full hash of the restored bytes in one 32-byte commitment. This saves 32 bytes. The receiver tries at most four recent entries in the same TLS session and rejects a missing or mismatched reference. With the Go TLS helper, the sample took 18 data packets without history and four with history.

Offers and notices still fit in a single packet. The complete encrypted packet fell from 99 to 74 bytes in the sample.

The original test sent a 2,570-byte mailbox reply through a paired Go TLS session using simulated radios at 200 bytes. The table preserves that measurement. With the extra match probes, the same reply now takes 2,526 bytes and 14 data packets. At 208 bytes the original stream already fits in 14 packets. Both profiles passed the warm-link test for all four window sizes.

| Maximum group (`BM_ACK_WINDOW`) | Data | Acknowledgements | Total packets |
| ---: | ---: | ---: | ---: |
| 1 (default) | 15 | 15 | 30 |
| 2 | 15 | 8 | 23 |
| 3 | 15 | 5 | 20 |
| 4 | 15 | 4 | 19 |

Larger groups are experimental. With 200-byte frames, pairing and one-packet messages keep individual acknowledgements. Separate tests dropped a fragment, dropped a complete acknowledgement, reordered and duplicated fragments, and exhausted the retry limit. The receiver delivered each completed message once. These measurements exclude pairing, request traffic and payment verification.

#### A repeated round check in one reply packet

The station can include a digest of its previous reply if it fits in unused request space. **Every check still goes to Ark.** An exact match needs only an acknowledgement. For a changed reply, v3 compares the full response, independent compression and any valid delta. It uses compression only when it removes a fragment. In the cache-miss fixture the receiver rebuilt every byte from two data packets, an 88% reduction from 17. This measures one reply, excluding requests, acknowledgements and retries.

The following counts were observed with the Go TLS helper and a simulated radio link. Each row counts reply data packets for a 3,072-byte synthetic server response with a 256-byte repeating pattern. The TLS implementation can split a response into several records, so observed counts can exceed the minimum above.

| Check | Earlier build | Status deltas | With first-reply compression |
| --- | ---: | ---: | ---: |
| First query | 18 | 17 | 2 |
| Same response, fresh query | 1 | 1 | 1 |
| Response changed by one byte | 17 | 1 | 1 |
| First query after reconnect | 18 | 17 | 2 |

The request carrying the digest grew from 102 to 134 bytes and still fit in one packet. The short reply carried no application payload. These counts apply to individual messages. They do not predict total payment latency.

#### Reproduce the results

After [installing the test dependencies and building the TLS helper](../testing.md#tests), run the following from the project directory. `test/measure.py` prints the size table. The 11 focused tests then exercise the codecs and a simulated radio link. The physical timings above require actual radios and will vary.

```sh
export PYTHONPATH=app:output/relay-libs:test
export BM_FRAME_BYTES=200 BM_ACK_WINDOW=1
python3 test/measure.py
python3 -m unittest test_gateway.RelayTest.test_gateway_cache_miss_sends_two_status_packets_with_v3 \
  test_packing.PackingTests.test_mixed_selectors_round_trip_and_reject_stale_or_changed_context \
  test_packing.PackingTests.test_v3_ark_replies_use_independent_streams_only_for_a_fragment_win \
  test_gateway.RelayTest.test_long_messages_fit_one_data_fragment \
  test_gateway.RelayTest.test_registration_and_mailbox_reconstruct_originals \
  test_gateway.RelayTest.test_count_warm_mailbox_reply_with_each_window \
  test_gateway.RelayTest.test_selective_retry_with_loss_duplicates_and_reordering \
  test_gateway.RelayTest.test_status_always_polls_and_reduces_repeated_radio_reply \
  test_gateway.RelayTest.test_renewal_across_a_new_tls_session \
  test_gateway.RelayTest.test_mesh_request_gateway_payment_and_receipt_after_reconnect \
  test_gateway.RelayTest.test_chain_replies_reach_http_without_changing_a_byte
```

The full offline run with `make test` passed 236 Python tests and 13 dashboard tests. It skipped the optional public Signet probe and validated all four Compose profiles.

References are scoped to one authenticated session. A missing reference cannot authorize a payment. The gateway passes signed request bodies intact and checks reconstructed registration bytes. Compression runs before TLS encryption.

## Measurement log

| Date in 2027 | Test | Measurements and timing notes |
| --- | --- | --- |
| Jan 1 | [Mainnet Lightning send](README.md#mainnet-lightning-send) | A submitted 21 sats. Bark returned `paid` after 24.906 s. The 20-sat fee brought the debit to 41 sats. |
| Jan 1 | [Mainnet Lightning receives](README.md#mainnet-lightning-receive) | A verified three separate receipts. One took 66.33 s from manual sync, one was already settled when checked and one took 54.872 s from alert handling. |

| Date in 2026 | Test | Measurements and timing notes |
| --- | --- | --- |
| Dec 20 | [First Signet payments on Long Fast](#early-gateway-timings) | The first send needed recovery. The return took roughly 270 s. After compression, the next two payments took about 200 s out and 240 s back. These are estimates. |
| Dec 21 | [18 Signet peer payments](#the-18-timed-transfers) | From offer to verification by both stations. The A → B and B → A medians were 107 s and 115 s on Long Fast, then 39 s and 25 s on Medium Fast. |
| Dec 21 | [Signet follow-ups on Medium Fast](#payments-during-renewal-testing) | Same timer. During renewal testing, A → B took 26 s and 22 s. B → A took 67 s and 61 s. A [later pair](signet-check.csv) took 24 s out and 22 s back. |
| Dec 21 | [Mainnet setup and first payment](#mainnet-wallet-initialization-over-two-radios) | A created a wallet and checked the network 98.4 s after pairing. It received and returned 21 sats, recovering from a USB disconnect. |
| Dec 21 | [Mainnet on Medium Fast](#medium-fast-mainnet-baseline) | A 52-sat receive took 458 s from inbox check to credit. A separate 21-sat send took 362 s from approval to local debit. |
| Dec 21 | [Mainnet on Short Turbo](#short-turbo-on-mainnet) | Four sends took 24.5, 15.6, 15.4 and 6.1 s to local debit. Four receives took 51 and 19 s from inbox check, then ≈20 and ≈6 s from radio alert to credit. |
| Dec 22 | [Signet Ark and Lightning](README.md#short-turbo-on-signet) | One 500-sat payment each way using Ark and another using Lightning. The payment chart shows the full wait and the portion after the alert. |
| Dec 23 | [Synthetic mailbox test](short-turbo-2026-12-23.md) | A requested and reconstructed generated data. The three runs with shared data took 2.21, 2.29 and 2.39 seconds. No wallet or Internet call was involved. |
| Dec 30 | [Signet with separate Tor streams](README.md#signet-with-separate-tor-streams) | 26.38 s from faucet request to verified credit, including a manual check. A separate return took 6.17 s from confirmation to local debit. |

### Short Turbo on Mainnet

**December 21 · Four sends and four separate receives.** Station A reached Ark through B and Tor using 219-byte frames and zero relay hops. Each group below uses one timer.

[![Sends grouped by confirmation to local debit. Receives grouped separately by inbox check or radio alert to verified credit.](short-turbo-mainnet.svg)](short-turbo-mainnet.svg)

- **Sending.** The four sends took 24.5, 15.6, 15.4 and 6.1 seconds from confirmation until A recorded the debit. The recipient confirmed the final payment separately.
- **Receiving by inbox check.** A took 51 and 19 seconds to verify credit after starting a check. In the second trial, A began checking 327 seconds after creating the address. We don’t know when the sender paid.
- **Receiving by radio alert.** A took about 20 and 6 seconds to verify credit after the gateway alerted it. The timer excludes the wait for the alert.

**Why compare 20 seconds with 6 seconds?** Both timers started at the radio alert. The 19-second run started at the inbox check, so the one-second difference between 19 and 20 tells us little about the effect of alerts.

**What changed between the two alerts.** Both stations already held part of the payment proof for the second receive. The encoded reply fell from 15,444 bytes in the prior trial to 1,610 bytes for a 55,934-byte original. B's acknowledgement window also changed from 16 to 12. There were no new retries on the final pair of transfers. The proof and settings changed together, so this test cannot isolate the effect of the window. [Measurements](short-turbo-mainnet.csv)

Two later Mainnet checks took 9.30 and 5.01 seconds from mailbox read to registration. Those timers stopped before credit verification, so they are [recorded separately](../../CHANGELOG.md#receive-measurements).

## Medium Fast Mainnet baseline

**Mainnet large-proof baseline.** A 52-sat external receive took **458 seconds** from the start of a successful manual inbox check to wallet credit. The first Ark reply carried **138,356 → 39,525 bytes** after radio encoding, an estimated **721 → 207 data fragments** before acknowledgements and retries. Nine radio retries occurred. This is a larger wallet reply than the smaller Signet transfers, so the times do not isolate a network effect. [Mainnet timing](mainnet-timing.csv) · [Proof chart](mainnet-proofs.svg)

**Mainnet send on the updated build.** A's 21-sat send reached a successful local wallet debit in **362 seconds**, with two radio retries and no new reconnects. The recipient confirms credit separately. The first registration still took **34,684 radio bytes**; later changed proof and delivery messages reused session history. [Mainnet timing chart](mainnet-timing.svg) · [Radio bytes by call](mainnet-send.svg)

## Short Turbo radio tests

**Meshtastic 2.8.3 Alpha radio trial.** With the same two bench radios and synthetic payloads, a 34.7 KB verified call took **227 seconds** on 2.8.3 versus **267 seconds** on 2.7.26, with zero versus two retries. The smaller 10 KB calls also completed on both versions. This is one matched series, not a payment benchmark or a proven typical speedup. The trial used ordinary PKI mode; transparent mode and automatic LNA control were not used. Neither radio has the switchable LNA needed for the [new AUTO feature](https://github.com/meshtastic/firmware/releases/tag/v2.8.3.65961e2). [Data](firmware-radio.csv) · [Upgrade notes](../../CHANGELOG.md#upgrade-notes)

[![Three matched synthetic radio calls on Meshtastic 2.7.26 and 2.8.3 Alpha. The 34.7 KB call took 267 and 227 seconds respectively.](firmware-radio.svg)](firmware-radio.svg)

**Short Turbo speed baseline.** On the same alpha firmware and two bench radios, switching both from Medium Fast to Short Turbo reduced one verified 34.7 KB synthetic call from **227.27 to 44.64 seconds** with zero retries on both. Two 10 KB calls fell from **58.28 and 63.36 seconds** to **10.12 and 9.49 seconds**. Packet counts stayed the same. In a separate two-direction check, A → B verified a 34.7 KB request in **37.67 seconds** and B → A verified a 39.5 KB reply in **51.29 seconds**, both with zero retries. These are close-range synthetic calls, not Mainnet payment timings or range results. [Chart](preset-radio.svg) · [Preset data](preset-radio.csv) · [Two-direction data](preset-bidir.csv)

[![Three synthetic radio calls on Meshtastic 2.8.3 Alpha. Short Turbo reduced the 34.7 KB call from 227.27 to 44.64 seconds on a close-range lab pair.](preset-radio.svg)](preset-radio.svg)

**Short Turbo with the station reconnect handler.** After fixing compact packet routing and lost ACK recovery, we tested both stations over two 2.8.3 Alpha radios with 219-byte frames, eight-byte slim headers and zero hops. Each row covers two synthetic calls after pairing. The other side of each call carried 32 bytes. Both ends verified every byte, and no session reconnected.

[![Short Turbo windows 16, 12 and 8. Window 16 gave the fastest request and window 8 had no retries.](short-turbo-managed.svg)](short-turbo-managed.svg)

Window 16 had the fastest outbound call. Window 8 was the only setting with zero retries in this sweep. Each width had one trial, and timing excludes wallet operations. [Packet counts and pairing times](short-turbo-managed.csv) · [Failed frame probes](phase1-frame-probes.csv)

**Earlier Phase 1 sweep.** The chart below used the underlying link directly, bypassing the station reconnect handler. At 208 bytes and window 4 the calls took 37.67 and 51.29 seconds. With 216 bytes, slim headers and window 12 they took 29.89 and 47.05 seconds. [Earlier measurements](phase1-radio.csv)

[![Verified synthetic proof-sized transfers over two Meshtastic 2.8.3 Alpha radios, comparing 208-byte window 4 with slim-header 216-byte windows 8, 12 and 16 and a 219-byte window 12.](phase1-radio.svg)](phase1-radio.svg)

## Long Fast and Medium Fast peer trials

**Earlier Signet check.** On two physical radios using Medium Fast, an 11-sat payment from the off-grid wallet to the gateway verified in **24 seconds**. The return took **22 seconds**. Both balances reconciled with zero radio retries. [See the Medium Fast chart](#compression-on-the-bench) · [Timing and renewal checks](#signet-payments-after-the-compression-update)

**The first Long Fast return took about 4½ minutes.** Later, the median for that same B → A direction was 115 seconds on Long Fast and 25 seconds on Medium Fast. These runs span changes to the software, payloads and radio preset.

[![The first Long Fast return took about 270 seconds. An early pair took about 200 seconds from A to B and 240 seconds back. Later Medium Fast medians were 39 and 25 seconds respectively.](peer-history.svg)](peer-history.svg)

The early times are estimates from bench notes. The first A → B send needed recovery, so it has no timing bar. [Early observations](early-payments.csv) · [How the measurements differ](#early-gateway-timings)

### The 18 timed transfers

**In the original sample, all 14 Medium Fast payments verified in under a minute.** With two radios close together on a bench, the median was **37 seconds** on Medium Fast and **112.5 seconds** across four Long Fast payments. Two returns in the [later renewal trials](#payments-during-renewal-testing) took longer than a minute.

The first two Long Fast runs used a two-packet window and separate acknowledgements. The other two Long Fast runs and all 14 Medium Fast runs used a four-packet window with combined acknowledgements enabled. Output history and retries also varied, so the comparison cannot isolate the effect of the preset.

[![Offer to verification times for all 18 Signet transfers. The four Long Fast runs took 99 to 120 seconds. The 14 Medium Fast runs took 16 to 55 seconds.](payments.svg)](payments.svg)

Each bar starts when the sender creates an offer on an already paired link. It ends when both stations have verified the transfer. The dashboard timer starts later, at submission to Bark. [All 18 measurements and retries](payments.csv) · [Timing method](#payment-timing-over-two-radios)

**Pairing took 30 transmissions with zero retries.** With a four-packet window, A paired in 27.0 seconds and B in 25.3 seconds. [Compare the two pairing sessions](#pairing-with-wider-windows).

**Funded Signet tests.** Across two physical radios, a mesh-only wallet collected incoming funds, verified an outgoing Ark debit and completed an approved delegated renewal. Bark found spendable replacements with an earliest expiry **108 blocks later**. [Read the Signet observations and timing limits](#funded-signet-tests).

### Payments during renewal testing

**Mesh-only Station A automatically renewed nine Signet outputs through B.** The earliest expiry moved **135 blocks later**. A verified the replacements after about 13½ minutes, including the wait between status checks.

[![Four more Medium Fast payments. A to B took 26 and 22 seconds. B to A took 67 and 61 seconds.](renewal-payments.svg)](renewal-payments.svg)

Both stations verified all four 11-sat transfers and their balances reconciled. Neither radio retried a packet during the payment windows. Both returns missed the one-minute target. A separate recovery mailbox update failed during the 61-second return. [Four measurements](renewal-payments.csv) · [Renewal results and recovery caveat](#automatic-renewal-over-two-radios)

### Compression on the bench

[![Two Signet payments verified in 24 and 22 seconds. In a separate test with four synthetic messages, compact encoding cut the mailbox reply from 49 to 6 data packets.](radio-bench.svg)](radio-bench.svg)

[Signet payment data](signet-check.csv) · [Radio comparison data](radio-comparison.csv)

**Four messages in one mailbox reply.** Two physical Meshtastic radios exchanged the same synthetic batch twice. With matching history, compact encoding cut the reply from **49 data packets to 6**. Station A verified every byte in **9.77 seconds**, down from **73.38 seconds**. These times cover one mailbox read. [See the radio measurements](#compact-replies-over-two-radios).

Savings depend on what the stations already know. In the [offline comparison of four batch sizes](#compact-mailbox-replies), a single receipt shrank from 335 to 285 bytes and still took two packets.

**[ArkFaucet](https://arkfaucet.com/) to A.** In a separate test on physical radios, A verified a 500-sat Signet credit in **33 seconds**. Its registration fit in 34 bytes. This run used the earlier software, before the new compression tests. [Timing and renewal checks](#arkfaucet-to-station-a).

**Protocol v3 comparison.** We sent the same synthetic messages through two physical radios using both encodings in one encrypted session. The receiver reconstructed every byte.

| Message on the radio | v2 → v3 payload | Data packets | Fewer packets |
| --- | ---: | ---: | ---: |
| Round status reply after the gateway lost its cached copy | 3,072 → 300 B | 17 → 2 | **88%** |
| Registration request with a received output and previously registered change | 772 → 36 B | 5 → 1 | **80%** |

These counts cover one direction of each exchange. The status sample used repeating bytes. Savings vary with the data and the session history. [All five exchanges](#two-radio-compression-comparison) include elapsed time, acknowledgements and retries. No funds moved during this comparison.
