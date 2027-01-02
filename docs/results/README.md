# Lab results

Station A had no Internet connection. It signed payments locally and used a radio to reach Station B, which connected to Ark over Tor. The two radios were close together on a bench.

[Mainnet Ark](#mainnet-ark-payments) · Mainnet Lightning [receive](#mainnet-lightning-receive) and [send](#mainnet-lightning-send) · [Signet](#signet-payments) · [Radio tests](#short-turbo-radio-tests) · [Full timeline](history.md#measurement-log)

## Mainnet Ark payments

**December 21, 2026 · First payment and return.** Station A created a fresh Mainnet wallet and checked the network in **98.4 seconds after pairing**. A then received **21 sats** and sent them back. A USB disconnect interrupted the return. Bark resumed the original send, and wallet history showed one credit and one debit. [Setup and recovery notes](history.md#mainnet-wallet-initialization-over-two-radios)

**Medium Fast.** In separate timed trials, A took **458 seconds** to verify a 52-sat payment after starting a manual inbox check. A 21-sat send took **362 seconds** from approval until A recorded the debit. Both payments carried large proofs. [Timings](mainnet-timing.csv) · [Proof sizes](mainnet-proofs.svg)

### Short Turbo on Mainnet

A recorded its fastest send **6.1 seconds after approval**. On a separate payment, A verified the incoming funds **about 6 seconds after B alerted it**. We don’t know when the sender paid.

[![Medium Fast took 362 seconds to send and 458 seconds to receive. Short Turbo results follow in the table.](short-turbo-mainnet.svg)](short-turbo-mainnet.svg)

Each row shows two separate payments. Sends end when A records the debit. Receives end when A verifies the credit.

| Trial | Send | Receive |
| --- | ---: | --- |
| First trials | 24.5 s | 51 s from check |
| Reused session | 15.6 s | 19 s from check |
| Gateway alerts | 15.4 s | ≈20 s from alert |
| Reused proof data | **6.1 s** | **≈6 s** from alert |

**Why did the last receive take less time?** Both stations already had part of the proof. B sent 1,610 bytes instead of 15,444 in the previous trial. We also changed how often the radios acknowledged packets. With one payment per direction at each stage, we can’t separate the effects of those changes. [Short Turbo data](short-turbo-mainnet.csv) · [Timing details](history.md#short-turbo-on-mainnet)

## Mainnet Lightning receive

**January 1, 2027.** Station A reported the first BOLT11 invoice as **settled** over the radio link. Station B relayed requests over Tor without running a wallet. The operator initiated a manual wallet-wide sync.

| Lab operation | Elapsed time |
| --- | ---: |
| Request the invoice | 1.31 s |
| Run the manual sync and check settlement | 66.33 s |

We measured each operation from the start of its local service to completion. The balance changed before the dashboard marked the invoice **settled**. We did not capture when the payer initiated payment or when the balance first changed. **End-to-end payment time is unknown.**

**Second receive, same amount.** The balance changed while BarkMesh still showed the new invoice as **waiting**. A local status check confirmed two distinct settled receipts without a wallet-wide sync. B recorded a failed Lightning wait and sent no Lightning alert. One regular mailbox wakeup was recorded, but the counters cannot establish what triggered the claim or its duration. The subsequent retry and receipt refresh changes have passed simulation.

**Third receive, with an automatic check.** The operator approved one automatic check before paying a third 100-sat invoice. B sent one Lightning alert and A verified the exact receipt **54.87 seconds** after it began handling that alert. This includes one wallet-wide sync. We did not record when the payer sent the payment.

## Mainnet Lightning send

**January 1, 2027.** Station A paid a 21-sat BOLT11 invoice over the radio link to a wallet-free gateway using Tor. We submitted the payment once.

| What we recorded | Result |
| --- | ---: |
| Payment submission to Bark reporting `paid` | 24.91 s |
| Amount | 21 sats |
| Lightning fee | 20 sats |
| Total debit | 41 sats |

Bark recorded one matching outgoing payment and nothing was left pending. The operator later confirmed that the receiving wallet was credited. We did not time its arrival.

**This is one payment between two nearby radios.** It cannot show typical speed or reliability. The fee nearly doubled the cost of this small payment, so check the quote before approving. Compare this time with other sends only. The receive timers start at different events.

## Signet payments

### From Long Fast to Short Turbo

**December 20 · Long Fast.** The first Signet send needed recovery. The return took about **270 seconds**. After early compression changes, the next pair took about 200 seconds out and 240 seconds back. [First trials](peer-history.svg)

**December 21 · Long Fast and Medium Fast.** We timed 18 payments of 11 test sats from the offer until both wallets verified the payment. The median was **112.5 seconds on Long Fast** (4 payments) and **37 seconds on Medium Fast** (14 payments). We haven’t repeated this test on Short Turbo. [All 18 payments](payments.csv)

### Short Turbo on Signet

**December 22 · External payments.** We requested 500 test sats from [ArkFaucet](https://arkfaucet.com/) once via Ark and once via Lightning. We also sent 500 sats back over Ark and another 500 over Lightning.

[![Ark took about 14 seconds to receive and 7.90 seconds to send. Lightning took about 38 seconds to receive and 51 seconds to send.](signet-2026-12-22.svg)](signet-2026-12-22.svg)

| Time measured | Ark | Lightning |
| --- | ---: | ---: |
| Receive, full wait | ≈14 s | ≈38 s |
| Of that, after the alert | 5.35 s | ≈28 s |
| Send, separate payment | 7.90 s | ≈51 s |

**The 14-second Ark wait includes the final 5.35 seconds.** The full wait began when we asked the faucet to pay. The alert came later, when B told A to check its wallet. [Payment data](signet-2026-12-22.csv) · [Timing notes](../../CHANGELOG.md#four-signet-payments-and-a-radio-comparison)

### Signet with separate Tor streams

**December 30 · One receive and one send.** Station A had only a radio link. Station B ran without a wallet. We enabled [Tor stream isolation](../operate.md#1-choose-the-upstream-route) and observed separate connections for mailbox reads and other Ark calls.

| Direction | Time | Start and finish |
| --- | ---: | --- |
| [ArkFaucet](https://arkfaucet.com/) → A | **26.38 s** | Faucet request to a verified credit on the dashboard |
| A → ArkFaucet | **6.17 s** | Confirming the return payment to a verified debit on A |

The receive includes **17.03 s** waiting for the faucet and **9.34 s** for a manual inbox check with a cold proof cache. The send used cached proof data. It excludes address lookup and review. We could verify the local debit only. The faucet provided no individual receipt.

Neither radio needed a retry. This single pair of payments tested the route. We did not measure automatic detection, inspect Tor circuit IDs or compare performance with isolation disabled.

### When the first Tor proxy is unavailable

**December 30 · Signet connection checks.** In a separate test process, we simulated a failure before the first proxy could open a connection. The backup then had to complete the SOCKS handshake and verify the upstream TLS certificate. We checked the inbox, other Ark calls, chain queries and faucet in both proxy orders.

| First connection | Successful backup checks |
| --- | ---: |
| Simulated refusal | 7 of 8 |
| Simulated refusal, fresh connections | 8 of 8 |
| Simulated timeout | 8 of 8 |

**23 of 24 checks passed.** One chain connection failed in the first round. Its cause remains unknown. Each check opened a new connection. The test sent no payment and measured neither recovery of an established stream nor the time to detect a real proxy outage. The broker stops if all configured proxies fail.

[Run the separate offline restart drill](../testing.md#gateway-restart-drill) with simulated proxies and wallet listeners.

## Which times can I compare?

Compare runs that start and stop at the same events. For example, both Mainnet gateway alerts started the same timer, so compare **≈20 seconds with ≈6 seconds**. The 19-second receive started at an inbox check. Only the Signet faucet tests measured the full wait from requesting funds to receiving them.

[Compare matching tests](compare.svg) · [Individual Ark payments grouped by timer](evolution.svg)

## Short Turbo radio tests

### How much time did reusing data save?

On December 23 we sent generated messages over the same two radios. **No wallet was involved.** Each time, A asked B for a 29,564-byte reply. The clock stopped when A had rebuilt the complete reply.

[![Without shared data B sent 141 packets in a 26.70-second exchange. With 28,000 bytes already available on both stations, three exchanges used eight reply packets each and took 2.21, 2.29 and 2.39 seconds.](short-turbo-2026-12-23.svg)](short-turbo-2026-12-23.svg)

- **First run.** B sent the entire reply in 141 packets. The round trip took 26.70 seconds.
- **Next three runs.** Both stations already had the same 28,000 bytes. B sent the differences and instructions to rebuild the reply in eight packets. The three round trips took 2.21, 2.29 and 2.39 seconds.

[All four runs and method](short-turbo-2026-12-23.md) · [Six compression examples](shared-history.svg)

### How much did the radio preset matter?

We sent the same 34,684 bytes with the same firmware and packet count. Medium Fast took **227.27 seconds** and Short Turbo took **44.64 seconds**. Neither run required a retry. [Radio comparison](preset-radio.svg) · [Data](preset-radio.csv)

## Limits

- Each external payment timing describes one trial. A send ends when the sending wallet records it. We did not measure how long the recipient waited.
- The radios were close together. These results do not establish range or performance over multiple hops.
- Mainnet renewal remains unverified. [Evidence and limitations](../evidence.md)

## Measurement log

| Topic | Chart | Measurements |
| --- | --- | --- |
| Mainnet payments | [Send and receive](short-turbo-mainnet.svg) | [Medium Fast](mainnet-timing.csv) · [Short Turbo](short-turbo-mainnet.csv) |
| First Signet payments | [Long Fast](peer-history.svg) | [Estimates](early-payments.csv) |
| Peer payments | [All 18](payments.svg) | [CSV](payments.csv) |
| Payments during renewal | [Four trials](renewal-payments.svg) | [CSV](renewal-payments.csv) |
| Compact replies | [Medium Fast](radio-bench.svg) | [Payments](signet-check.csv) · [Radio](radio-comparison.csv) |
| Mainnet proofs | [Large payment proofs](mainnet-proofs.svg) | [Proofs](mainnet-proofs.csv) |
| Radio settings | [Firmware](firmware-radio.svg) · [Packet size](phase1-radio.svg) | [Firmware](firmware-radio.csv) · [Packet size](phase1-radio.csv) |
| Acknowledgements | [Window size](short-turbo-managed.svg) | [CSV](short-turbo-managed.csv) |

[Detailed history](history.md) · [Dated test notes](history.md#measurement-log) · [Rebuild the charts](history.md#reproduce-the-charts)
