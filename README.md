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

On Short Turbo, Station A recorded a Mainnet Ark send in **6.1 seconds**. In a separate trial it verified an incoming payment **about 6 seconds after the gateway alerted it**. We don’t know how long the sender waited before that alert.

On Signet we could time the full wait. We requested 500 sats from [ArkFaucet](https://arkfaucet.com/). Station A verified the Ark payment **about 14 seconds later**, including 5.35 seconds after the alert. We tested each direction once with Ark and once with Lightning.

[![Signet trials over two radios. Ark took about 14 seconds to receive and 7.90 seconds to send. Lightning took about 38 seconds to receive and 51 seconds to send.](docs/results/signet-2026-12-22.svg)](docs/results/README.md#short-turbo-on-signet)

[Full timeline](docs/results/README.md#from-long-fast-to-short-turbo) · [Mainnet payments](docs/results/README.md#short-turbo-on-mainnet) · [Compare radio presets](docs/results/compare.svg) · [Radio tests without wallets](docs/results/README.md#short-turbo-radio-tests)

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
