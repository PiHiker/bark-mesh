# <img src="docs/mark.svg" width="42" height="42" alt=""> BarkMesh

[![Experimental project](docs/badges/status.svg)](SECURITY.md)
[![Offline checks](https://github.com/PiHiker/bark-mesh/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/PiHiker/bark-mesh/actions/workflows/ci.yml)
[![MIT license](docs/badges/license.svg)](LICENSE)
[![Stock Meshtastic firmware](docs/badges/firmware.svg)](#tested-meshtastic-firmware)
[![Gateway uses Tor by default](docs/badges/tor.svg)](docs/operate.md#1-choose-the-upstream-route)
[![Hybrid TLS 1.3 with X25519MLKEM768](docs/badges/tls.svg)](docs/privacy.md)

**Send and receive Bitcoin over stock Meshtastic radios.** At an off-grid cabin with no Internet service, a Bark wallet can reach a connected gateway by radio. BarkMesh carries two-way payments over Ark, a Bitcoin Layer 2 protocol. The wallet keeps its private keys and signs locally. The paired **BarkMesh Tor gateway** connects to Ark over Tor by default.

[Try it offline](#try-it-offline) · [Set up two radios](docs/operate.md) · [How it works](PROTOCOL.md) · [Lab results](docs/results/README.md) · [Changelog](CHANGELOG.md)

[![Bark wallet over encrypted LoRa to a paired Tor gateway that reaches Ark. Mainnet Ark bench results with an illustrative Short Turbo range estimate.](docs/barkmesh-gateway.png)](docs/barkmesh-gateway.png)

## Initial Bitcoin Mainnet results

Using two nearby radios, we [initialized a fresh Bark wallet over radio](docs/results/history.md#mainnet-wallet-initialization-over-two-radios), **received 21 sats and sent them back**. Only the gateway needed Internet access. It ran without a wallet.

After several iterations on compression, proof caching and packet recovery, we timed [four sends and four separate receives on Short Turbo](docs/results/history.md#short-turbo-on-mainnet). These were our best local bench results.

| Ark payment | Best time | What we measured |
| --- | ---: | --- |
| Send | **6.1 seconds** | From approval until Bark recorded the local debit |
| Receive | **≈6 seconds** | From the gateway alert until Bark verified the credit |

The receive timer excludes the wait for the alert. We don’t know when the sender paid. [See all eight payments](docs/results/README.md#short-turbo-on-mainnet), including a receive that took **51 seconds** from a manual inbox check.

**Compression reduced one incoming Ark response by 97%.** Both stations already held part of the proof, so BarkMesh sent **1,610 bytes** for a 55,934-byte reply. The graphic shows a separate example. The [first funded inbox response](docs/results/mainnet-proofs.csv) shrank **69%**, from 96,470 to 29,951 bytes. Both figures measure individual messages before radio framing.

### Tested Meshtastic firmware

Both radios ran stock firmware. The Short Turbo payment results above used **Meshtastic 2.8.3 Alpha**.

| Firmware build | What we tested |
| --- | --- |
| `2.7.26.54e0d8d` | [Baseline transfers](docs/results/firmware-radio.csv) before the firmware upgrade |
| `2.8.3.65961e2` (Alpha) | [Medium Fast and Short Turbo comparison](docs/results/preset-radio.csv), then Short Turbo Mainnet payments with 219-byte frames and zero relay hops |

### Potential Short Turbo range

We [estimate a direct link could span **10–20 km (6–12 miles)**](docs/radio-tuning.md#short-turbo-range-estimate) under ideal conditions. We tested payments only at close range. The estimate assumes a direct 915 MHz link with clear line of sight and little interference. Over flat, open ground, both antennas would need about 20 m (66 ft) of elevation for the 10 km example or 33 m (108 ft) for 20 km.

## How the wallet reaches Ark

BarkMesh [compresses requests and replies](docs/compression.md), reuses shared proof data and retries missing fragments. The receiver reconstructs the original message. All of this runs on the stations, so neither radio needs custom firmware.

Gateway mode requires a two-way link and mutually authenticated **TLS 1.3**. [Trust and privacy](docs/privacy.md)

| What stays protected | What others can see |
| --- | --- |
| A signs locally. B never needs A’s spending keys. | B can read or delay relayed requests. Ark can link related operations. |
| Hybrid post-quantum key exchange protects the radio session. Certificates and Bitcoin signatures use classical cryptography. | Radio observers can see packet timing and node numbers. |
| Tor carries the gateway’s upstream traffic by default. | The gateway operator can see requests before they enter Tor. |

For a [gateway without a wallet](docs/operate.md#one-wallet-and-a-relay-only-gateway), use **Ark** on Station A to pay and receive. The gateway can [request separate Tor circuits](docs/results/README.md#signet-with-separate-tor-streams) for mailbox reads and other Ark calls. This setting is opt-in.

> [!WARNING]
> **Start with Signet.** BarkMesh is experimental. Mainnet renewal remains unverified. Keep independent backups. If a send is uncertain, [check the original payment](docs/debit-recovery.md) before acting.

## Try it offline

From the project root with Python 3.13, SQLite and GNU Make, run the following commands. The demo simulates both wallets and the radio link.

```sh
make check
make preview
```

1. Open [Chat](http://127.0.0.1:18780/) and enter the one-time code from your terminal.
2. On A, request **10 sats**. Switch to B, review the request and pay.
3. Open the [monitor](http://127.0.0.1:18780/monitor). Look for **Verified**, with **1,010 sats on A** and **990 on B**.

| Station monitor | Radio chat |
| --- | --- |
| [![Simulated monitor showing the gateway route and a verified 10-sat payment](docs/preview-monitor.png)](docs/preview-monitor.png) | [![Simulated chat and a 10-sat payment request received at the cabin](docs/preview-chat.png)](docs/preview-chat.png) |

Press Ctrl+C to stop. [Run without Make](docs/setup.md) · [Use an AI assistant](docs/setup.md#using-an-ai-assistant)

The preview gives both stations simulated wallets. For hardware, start with [the Gateway setup](docs/operate.md). The alternative [Mesh mode](docs/gateway-route.svg) gives each wallet its own upstream connection.

## Guides

| I want to… | Start here |
| --- | --- |
| Run my own pair | [Installation](docs/operate.md) · [Settings](docs/settings.md) · [Upgrade](CHANGELOG.md#upgrade-notes) |
| Make a payment | [Requests and QR codes](docs/payments.md) · [Inbox and alerts](docs/inbox.md) · [Renewal](docs/renewal.md) |
| Check an uncertain payment | [External Ark](docs/payments.md#if-a-mainnet-external-send-is-uncertain) · [Bitcoin and Lightning](docs/debit-recovery.md) |
| Explore optional features | [BOLT11 and on-chain Signet tests](docs/experimental-rails.md) · [Gateway fee](docs/payments.md#optional-1-sat-gateway-fee) |
| Understand the radio link | [Compression](docs/compression.md) · [Radio tuning](docs/radio-tuning.md) · [Implementation](docs/implementation.md) |
| Review or contribute | [Evidence and limits](docs/evidence.md) · [Offline tests](docs/testing.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) |

## What’s next

[The roadmap](ROADMAP.md) focuses on independent setup, measured radio range, verified multi-hop payments and recovery after interruptions. [Review the evidence](docs/evidence.md) or [report a radio test](CONTRIBUTING.md).

## Acknowledgments

Thank you to the [Second](https://second.tech/) team for building the [Bark wallet](https://gitlab.com/ark-bitcoin/bark) and its tools for Ark payments, and to the [Meshtastic](https://meshtastic.org/) team and community for the open-source firmware that carries those payments over LoRa.

BarkMesh is an independent community project. It is not affiliated with, sponsored by or endorsed by Second, Bark Technologies, Inc. or the Meshtastic project. All product names and trademarks belong to their owners.

[MIT license](LICENSE)
