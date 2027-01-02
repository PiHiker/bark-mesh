# Lab results

**Station A sent and received bitcoin over Ark and Lightning with only a radio link.** Its Bark wallet kept the keys and signed locally. Two nearby radios running stock Meshtastic firmware carried the requests over LoRa to Station B, which connected to Ark over Tor.

[Mainnet Lightning](#mainnet-lightning-payments) · [Mainnet Ark](#mainnet-ark-payments) · [Signet](#signet-payments) · [Radio tests](#short-turbo-radio-tests) · [Full timeline](history.md#measurement-log)

## Mainnet Lightning payments

On January 1, 2027, Station A paid one Lightning invoice and received three payments. Station B relayed the requests without a wallet of its own.

### Mainnet Lightning send

Bark marked the **21-sat invoice** as paid **24.91 seconds** after Station A submitted the payment. The recipient confirmed the credit separately. We didn’t measure when it arrived.

The wallet spent **41 sats** in total, including [Second’s 20-sat minimum fee](https://second.tech/pricing) for Lightning sends.

[![Station A sent 21 sats with a 20-sat fee. Bark confirmed the send in 24.91 seconds. A verified three 100-sat receipts, one after a manual sync, one on a local check and one after a gateway alert.](lightning-mainnet.svg)](lightning-mainnet.svg)

### Mainnet Lightning receive

Station A verified **three incoming payments of 100 sats each**. We timed the checks on A. We don’t know when the payer initiated each payment.

| How A checked | What happened | Time to confirmation |
| --- | --- | ---: |
| Manual sync | The operator started a wallet sync to check the first payment. | 66.33 s |
| Local status check | Bark had already settled the second invoice when A checked. | Untimed |
| Gateway alert | A handled B’s Lightning alert and ran one preapproved wallet sync. | 54.87 s |

<details>
<summary>Invoice creation and gateway alerts</summary>

Creating the first invoice took 1.31 s and the third took 0.687 s. We timed these steps separately.

For the second payment, B’s Lightning watch failed. A regular mailbox alert arrived, but we couldn’t tell what triggered the claim. For the third payment, B retried the watch once and delivered the Lightning alert.

</details>

[Four payment records and invoice timings](lightning-mainnet.csv) · [How the automatic check works](../experimental-rails.md#optional-automatic-receive-check)

## Mainnet Ark payments

On December 21, 2026, Station A [created a Mainnet wallet over LoRa](history.md#mainnet-wallet-initialization-over-two-radios) and verified the network **98.4 seconds after pairing**. A then received **21 sats** over Ark and returned the full amount.

**Medium Fast.** In two separate trials with large proofs, A recorded a 21-sat debit **362 seconds** after approval and verified a 52-sat credit **458 seconds** after starting a manual inbox check. [Timings](mainnet-timing.csv) · [Proof sizes](mainnet-proofs.svg)

### Short Turbo on Mainnet

The fastest Ark send took **6.1 seconds** from approval to the debit appearing in A’s wallet. On a separate payment, A verified an incoming credit **about 6 seconds** after the gateway alert.

[![Station A recorded four Short Turbo sends in 24.5, 15.6, 15.4 and 6.1 seconds. Receive times are grouped by the event that started the timer.](short-turbo-mainnet.svg)](short-turbo-mainnet.svg)

Each row covers two different payments. The receive timer starts at the manual check or gateway alert shown in the table.

| Trial | Approval to debit | Check or alert to verified credit |
| --- | ---: | --- |
| First trials | 24.5 s | 51 s from check |
| Reused session | 15.6 s | 19 s from check |
| Gateway alerts | 15.4 s | ≈20 s from alert |
| Reused proof data | **6.1 s** | **≈6 s** from alert |

In the last trial, both stations already had part of the proof. B sent **1,610 bytes**, down from 15,444 in the previous trial. We also changed how often the radios acknowledged packets, so we can’t attribute the entire improvement to proof reuse.

[Short Turbo data](short-turbo-mainnet.csv) · [Timing details](history.md#short-turbo-on-mainnet)

## Signet payments

### From Long Fast to Short Turbo

**December 20, 2026.** The first Signet send on Long Fast needed recovery. The return took about **270 seconds**. After early compression changes, the next pair took about 200 seconds out and 240 seconds back. [First trials](peer-history.svg)

**December 21, 2026.** We timed 18 transfers of 11 test sats from the initial offer until both wallets verified the payment. The median was **112.5 seconds on Long Fast** (4 payments) and **37 seconds on Medium Fast** (14 payments). We haven’t repeated this two-wallet test on Short Turbo. [All 18 payments](payments.csv)

### Short Turbo on Signet

**December 22, 2026.** Station A received 500 test sats from [ArkFaucet](https://arkfaucet.com/) over Ark and another 500 over Lightning. A then sent 500 test sats back over Ark and 500 over Lightning.

[![Ark took about 14 seconds to receive and 7.90 seconds to send. Lightning took about 38 seconds to receive and 51 seconds to send.](signet-2026-12-22.svg)](signet-2026-12-22.svg)

| What we timed | Ark | Lightning |
| --- | ---: | ---: |
| Faucet request to verified credit | ≈14 s | ≈38 s |
| Time after the alert, included above | 5.35 s | ≈28 s |
| Separate send from Station A | 7.90 s | ≈51 s |

The full wait began when we asked the faucet to pay. For Ark, the gateway alert came with 5.35 seconds left in the roughly 14-second wait.

[Payment data](signet-2026-12-22.csv) · [Timing notes](../../CHANGELOG.md#four-signet-payments-and-a-radio-comparison)

### Signet with separate Tor streams

**December 30, 2026.** We enabled [Tor stream isolation](../operate.md#1-choose-the-upstream-route) on the wallet-free gateway. We observed separate connections for mailbox reads and other Ark calls.

| Direction | Time | Start and finish |
| --- | ---: | --- |
| [ArkFaucet](https://arkfaucet.com/) → A | **26.38 s** | Faucet request to verified credit on A |
| A → ArkFaucet | **6.17 s** | Approval to verified debit on A |

The receive included **17.03 s** waiting for the faucet and **9.34 s** for a manual inbox check with an empty proof cache. The send reused cached proof data and excluded address lookup and review. The faucet provided no individual receipt for the return.

Neither radio needed a retry. We didn’t inspect Tor circuit IDs, measure automatic detection or repeat this pair with isolation disabled.

### When the first Tor proxy is unavailable

**December 30, 2026.** We simulated a connection failure at the first proxy. The backup had to complete the SOCKS handshake and verify the upstream TLS certificate. We checked the inbox, other Ark calls, chain queries and faucet in both proxy orders.

| First connection | Successful backup checks |
| --- | ---: |
| Simulated refusal | 7 of 8 |
| Simulated refusal, fresh connections | 8 of 8 |
| Simulated timeout | 8 of 8 |

**23 of 24 checks passed.** One chain connection failed in the first round for an unknown reason. Each check opened a new connection. We sent no payments during this test. Recovery of an established stream and detection time for a real outage remain unmeasured. The broker stops if all configured proxies fail.

[Run the offline restart drill](../testing.md#gateway-restart-drill) with simulated proxies and wallet listeners.

## Which times can I compare?

Compare payments that use the same start and finish. For example, the two Mainnet Ark receives timed from a gateway alert took **about 20 seconds** and **about 6 seconds**. The 19-second receive started at a manual inbox check. Only the Signet faucet tests measured the full wait from requesting funds to receiving them.

[Compare matching tests](compare.svg) · [Individual Ark payments grouped by timer](evolution.svg)

## Short Turbo radio tests

### How much time did reusing data save?

On December 23, 2026, we sent generated messages over the same two radios without a wallet. A requested a 29,564-byte reply from B. The timer stopped when A had rebuilt the complete reply.

[![The full reply needed 141 packets. With 28,000 bytes already available on both stations, three exchanges used eight reply packets each.](short-turbo-2026-12-23.svg)](short-turbo-2026-12-23.svg)

- **Full reply.** B sent 141 packets. The round trip took 26.70 seconds.
- **Reused data.** Both stations already had the same 28,000 bytes. B sent the differences and reconstruction instructions in eight packets. The three round trips took 2.21, 2.29 and 2.39 seconds.

[All four runs and method](short-turbo-2026-12-23.md) · [Six compression examples](shared-history.svg)

### How much did the radio preset matter?

We sent the same 34,684 bytes with the same firmware and packet count. Medium Fast took **227.27 seconds** and Short Turbo took **44.64 seconds**. Neither run required a retry. [Radio comparison](preset-radio.svg) · [Data](preset-radio.csv)

## Limits

- Each external payment timing describes one trial. The send timer stops at the sending wallet. The recipient’s wait is unknown.
- The radios were close together on a bench. These tests don’t establish range or performance over multiple hops.
- Mainnet renewal remains unverified. [Evidence and limitations](../evidence.md)

## Measurement log

| Topic | Chart | Measurements |
| --- | --- | --- |
| Mainnet Lightning | [One send and three receipts](lightning-mainnet.svg) | [Send](#mainnet-lightning-send) · [Receive](#mainnet-lightning-receive) · [CSV](lightning-mainnet.csv) |
| Mainnet Ark | [Send and receive](short-turbo-mainnet.svg) | [Medium Fast](mainnet-timing.csv) · [Short Turbo](short-turbo-mainnet.csv) |
| First Signet payments | [Long Fast](peer-history.svg) | [Estimates](early-payments.csv) |
| Peer payments | [All 18](payments.svg) | [CSV](payments.csv) |
| Payments during renewal | [Four trials](renewal-payments.svg) | [CSV](renewal-payments.csv) |
| Compact replies | [Medium Fast](radio-bench.svg) | [Payments](signet-check.csv) · [Radio](radio-comparison.csv) |
| Mainnet proofs | [Large payment proofs](mainnet-proofs.svg) | [Proofs](mainnet-proofs.csv) |
| Radio settings | [Firmware](firmware-radio.svg) · [Packet size](phase1-radio.svg) | [Firmware](firmware-radio.csv) · [Packet size](phase1-radio.csv) |
| Acknowledgements | [Window size](short-turbo-managed.svg) | [CSV](short-turbo-managed.csv) |

[Detailed history](history.md) · [Dated test notes](history.md#measurement-log) · [Rebuild the charts](history.md#reproduce-the-charts)
