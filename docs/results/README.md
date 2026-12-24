# Lab results

[Full lab history](history.md) · [What the evidence supports](../evidence.md) · [Rebuild the charts](history.md#reproduce-the-charts)

## From Long Fast to Short Turbo

[Mainnet payments](#short-turbo-on-mainnet) · [Signet payments](#short-turbo-on-signet) · [Radio settings](#short-turbo-radio-tests) · [Mailbox compression](#synthetic-short-turbo-mailbox) · [All 18 peer transfers](#the-18-timed-transfers)

[![December 20–23 timeline. The first Long Fast return took about 270 seconds. Later Short Turbo Mainnet observations took 6.1 seconds to debit and about 6 seconds from wakeup to credit.](evolution.svg)](evolution.svg)

**How to read the timeline.** Early Signet peer tests timed both stations. The external Ark tests stop at Station A's wallet. An incoming timer starts at a check or wakeup, excluding any earlier wait. The final row measures a generated mailbox reply over physical radios. Proof sizes, software, radio settings and timing boundaries changed during the week.

[Early estimates](early-payments.csv) · [Peer medians](payments.csv) · [Renewal trials](renewal-payments.csv) · [Compact replies](signet-check.csv) · [Medium Fast Mainnet](mainnet-timing.csv) · [Short Turbo Mainnet](short-turbo-mainnet.csv) · [Signet Ark and Lightning](signet-2026-12-22.csv) · [Generated replies](short-turbo-2026-12-23.csv)

## Payment trials

### Short Turbo on Mainnet

[![Four Short Turbo Mainnet stages. Sends took 24.5, 15.6, 15.4 and 6.1 seconds. Receives took 51, 19, about 20 and about 6 seconds.](short-turbo-mainnet.svg)](short-turbo-mainnet.svg)

**Four separate sends and four separate receives.** A reached Ark through B and Tor. Each stage used a 219-byte frame and zero relay hops. The first two receives were timed from the automatic inbox check. In the 19-second trial, that check began 327 seconds after address creation. The sender's payment time was unknown. The last two receives were timed from the mailbox wakeup. All send timers end at A's local debit. The recipient confirmed the final send separately.

**Why the final receive was faster.** The radios shared part of the proof. The encoded reply fell from 15,444 bytes in the prior trial to 1,610 bytes for a 55,934-byte original. B's acknowledgement window also changed from 16 to 12. There were no new retries on the final pair of transfers. The proof and settings changed together, so this test cannot isolate the effect of the window. [Measurements](short-turbo-mainnet.csv)

Two later Mainnet checks took 9.30 and 5.01 seconds from mailbox read to registration. Those timers stopped before credit verification, so they are [recorded separately](../../CHANGELOG.md#receive-measurements).

### Short Turbo on Signet

On December 22, Station A received 500 sats over Ark in **5.35 seconds from wakeup** and sent 500 sats back in **7.90 seconds from submission to local debit**. Lightning took about 28 seconds from wakeup to settlement and 51 seconds from submission to confirmed payment. Each direction was tested once. [Timing boundaries and radio data](../../CHANGELOG.md#four-signet-payments-and-a-radio-comparison)

[![Four Signet payment timings and four synthetic before-and-after transfers over physical radios](signet-2026-12-22.svg)](signet-2026-12-22.svg)

## Synthetic Short Turbo mailbox

On December 23, three synthetic warm replies took 2.21–2.39 seconds. One cold reply took 26.70 seconds. These tests isolate the radio path. [Method and CSV](short-turbo-2026-12-23.md) · [Portable C benchmark](native-match-2026-12-23.md) · [One-fragment registrations](registration-2026-12-23.md)

![Cold and warm mailbox exchanges on two radios](short-turbo-2026-12-23.svg)

## Medium Fast Mainnet baseline

**Mainnet large-proof baseline.** A 52-sat external receive took **458 seconds** from the start of a successful manual inbox check to wallet credit. The first Ark reply carried **138,356 → 39,525 bytes** after radio encoding, an estimated **721 → 207 data fragments** before acknowledgements and retries. Nine radio retries occurred. This is a larger wallet reply than the small Signet transfers below, so the times do not isolate a network effect. [Mainnet timing](mainnet-timing.csv) · [Proof chart](mainnet-proofs.svg)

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

**Earlier Signet check.** On two physical radios using Medium Fast, an 11-sat payment from the off-grid wallet to the gateway verified in **24 seconds**. The return took **22 seconds**. Both balances reconciled with zero radio retries. [See the Medium Fast chart](#compression-on-the-bench) · [Timing and renewal checks](history.md#signet-payments-after-the-compression-update)

**The first Long Fast return took about 4½ minutes.** Later, the median for that same B → A direction was 115 seconds on Long Fast and 25 seconds on Medium Fast. These runs span changes to the software, payloads and radio preset.

[![The first Long Fast return took about 270 seconds. An early pair took about 200 seconds from A to B and 240 seconds back. Later Medium Fast medians were 39 and 25 seconds respectively.](peer-history.svg)](peer-history.svg)

The early times are estimates from bench notes. The first A → B send needed recovery, so it has no timing bar. [Early observations](early-payments.csv) · [How the measurements differ](history.md#early-gateway-timings)

### The 18 timed transfers

**In the original sample, all 14 Medium Fast payments verified in under a minute.** With two radios close together on a bench, the median was **37 seconds** on Medium Fast and **112.5 seconds** across four Long Fast payments. Two returns in the [later renewal trials](#payments-during-renewal-testing) took longer than a minute.

The first two Long Fast runs used a two-packet window and separate acknowledgements. The other two Long Fast runs and all 14 Medium Fast runs used a four-packet window with combined acknowledgements enabled. Output history and retries also varied, so the comparison cannot isolate the effect of the preset.

[![Offer to verification times for all 18 Signet transfers. The four Long Fast runs took 99 to 120 seconds. The 14 Medium Fast runs took 16 to 55 seconds.](payments.svg)](payments.svg)

Each bar starts when the sender creates an offer on an already paired link. It ends when both stations have verified the transfer. The dashboard timer starts later, at submission to Bark. [All 18 measurements and retries](payments.csv) · [Timing method](history.md#payment-timing-over-two-radios)

**Pairing took 30 transmissions with zero retries.** With a four-packet window, A paired in 27.0 seconds and B in 25.3 seconds. [Compare the two pairing sessions](history.md#pairing-with-wider-windows).

**Funded Signet tests.** Across two physical radios, a mesh-only wallet collected incoming funds, verified an outgoing Ark debit and completed an approved delegated renewal. Bark found spendable replacements with an earliest expiry **108 blocks later**. [Read the Signet observations and timing limits](history.md#funded-signet-tests).

### Payments during renewal testing

**Mesh-only Station A automatically renewed nine Signet outputs through B.** The earliest expiry moved **135 blocks later**. A verified the replacements after about 13½ minutes, including the wait between status checks.

[![Four more Medium Fast payments. A to B took 26 and 22 seconds. B to A took 67 and 61 seconds.](renewal-payments.svg)](renewal-payments.svg)

Both stations verified all four 11-sat transfers and their balances reconciled. Neither radio retried a packet during the payment windows. Both returns missed the one-minute target. A separate recovery mailbox update failed during the 61-second return. [Four measurements](renewal-payments.csv) · [Renewal results and recovery caveat](history.md#automatic-renewal-over-two-radios)

### Compression on the bench

[![Two Signet payments verified in 24 and 22 seconds. In a separate test with four synthetic messages, compact encoding cut the mailbox reply from 49 to 6 data packets.](radio-bench.svg)](radio-bench.svg)

[Signet payment data](signet-check.csv) · [Radio comparison data](radio-comparison.csv)

**Four messages in one mailbox reply.** Two physical Meshtastic radios exchanged the same synthetic batch twice. With matching history, compact encoding cut the reply from **49 data packets to 6**. Station A verified every byte in **9.77 seconds**, down from **73.38 seconds**. These times cover one mailbox read. [See the radio measurements](history.md#compact-replies-over-two-radios).

Savings depend on what the stations already know. In the [offline comparison of four batch sizes](history.md#compact-mailbox-replies), a single receipt shrank from 335 to 285 bytes and still took two packets.

**[ArkFaucet](https://arkfaucet.com/) to A.** In a separate test on physical radios, A verified a 500-sat Signet credit in **33 seconds**. Its registration fit in 34 bytes. This run used the earlier software, before the new compression tests. [Timing and renewal checks](history.md#arkfaucet-to-station-a).

**Protocol v3 comparison.** We sent the same synthetic messages through two physical radios using both encodings in one encrypted session. The receiver reconstructed every byte.

| Message on the radio | v2 → v3 payload | Data packets | Fewer packets |
| --- | ---: | ---: | ---: |
| Round status reply after the gateway lost its cached copy | 3,072 → 300 B | 17 → 2 | **88%** |
| Registration request with a received output and previously registered change | 772 → 36 B | 5 → 1 | **80%** |

These counts cover one direction of each exchange. The status sample used repeating bytes. Savings vary with the data and the session history. [All five exchanges](history.md#two-radio-compression-comparison) include elapsed time, acknowledgements and retries. No funds moved during this comparison.
