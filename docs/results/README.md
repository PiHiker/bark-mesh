# Lab results

**Station A has no Internet connection.** It signs payments locally and talks by radio to Station B, which connects to Ark over Tor. We tested two radios close together using three speed presets.

[Timeline](#from-long-fast-to-short-turbo) · [Mainnet](#short-turbo-on-mainnet) · [Signet](#short-turbo-on-signet) · [Radio tests](#short-turbo-radio-tests) · [All measurements](#measurement-log)

## From Long Fast to Short Turbo

| Date | What we tested | What happened |
| --- | --- | --- |
| Dec 20 | First Signet payments on Long Fast | The first send needed recovery. The return took about **270 seconds**. |
| Dec 21 | 18 Signet payments between stations | Both wallets verified the payment in a median **112.5 seconds on Long Fast** and **37 seconds on Medium Fast**. |
| Dec 21 | Mainnet payments through the Short Turbo gateway | In the final pair of trials, A recorded a send in **6.1 seconds** and verified a separate incoming payment **about 6 seconds after B alerted it**. |
| Dec 22 | Ark and Lightning payments on Signet | After requesting 500 sats from the faucet, A received Ark funds in **about 14 seconds** and Lightning funds in **about 38 seconds**. |
| Dec 23 | Radio data only | When both stations already had most of a test message, B sent **8 packets instead of 141**. No payment was made. |

## Which times can I compare?

Use the same start and finish for both runs. We timed the **11-sat peer payments** from the offer until both wallets verified it. We ran four on Long Fast and fourteen on Medium Fast. We haven't repeated that test on Short Turbo.

[Compare matching tests](compare.svg) · [See individual Ark payments](evolution.svg) · [All 18 peer payments](payments.csv)

### Short Turbo on Mainnet

**Did both directions take less than ten seconds?** Yes, in two separate trials. For the send, we started when the user confirmed and stopped when A recorded the debit. For the receive, we started when A received a radio alert from B. A then checked its wallet and verified the credit.

[![Four sends, two receipts timed from an inbox check and two receipts timed from a radio alert. The last send took 6.1 seconds. The last receipt took about 6 seconds after the alert.](short-turbo-mainnet.svg)](short-turbo-mainnet.svg)

The sender's payment time was unknown. The six seconds exclude any wait before A received the alert. On that run both stations already held some of the payment data. The reply shrank from 15,444 bytes in the previous trial to 1,610 bytes. Radio settings also changed. [Mainnet measurements](short-turbo-mainnet.csv)

### Short Turbo on Signet

On December 22 we requested 500 test sats from [ArkFaucet](https://arkfaucet.com/) once via Ark and once via Lightning. We also sent 500 sats back over Ark and another 500 over Lightning.

[![Ark took about 14 seconds to receive and 7.90 seconds to send. Lightning took about 38 seconds to receive and 51 seconds to send.](signet-2026-12-22.svg)](signet-2026-12-22.svg)

| Time measured | Ark | Lightning |
| --- | ---: | ---: |
| Receive, full wait | ≈14 s | ≈38 s |
| Of that, after the alert | 5.35 s | ≈28 s |
| Send, separate payment | 7.90 s | ≈51 s |

**The 14-second Ark wait includes the final 5.35 seconds.** The full wait began when we asked the faucet to pay. The alert came later, when B told A to check its wallet. [Payment data](signet-2026-12-22.csv) · [Timing notes](../../CHANGELOG.md#four-signet-payments-and-a-radio-comparison)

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
| First Signet payments | [Long Fast](peer-history.svg) | [Estimates](early-payments.csv) |
| Peer payments | [All 18](payments.svg) | [CSV](payments.csv) |
| Payments during renewal | [Four trials](renewal-payments.svg) | [CSV](renewal-payments.csv) |
| Compact replies | [Medium Fast](radio-bench.svg) | [Payments](signet-check.csv) · [Radio](radio-comparison.csv) |
| Mainnet baseline | [Large payment proofs](mainnet-proofs.svg) | [Timing](mainnet-timing.csv) · [Proofs](mainnet-proofs.csv) |
| Radio settings | [Firmware](firmware-radio.svg) · [Packet size](phase1-radio.svg) | [Firmware](firmware-radio.csv) · [Packet size](phase1-radio.csv) |
| Acknowledgements | [Window size](short-turbo-managed.svg) | [CSV](short-turbo-managed.csv) |

[Detailed history](history.md) · [Dated test notes](history.md#measurement-log) · [Rebuild the charts](history.md#reproduce-the-charts)
