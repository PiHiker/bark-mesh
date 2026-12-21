# BarkMesh changelog

[December 21](#december-21-2026) · [December 20](#december-20-2026) · [Upgrade notes](#upgrade-notes) · [Lab results](#lab-results) · [Implementation notes](#implementation-notes)

Unreleased development milestones, newest first. Dates mark when changes landed or tests were recorded. The v2 and v3 labels refer to the radio protocol.

**Upgrading an existing pair?** Finish pending operations and [update both stations together](#upgrade-notes). Older gateways cannot answer the new bundled chain query.

## December 21, 2026

### Afternoon

- **Signet payments.** After the compression update, two [11-sat transfers](#signet-payments-after-the-compression-update) verified in **24 seconds out and 22 seconds back**. Both balances reconciled with zero retries.
- **Radio measurements.** A [four-message mailbox reply](#compact-replies-over-two-radios) took **6 data packets instead of 49** on two physical radios. A separate registration request went from two packets to one. Both comparisons used synthetic data.
- **Gateway diagram.** The [off-grid cabin](docs/gateway-route.svg) shows where Station A signs locally and how Station B provides Internet access.
- **Faucet receipt.** [Station A received 500 Signet sats in 33 seconds](#arkfaucet-to-station-a) through two physical radios. The existing build registered the output in 34 bytes. A later check found all five current outputs in one scheduled round.
- **Mailbox compression.** Added [compact replies for one to four payments](#compact-mailbox-replies). In a synthetic four-payment batch with matching history, the real hybrid TLS helper sent **6 reply packets instead of 49** over simulated radios.
- **DEFLATE.** Splitting blocks around repeated data saved [745 packets across 10,560 synthetic messages](#checking-packet-boundaries). The encoder keeps the original stream on a packet-count tie.
- **Lost replies.** A retry of a fragment with a combined acknowledgement now carries the same acknowledgement. Simulated losses of both single-packet and grouped replies recovered without repeating the application request.
- **Renewal recovery.** A new receipt can restart planning after an automatic rejection. After an operator clears an uncertain automatic request, A first checks that every original input was spent. Manual requests retain their existing approval rules.
- **Tests and charts.** Gateway tests use independent loopback ports. The full suite checks generated chart files without rewriting them. The timing charts show observed retry counts, the one-minute target and the recovery error during the 61-second return.
- **Automatic renewal over the mesh.** Station A [renewed nine Signet outputs through two physical radios](#automatic-renewal-over-two-radios). The earliest expiry advanced **135 blocks**. Automatic renewal remains opt-in for Signet Gateway mode.
- **Small receipts.** Let Bark group small outputs with larger ones for future rounds. The dashboards show partial coverage and the earliest expiry. An unchanged partial schedule triggers status checks without a duplicate submission. After another pair of payments, Bark confirmed a future round covering **all four current outputs**.
- **Four more payments.** Both stations verified each transfer. A → B took **26 and 22 seconds**. B → A took **67 and 61 seconds**. The [new chart](docs/results/renewal-payments.svg) keeps these results separate from the original 18.

### Morning

- **Automatic renewal.** Added [opt-in scheduling for mesh-only Signet wallets](README.md#automatic-renewal-on-signet). Station A asks Bark for a future delegated round, checks existing schedules before submitting and reconciles spent inputs after payments. The dashboard separates the scheduled block from verified replacement expiry.
- **Payment and reconnect tests.** Repeated [two simulated transfers and a lost-reply renewal](#scheduled-renewal-tests) three times at each frame size. Both directions verified in every run. The lost-reply test observed one submission per run.
- **Project guides.** Added [shared AI assistant instructions](AGENTS.md), a [contributor test matrix](CONTRIBUTING.md#choose-a-check), [private reporting guidance](SECURITY.md) and GitHub templates.
- **Getting started.** Added [a simulated payment walkthrough](docs/setup.md), `make check` for the Python demo tests and preview commands for both wallet modes.
- **Payment timing.** Published [charts and source data](#payment-timing-over-two-radios) for 18 verified Signet payments. Median offer-to-verification time was **37 seconds** on Medium Fast (14 payments) and **112.5 seconds** on Long Fast (4 payments). All 14 Medium Fast transfers finished within a minute on the bench. The [early Long Fast estimates](#early-gateway-timings) are separate.
- **Pairing.** Extended the four-packet window to the rest of the handshake after the first fragment. [Two radios paired](#pairing-with-wider-windows) in **30 transmissions** with zero retries. A took 27.0 seconds and B took 25.3 seconds.
- **Compression.** Tried a second DEFLATE setting for messages near a packet boundary. It [saved one packet in 288 of 6,720 synthetic cases](#checking-packet-boundaries). No case grew by a packet.
- **Mailbox replies.** Reused recent registrations within a paired session. Four [measured replies](#payment-timing-over-two-radios) shrank by **89.3% to 91.7%** compared with ordinary compression. The savings apply to the reply alone.
- **Radio traffic.** Added [optional combined acknowledgements](#combined-acknowledgements). A reply can carry the final receipt. A separate receipt still goes out if the peer has nothing to send.
- **Protocol v3.** Added negotiation with v2 fallback. In a [two-radio comparison using synthetic messages](#two-radio-compression-comparison), a repetitive status reply fell from **17 to 2** data packets and a registration fell from **5 to 1**.
- **Payment recovery.** Bound each peer debit to an unused destination. [Failed or canceled debits](#payment-verification-and-recovery) release their reservation after verification. An uncertain payment stays visible for review.

### Overnight

- **Smaller registrations.** [One-byte output selectors](#pairing-and-packet-efficiency) fit all 192 test permutations in one packet. Added the matched 208-byte frame option. The default remains 200 bytes.
- **Dashboard.** Added [read-only station reports](#radio-traffic-and-dashboard) with `./bm status`, displayed the relay direction and elapsed time, and limited the monitor to 25 recent log entries.
- **Chain and round checks.** [Bundled fresh chain reads](#compression-progress) and sent only changes to repeated round replies when that saved a packet. The gateway still checks upstream on each poll.

## December 20, 2026

### Late evening

- **Delegated renewal.** A [funded Signet run](#funded-signet-tests) confirmed spendable replacements with the earliest expiry **108 blocks later**. Idle balance and renewal checks now wait five minutes after completion.
- **External payments.** Added [Signet sends and mailbox collection](#external-signet-transfers) for wallets outside the radio pair. A reviews the destination and signs locally. B relays the request.
- **Fewer transmissions.** Added [grouped acknowledgements](#fewer-packets-on-an-established-link), selective retries and a smaller commitment for related registrations. A simulated 15-packet reply went from 30 transmissions to 19 with a window of four.
- **Requests.** A can [request payment over the mesh](#request-and-collect-over-the-mesh), disconnect and collect the receipt later. B can approve while A is away. Replaying the request produced one debit in the reconnect test.

### Evening

- **Renewal controls.** Added [approval, expiry and funding checks](#gateway-and-wallet-renewal). A lost reply triggers a lookup of the existing round. Spending pauses while the outcome is uncertain.
- **Network controls.** Required [mutually authenticated hybrid TLS](#transport-and-network-controls) in both modes, made Tor the default upstream route and separated Signet and Mainnet storage. Mainnet tests used simulated wallets.
- **First gateway transfers.** A reached Ark through B with only a radio connection. A sync recovered the interrupted first send. The [Long Fast return took about 270 seconds](#early-gateway-timings). After early compression and automatic recovery, the next pair took about 200 seconds out and 240 seconds back.

### Initial Signet demo

Paired two Bark wallets for encrypted chat, direct sends, approved requests and time-limited gift pickup. Added a read-only monitor, a browser dashboard and a [hardware-free preview](README.md#try-the-preview). The stations reconcile payment receipts against their own wallet histories.

## Upgrade notes

For compact mailbox replies, rebuild the TLS helper and update the application on both stations. The updated helper negotiates `barkmesh/3c` or `barkmesh/3cp` with combined acknowledgements. An earlier helper can still negotiate the existing mailbox format. In simulated pairings at both frame sizes, the new offer added 25 bytes and no handshake packets.

1. Finish or reconcile pending actions. Preserve wallet data, journals and paired identities. Provision a new pair only for a fresh network or a planned rotation.
2. Rebuild the TLS helper and update both stations. Confirm the network and upstream route with `./bm network`. Use matching frame sizes. Start with the default 200-byte profile and a window of one.
3. Run `./bm doctor` before startup and `./bm verify` after pairing. Check the negotiated protocol in the dashboard route. Use `./bm a probe` to time a radio round trip without contacting Ark. See the [setup guide](README.md#run-the-gateway).

## Lab results

[Payment times](#payment-timing-over-two-radios) · [Pairing](#pairing-with-wider-windows) · [Automatic renewal](#automatic-renewal-over-two-radios) · [Funded Signet tests](#funded-signet-tests) · [Radio comparison](#two-radio-compression-comparison) · [Compression measurements](#compression-progress) · [Reproduce the results](#reproduce-the-results)

### Early gateway timings

The first 11-sat Signet send from A to B timed out during registration. A later sync completed the original payment. The interruption prevents a useful end-to-end timing. The return from B to A took roughly 270 seconds.

With early compression and automatic recovery, the next Long Fast pair took about **200 seconds A → B** and **240 seconds B → A**, from the offer until both station reports updated. Both completed without manual intervention.

[![Approximate early Long Fast timings followed by medians of the later measured transfers, grouped by radio preset and direction.](docs/results/evolution.svg)](docs/results/evolution.svg)

The [early estimates](docs/results/early-payments.csv) are excluded from the 18 timed transfers below. Later medians use the time from offer creation to the later of verified debit and credit. Long Fast has two timed transfers each way. Medium Fast has seven each way. The chart shows the fastest individual runs separately. Different histories, retries, software and radio presets prevent attributing the entire change to compression.

### Payment timing over two radios

The radios were close together on a bench. Runs 1–2 used Long Fast with a window of two and separate acknowledgements. Runs 3–4 used Long Fast and runs 5–18 used Medium Fast, all with a window of four and combined acknowledgements enabled. The two slowest Medium Fast runs each took 55 seconds. They recorded two and three retries across both radios. Field performance remains unmeasured.

**The last four Signet peer payments in the original 18 verified in 19 to 55 seconds.** Each sent 11 test sats over the same Medium Fast link. A was mesh-only and B provided the gateway. Both used 208-byte frames, a window of four and combined acknowledgements. Neither reconnected.

[![All 18 Signet payment times in trial order. Four Long Fast payments took a median of 112.5 seconds and 14 Medium Fast payments took a median of 37 seconds.](docs/results/payments.svg)](docs/results/payments.svg)

| Transfer | Offer to verification | Submission to verification | Retries across both radios |
| --- | ---: | ---: | ---: |
| A → B, first | 45 s | 43 s | 0 |
| B → A, first | 25 s | 22 s | 0 |
| A → B, repeat | 55 s | 52 s | 3 |
| B → A, repeat | 19 s | 17 s | 0 |

Median time from offer creation was 35 seconds, up from 21.5 seconds in the previous four tests. All 14 Medium Fast payments in this sample verified within a minute, with a median of 37 seconds. The first registration on the repeat A → B transfer fit in 34 bytes. Its observation window also included three radio retries. Background traffic can contribute to those counts.

[![Four mailbox replies shrank by 89.3 to 91.7 percent with shared registration history.](docs/results/mailbox.svg)](docs/results/mailbox.svg)

| Return to A | Original reply | Ordinary encoding | Sent with shared history | Reply bytes saved | Estimated data packets |
| --- | ---: | ---: | ---: | ---: | ---: |
| First | 5,955 B | 4,920 B | 443 B | 91.0% | 26 → 3 |
| Repeat | 6,519 B | 5,378 B | 449 B | 91.7% | 29 → 3 |
| Previous session, first | 4,827 B | 4,004 B | 427 B | 89.3% | 22 → 3 |
| Previous session, repeat | 5,391 B | 4,462 B | 438 B | 90.2% | 24 → 3 |

The savings column uses the ordinary compressed size as its baseline. For example, sending 443 bytes instead of 4,920 saved 91.0%. B computed both encodings for each actual reply and transmitted only the smaller one. A verified the full reconstructed bytes. The eight-byte hint grew the request from 153 to 161 bytes, still one packet. Packet counts assume 208-byte frames and one unpadded TLS record. They cover only the mailbox reply and omit acknowledgements, retries and other payment steps. These figures measure the total benefit of shared history. The live counters cannot isolate the additional DEFLATE setting. Payments without shared history may see no reduction.

#### Reproduce the charts

The charts use [early estimates](docs/results/early-payments.csv), [payment timings](docs/results/payments.csv), [payments during renewal testing](docs/results/renewal-payments.csv), [mailbox sizes](docs/results/mailbox.csv) and [pairing observations](docs/results/pairing.csv). Run numbers refer to payment order across sessions. In the payment CSVs, `ack_window` is the maximum group after pairing and `combined_acks` records whether a reply can carry an acknowledgement. Retry counts cover both radios during each observation window.

Run the [chart generator](docs/results/charts.py) from the repository root with Python 3. It uses only the standard library and works offline.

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

[![Hybrid TLS pairing on Medium Fast. Station A improved from 34 to 27 seconds and B from 32.5 to 25.3 seconds.](docs/results/pairing.svg)](docs/results/pairing.svg)

### Automatic renewal over two radios

**Next available round.** With nine blocks left before the earliest expiry, mesh-only Station A automatically requested a delegated Signet renewal over Meshtastic. The gateway accepted one submission. A checked the round, matched the successful refresh in wallet history and verified spendable replacements for all nine inputs. The earliest expiry advanced **135 blocks**. About **13½ minutes** elapsed from the initial check through verification, including two waits between checks. This was a separate run from the [manually approved renewal](#funded-signet-tests).

**Payments and change.** We sent 11 Signet sats in each direction twice on the bench. Both sessions used Medium Fast, 208-byte frames, a four-packet window and combined acknowledgements. All four transfers reconciled on both stations with zero observed retries. Both returns exceeded the one-minute target, measured from the offer to the later of debit and credit verification. The [four rows](docs/results/renewal-payments.csv) also show the shorter times measured from submission.

[![The first pair verified in 26 and 67 seconds. The second pair verified in 22 and 61 seconds.](docs/results/renewal-payments.svg)](docs/results/renewal-payments.svg)

**Future rounds.** After the first pair, only three of four outputs had a scheduled round. The smaller remainder could not form a refresh by itself. Naming every input in advance limited how [Bark grouped the outputs](https://gitlab.com/ark-bitcoin/bark/-/blob/bark-0.9.3/bark/src/refresh/planner.rs#L426-430). BarkMesh now lets Bark select small companion inputs and checks coverage against the entire spendable set. After the update A recognized the partial schedule without repeating the request. The second pair changed the spendable set again.

A detected that change automatically. A separate check of Bark's records matched **all four current outputs** to one future round, including the smaller receipt. The round was scheduled **24 blocks before the earliest expiry**. Execution of that future round remains unverified.

**Recovery caveat.** During the 61-second return, about 32 seconds elapsed between A starting a recovery mailbox update and B reporting an error. The payment verified. [Bark stores the output separately](https://gitlab.com/ark-bitcoin/bark/-/blob/bark-0.9.3/bark/src/vtxo/mod.rs#L322-342) and [can retry recovery registration during a full sync](https://gitlab.com/ark-bitcoin/bark/-/blob/bark-0.9.3/bark/src/lib.rs#L2942-2980). This test did not confirm a later recovery upload or a restore from seed.

### Scheduled renewal tests

These offline tests use the Go hybrid TLS helper, simulated radios and wallet and Ark fixtures. Six repetitions covered 200-byte and 208-byte frames with a four-packet acknowledgement window.

- A scheduled a future renewal, paid 11 simulated sats to B and reconnected. B paid 7 back. Both wallets verified each transfer. A reconciled its spent input and scheduled the changed funds.
- In a separate test, A lost the scheduling reply. After reconnecting it recovered the target block from Bark, waited for a confirmed funding transaction and verified the new expiry. Each run made exactly one submission.
- The offline suite also checks expired inputs, unresolved payments, wallet startup, partial schedules, restart recovery and Mainnet exclusion. The funded test below predates automatic scheduling.

After [setting up the tests](README.md#tests), run the two relay scenarios from the project root.

```sh
export PYTHONPATH=app:output/relay-libs:test
for size in 200 208; do
  BM_FRAME_BYTES=$size python3 -m unittest \
    test_gateway.RelayTest.test_pay_both_ways_while_scheduled_then_reconcile_change_over_radio \
    test_gateway.RelayTest.test_scheduled_refresh_recovers_lost_submission_through_new_tls_session
done
```

### Funded Signet tests

In separate tests before the v3 comparison, a mesh-only Bark wallet used two physical radios and an Internet-connected gateway. The wallet signed locally. These tests used Signet funds. Mainnet coverage remains simulated.

| Operation | Observed result | What the measurement covers |
| --- | --- | --- |
| Receive from a faucet | 269 s, 145 s and 92 s | Request to verified credit in three separate runs. The first also processed previous renewal work. |
| Receive with indexed registration | 119 s | First observed waiting state to verified credit. The 2,261-byte registration took 36 bytes in one data packet. |
| Pay an external Ark address | 85 s | Approval to verified sender debit. Recipient pickup was outside the test. |
| Delegated renewal | Earliest expiry advanced 108 blocks | Bark verified spendable replacement outputs after an approved round. |

The builds, starting states and radio conditions differed. In the 92-second receive, the mailbox reply took nine data packets and the 2,586-byte registration fit in one at 110 bytes. In the indexed run the mailbox reply took ten. A one-packet registration is only one step of receiving a payment.

### ArkFaucet to Station A

**One 500-sat Signet receipt took 33 seconds** from the faucet request to the matching credit in A's history. A's balance increased by 500 sats. The faucet confirmed the request after 7.9 seconds. The paired bench radios used Medium Fast, 208-byte frames, a four-packet window and combined acknowledgements. The observation window included two retries and no reconnects.

B reached the faucet over the configured Tor route. A checked the mailbox through B over Meshtastic. The 836-byte reply took 727 bytes. A referenced the received output to reduce its 834-byte registration to **34 bytes**. The recovery update for this payment succeeded. That result does not confirm recovery of the earlier failed update.

After the receipt, Bark reported all five spendable inputs in a future round 24 blocks before the earliest expiry. Execution remains unverified. This run used the existing single-payment mailbox format and predates the following compression changes.

### Signet payments after the compression update

Station A had only a radio link. Station B relayed requests over Tor. The two bench radios paired using hybrid TLS on Medium Fast with 208-byte frames, a four-packet window and combined acknowledgements. Pairing took 30 transmissions and finished before the first offer.

| Direction | Amount | From offer | From submission to Bark | Radio retries |
| --- | ---: | ---: | ---: | ---: |
| A → B | 11 Signet sats | 24 s | 21 s | 0 |
| B → A | 11 Signet sats | 22 s | 19 s | 0 |

Both clocks stop when the later of the debit and credit verifies. After each payment both balances matched the expected change with no pending debits. Neither station reconnected. These are two observations on a short link. The payment histories differed from earlier runs, so the timing change cannot be attributed to compression alone.

For the return, B compared **1,744 bytes** with ordinary compression against **350 bytes** using shared history. A verified the full 1,997-byte mailbox reply. The 1,995-byte registration request fit in **34 bytes** and the recovery update succeeded. The counters measure the benefit of shared history across both encoders. The [separate radio comparison](#compact-replies-over-two-radios) isolates the new format.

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

After [setting up the tests](README.md#tests), run the comparison from the repository root.

```sh
PYTHONPATH=app:output/relay-libs:test python3 test/measure.py --output-sweep
```

### Compression progress

With the default settings, one fewer fragment saves one radio transmission and one acknowledgement in a loss-free exchange. The packet budget is 200 bytes. After 16 bytes of fragmentation metadata, 9 bytes of application framing and 22 bytes for an unpadded TLS record, **153 payload bytes fit in one data packet**.

The [offline benchmark](test/measure.py) covers 26 synthetic examples at the default 200-byte frame size. Together they went from **42,466 to 9,606 payload bytes** and from **252 to 67 minimum data fragments**. Each example counts once. The examples use different baselines and include alternative replies to the same query, so these totals describe the fixture set only.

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

After [installing the test dependencies and building the TLS helper](README.md#tests), run the following from the project directory. `test/measure.py` prints the size table. The 11 focused tests then exercise the codecs and a simulated radio link. The physical timings above require actual radios and will vary.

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

## Implementation notes

### Protocol v3

- The peers negotiate v3 during the mandatory hybrid TLS handshake. A previous helper can still negotiate v2. The new offer added 11 bytes and no handshake packets across all four helper combinations with both supported frame sizes.
- **Round status.** Every poll still reaches Ark. If the gateway loses the previous reply, it can use a fresh raw DEFLATE stream for a conditional poll. A changed reply can also use the prior bytes from this session as a dictionary. A random control stayed uncompressed.
- **Output registration.** One-byte selectors can combine previously received outputs and registered change. The receiver reconstructs the ordered list and checks its full SHA-256 digest. It rejects missing, stale or conflicting references.
- **Other Ark replies.** Selected output lookups, cosigning replies and forfeit nonces can use a fresh, bounded stream per response. The encoder keeps the original bytes if compression saves no data packets. The shared-history lookup fixture fell from 39 to 19 fragments.
- **Busy links.** A station with 32 queued events can pause new chats and offers while allowing payment notices and wallet replies through. In simulation, a payment notice and a wallet reply both arrived while 32 chats were waiting.

### Mailbox compression and registration boundaries

- The TLS handshake negotiates mailbox support with `barkmesh/3m` or `barkmesh/3mp`. Both peers keep at most four successful registrations per session. A includes a hint only when it fits in the existing request packets. Different histories use the ordinary reply on the same Ark call.
- For a single payment, B compares the best ordinary reply against a DEFLATE stream using a recent registration as a dictionary. A checks the full source and reply hashes, including the reconstructed checkpoint and pagination flag. Mixed batches stay literal. Reconnecting clears the history.
- On a simulated 208-byte link, shared output history reduced a 2,953-byte ordinary reply to 733 bytes, **16 data packets to 4**. Mismatched histories kept all 16. Each read reached the simulated Ark service once.
- Registration encoding now counts the compact metadata that will actually travel. In a sweep of 768 synthetic payloads per frame size, 52 cases saved a packet at 200 bytes and 45 saved one at 208 bytes. No case added a packet. For example, a 191-byte registration became 159 bytes and fit one 208-byte frame.

### Combined acknowledgements

- Set `BM_PIGGYBACK=1` on both stations to try combining the final acknowledgement with the next data packet. The TLS helpers negotiate `barkmesh/3mp` when both support mailbox compression, or `barkmesh/3p` for combined acknowledgements alone. Peers without either capability keep regular acknowledgements.
- A short final fragment can wait up to 0.8 seconds for a response. Partial windows and full-size fragments still receive their normal acknowledgements. If there is no reply, the station sends a separate receipt.
- A combined packet carries two absolute 16-bit sequence numbers in the existing header. The sender switches back to the ordinary 32-bit representation when the numbers no longer fit. No payload bytes are removed from the TLS stream.
- A simulated exchange of three requests and three replies used one separate acknowledgement instead of six. Tests cover a response that starts before the local socket write returns, unequal peer capabilities, a lost reply followed by a duplicate, an idle link and the sequence boundary.

### Pairing and packet efficiency

- On two physical radios, enabling the 208-byte profile with a window of two reduced the largest pairing group from 11 data packets to 10. Station A paired in 95.3 seconds after taking 135.5 seconds in the previous run. The new run had one retry at each end. Radio conditions vary.
- On a simulated link, 200-byte frames with individual pairing acknowledgements used 23 data packets and 23 acknowledgements. With `BM_FRAME_BYTES=208` and `BM_ACK_WINDOW=2`, the same handshake needed 22 data packets and 13 acknowledgements. The largest group fell from 11 data packets to 10. Twenty trials in each profile with a deliberate drop and duplication at each end measured 48 and 37 transmissions respectively. Both station configurations must match.
- One-byte selectors for previously received outputs made all 192 synthetic permutations fit one packet, up from 168. The test covers every ordering of two, three or four distinct outputs at six sizes. Both ends verified the original bytes.
- Both peers must run the new encoding. A queued registration chooses its reference only after earlier calls finish. In a concurrent mailbox test that shrank an 837-byte registration to 34 bytes. Two concurrent copies of the same registration made one upstream call.
- B can reuse the HTTPS connection for successive public chain reads within a single radio request. The connection closes after the request. A stale connection can trigger one retry of a read-only GET. No payment is resubmitted.
- Confirmed funding replies can carry a fresh tip and block ID. A checks the values even on a repeated lookup. This saves two radio round trips when the bundle fits. Large replies retain separate checks.

### Radio traffic and dashboard

- A reconnect now counts distinct partial fragments and new acknowledgements as progress. A delayed first fragment followed by a lost second fragment recovered in the original handshake in twelve consecutive simulations. Duplicate packets cannot extend the stall deadline.
- A manual `probe` reports elapsed time in the activity log for a verified response within 60 seconds. It adds no background polling.
- The monitor shows the gateway and Tor in the payment route, announces pending sends before Bark responds and keeps the newest 25 log entries. Local wallet startup retries share one notice. Persistent failures still surface.
- Expand the route for per-session radio counts, signal and retries. The progress bar shows the elapsed time of the current operation. Reading these reports adds no radio traffic.
- `./bm status` reads the most recent station reports without contacting the wallets. It labels stale reports and separates their timestamps from the radio measurements. Oversized uncompressed RPCs return a size error before using the radio.
- The transport groups complete TLS records already in the local queue. It never waits for more bytes to fill a packet. Verified application events survive a radio reconnect within the station process.
- Idle mesh balance and renewal checks now wait five minutes from completion. Chat and probes no longer force balance reads. Spend checks still use live balances.
- The dashboard separates funds in a round from spendable sats and lists external Ark receipts without exposing addresses. Confirmed failed or canceled external debits stop blocking spending when their destination, amount and movement ID match.

### Payment verification and recovery

- A new peer payment checks for an unused destination. The station stores that check and the debit reservation in one journal transaction. An earlier external payment cannot verify a new peer request. A timeout without evidence stays unresolved.
- An exact failed or canceled peer debit releases its reservation, including after restart or the last recovery attempt. A simulated delegated renewal proceeded after verification. The dashboard keeps unresolved debits visible and counts them across the full journal.
- Signet operators can review an unbound peer payment by full ID after ten minutes. The terminal-only command checks for late settlement and refuses conflicting history. A cleared record stays in the journal, and its destination remains unavailable for another send.
- An operator can review a timed-out Signet send without resubmission. The journal reserves submitted peer payments and retains successful debits when a receipt notice fails. An oversized funding response pauses automatic renewal polling until a manual check.
- Offline preview coverage now includes sending, gift pickup and paying requests on simulated Signet and Mainnet. The gateway fixtures now expose a debit only after submission.

### External Signet transfers

- A mesh-only station can now review and send to a compatible Signet Ark address, generate a fresh address and check its mailbox over the gateway. The operator reviews the full address and amount. Only a matching, unused ticket can submit a send.
- External transfers have a separate journal. A delayed reply pauses new spending until the debit is verified. Earlier payments to the same destination cannot satisfy a new transfer. The monitor omits external addresses and tickets.

### Request and collect over the mesh

- Station A can request sats from Station B without an Internet route. The dashboard shows the approval deadline, amount, network and paying station. Use `PREVIEW_GATEWAY=1` for a clean simulation.
- B can approve a delivered request while A is away. A restart preserves pending receipt notices. Retrying a notice never repeats a payment. A can check a late receipt even after the approval deadline.
- A synthetic 42-sat request crossed the hybrid link in one data packet. After reconnecting, A rejected a mismatched 41-sat credit and accepted the matching receipt. Replaying the request produced one total debit.
- Chat and Monitor show the time from wallet submission to both verified histories. The original start survives a restart. Payment notices are best effort. The receiver can still check its own receipt if the link drops after the notice enters the TLS socket.

### Gateway and wallet renewal

- Station A can request a delegated Ark round through Station B. Bark signs locally. The dashboard shows the earliest expiry and asks the operator to approve the reviewed outputs. A change to the inputs invalidates that approval.
- Gateway mode keeps A in manual sync. BarkMesh checks approved and scheduled renewals. Bark's background refresh scheduler and automatic exit progression are disabled on A.
- The station records the request before submission. If the reply is lost, it checks the existing round after reconnecting. It never automatically resubmits the request.
- **Renewed** requires successful refresh history and spendable replacement outputs with later expiries. An accepted request or a radio acknowledgement is insufficient.
- The gateway relays six additional Bark calls for round timing, submission, status, cosigning and completion. Interactive round streaming is outside this release.
- New outgoing payments pause while a renewal is unresolved. A rejected input set gets a separate result. When a response is uncertain, `refresh --abandon` checks the rounds, original spendable outputs and history before clearing local tracking. It never cancels a server round or resubmits a request.
- The approval dialog shows the remaining review time and waits for the two-second radio action limit before enabling the next action.
- The relay now allows the exact read-only `GET /tx/{txid}` lookup Bark uses for funding confirmations. A checks the transaction ID. A simulated round stayed pending while unconfirmed and completed after confirmation. Expired outputs get no approval ticket, and an already-expired replacement cannot prove renewal.
- A confirmed funding transaction now needs valid block details, a height within the reported tip and a matching block ID at that height. A repeated response goes through the same checks.
- A completed round whose replacements have expired can leave review without being marked renewed. A new payment requires a fresh check for expired spendable outputs. Ambiguous history or a regressing tip keeps spending paused.
- The Mainnet fixtures exercise explicit payment and renewal approval, radio reconnects and replay protection. A synthetic 144-output response above the former raw size limit passed over the encrypted relay. Oversized results produce a distinct warning in renewal status.
- The station remembers oversized lookups that occur between renewal checks. The dashboard explains how to check the original round and what to do if one expired output blocks renewal.

### Transport and network controls

- **Hybrid TLS 1.3 is mandatory in both wallet modes.** Both stations use mutual certificate authentication and X25519MLKEM768 key agreement. Removed the legacy application-message path and the manual NodeInfo announcement command.
- Tor is the default upstream route. The broker sends destination names to an operator-supplied Tor SOCKS5 proxy. Failed proxies never trigger direct access. Operators can explicitly choose a direct Internet connection.
- Signet and Mainnet have separate wallet, journal, report and transport directories. The radio protocol rejects network mismatches. Mainnet spending and renewal require explicit confirmation.
- The dashboard shows a horizontal route on desktop and mobile, a mountain dog logo and a separate network selector. A delayed wallet report retains its last balance with an age label. The offline preview has independent simulated balances for each network.
- A smaller illustrated diagram compares Gateway mode with Mesh mode. The expanded dashboard route shows retry and reconnect counts. Browser requests require a single loopback Host.
- Station B keeps its current session during a replacement handshake. It accepts at most one candidate at a time and switches only after mutual hybrid TLS authentication. It remembers timed-out candidates to ignore repeat fragments. A stalled candidate can delay a genuine reconnect until its slot is free.
- Station A checks both compressed and literal block headers against the requested Bitcoin block ID. It still relies on the gateway for chain tip information.
- `./bm network` names the wallet mode. The setup check distinguishes partial proxy availability from a total outage. Renewal review explains missing history, the wrong state and a disconnected radio separately.
- `./bm doctor` checks configuration, device paths, certificate dates and proxy handshakes. `./bm test` runs the offline checks and all 26 synthetic comparisons. The shared dashboard and broker image omits the radio tooling.
