# <img src="docs/mark.svg" width="50" alt=""> BarkMesh

**Send and receive Bitcoin over Meshtastic from a wallet with no Internet connection.** BarkMesh is a self-hosted experiment in off-grid payments using Ark, a Bitcoin Layer 2 protocol. Chat with the other station, request sats, or offer a gift for pickup.

[Try the demo](#try-it-offline) · [Set up two radios](docs/operate.md) · [Lab results](docs/results/README.md) · [Protocol](PROTOCOL.md) · [Changelog](CHANGELOG.md)

> **Start with Signet.** Mainnet testing is limited. Mainnet renewal remains unverified. Keep independent backups and a recovery plan.

[![Simulated monitor showing the gateway route and a verified 10-sat payment](docs/preview-monitor.png)](docs/preview-monitor.png)

## Try it offline

From the project root with Python 3.13, SQLite and GNU Make, run the following commands. The demo simulates both wallets and the radio link.

```sh
make check
make preview
```

1. Open [Chat](http://127.0.0.1:18780/) and enter the one-time code from your terminal.
2. On A, request **10 sats**. Switch to B, review the request and pay.
3. Open the [monitor](http://127.0.0.1:18780/monitor). Look for **Verified**, with **1,010 sats on A** and **990 on B**.

Press Ctrl+C to stop. [See the chat screen](docs/preview-chat.png) · [Run without Make](docs/setup.md) · [Use an AI assistant](docs/setup.md#using-an-ai-assistant)

## How the wallet reaches Ark

[![Gateway mode connects an off-grid cabin to Ark via a second radio. Mesh mode gives each wallet an upstream connection.](docs/gateway-route.svg)](docs/gateway-route.svg)

**Gateway mode** keeps Station A on radio and loopback only. A signs locally. B relays selected requests to Ark and Esplora over Tor by default. A can receive from a compatible external Ark wallet and renew expiring outputs while connected to B. The external sender needs no radio.

**Mesh mode** gives each wallet its own upstream connection. The radios carry chat, offers and receipts. Try it with `make preview-mesh`.

Both stations require mutually authenticated TLS 1.3 with hybrid post-quantum key exchange. **B can read relayed requests** and can delay or withhold replies. Tor does not hide those requests from B. A radio acknowledgement only confirms transport progress. [Trust and privacy](docs/privacy.md)

## How fast is it?

**Mainnet Ark payments · December 21, 2026.** Station A created a wallet over radio, received **21 sats** and sent them back. In separate Medium Fast trials, A took **362 seconds** to record a send and **458 seconds** to verify a receive after starting an inbox check.

On Short Turbo, the fastest send took **6.1 seconds** from approval to local debit. A separate receive took **about 6 seconds** from the gateway’s radio alert to verified credit. The sender’s payment time was unknown. Proof sizes and radio settings varied across trials.

[![Mainnet Ark payments. Four Short Turbo sends took 24.5, 15.6, 15.4 and 6.1 seconds. Receives took 51 and 19 seconds from an inbox check, then about 20 and 6 seconds from a radio alert.](docs/results/short-turbo-mainnet.svg)](docs/results/README.md#mainnet-ark-payments)

**Signet · December 22.** We measured the full wait from requesting 500 test sats at [ArkFaucet](https://arkfaucet.com/) to verified credit. Ark took **about 14 seconds** and Lightning took **about 38 seconds**.

[Mainnet trials](docs/results/README.md#mainnet-ark-payments) · [Signet payments](docs/results/README.md#signet-payments) · [Full timeline](docs/results/history.md#measurement-log) · [Radio tests](docs/results/README.md#short-turbo-radio-tests)

## Guides

| I want to… | Start here |
| --- | --- |
| Run my own pair | [Installation](docs/operate.md) · [Settings](docs/settings.md) · [Upgrade](CHANGELOG.md#upgrade-notes) |
| Make a payment | [Requests and QR codes](docs/payments.md) · [Inbox and alerts](docs/inbox.md) · [Renewal](docs/renewal.md) |
| Check an uncertain payment | [External Ark](docs/payments.md#if-a-mainnet-external-send-is-uncertain) · [Bitcoin and Lightning](docs/debit-recovery.md) |
| Explore optional features | [BOLT11 and on-chain Signet tests](docs/experimental-rails.md) · [Gateway fee](docs/payments.md#optional-1-sat-gateway-fee) |
| Understand the radio link | [Compression](docs/compression.md) · [Radio tuning](docs/radio-tuning.md) · [Implementation](docs/implementation.md) |
| Review or contribute | [Evidence and limits](docs/evidence.md) · [Offline tests](docs/testing.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) |

## Project

BarkMesh is an independent community project. It works with the [Bark](https://gitlab.com/ark-bitcoin/bark) wallet by Second and runs over [Meshtastic](https://meshtastic.org) radios. It is not affiliated with, sponsored by or endorsed by Second, Bark Technologies, Inc. or the Meshtastic project. All product names and trademarks belong to their owners.

[MIT license](LICENSE)
