# <img src="docs/mark.svg" width="42" height="42" alt=""> BarkMesh

[![Experimental project](docs/badges/status.svg)](SECURITY.md)
[![Offline checks](https://github.com/PiHiker/bark-mesh/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/PiHiker/bark-mesh/actions/workflows/ci.yml)
[![MIT license](docs/badges/license.svg)](LICENSE)
[![Stock Meshtastic firmware](docs/badges/firmware.svg)](#tested-meshtastic-firmware)
[![Gateway uses Tor by default](docs/badges/tor.svg)](docs/operate.md#1-choose-the-upstream-route)
[![Hybrid TLS 1.3 with X25519MLKEM768](docs/badges/tls.svg)](docs/privacy.md)

**Send and receive bitcoin when your internet connection goes down.** If you can reach a trusted gateway over stock Meshtastic radios, your wallet can keep signing payments locally. Your keys stay on your device. Only the gateway needs internet access.

**BarkMesh uses [Bark](https://gitlab.com/ark-bitcoin/bark), the open-source Ark wallet built by [Second](https://second.tech/).** Ark is a Bitcoin Layer 2 protocol for making payments off-chain with help from an Ark server. Bark holds the keys, signs payments and speaks to that server.

BarkMesh adds the radio link. It carries Bark's requests and replies over encrypted LoRa to the gateway, which reaches the Ark server over Tor by default. [Who can see what](#privacy-and-trust)

**[Run the offline demo](#try-it-offline)** · **[Set up two radios on Signet](docs/operate.md)** · [Features](#features) · [What you need](#what-you-need) · [How it works](PROTOCOL.md) · [Lab results](docs/results/README.md) · [Changelog](CHANGELOG.md)

[![Bark wallet over encrypted LoRa to a paired Tor gateway that reaches Ark. Mainnet Ark bench results with an illustrative Short Turbo range estimate.](docs/barkmesh-gateway.png)](docs/barkmesh-gateway.png)

## Try it offline

Run both stations on one computer and send **10 simulated sats from B to A**. You need Python 3.13 with SQLite. No radios, Docker, wallet setup or faucet required.

### Run it yourself

**1. Open a terminal** on the computer where you’ll use the browser. In a Unix-style shell, run the following commands. If you already have the project, open its folder and skip the first two lines. [No Git or GNU Make?](docs/setup.md#start-the-preview)

```sh
git clone https://github.com/PiHiker/bark-mesh.git
cd bark-mesh
make check
```

**2. Wait for `OK`**, then start the preview in that same terminal. [If the check fails](docs/setup.md#troubleshooting), fix it before continuing.

```sh
make preview
```

**3. Unlock [Chat](http://127.0.0.1:18780/).** Leave the terminal running. In the browser, click **Unlock**, enter the eight-digit code printed next to `test code` and click **Unlock** again. Keep the code private. Both stations start with 1,000 simulated sats.

**4. Make one payment.** Stay on Signet and use the station buttons at the top of the same page.

| Station | What to click | What you should see |
| --- | --- | --- |
| **A** requests | **Request** → enter `10` → **Send request** | A request for 10 sats |
| **B** pays | **Station B** → **Review & pay** → **Pay 10 sats** | **✓ Verified** · A has **1,010 sats**, B has **990** |

[Monitor](http://127.0.0.1:18780/monitor) is read-only. Return to [Chat](http://127.0.0.1:18780/) for messages and payments. Press **Ctrl+C** in the terminal to stop and clear the simulation.

<details>
<summary>See the two screens</summary>

| Station monitor | Radio chat |
| --- | --- |
| [![Simulated monitor showing the gateway route and a verified 10-sat payment](docs/preview-monitor.png)](docs/preview-monitor.png) | [![Simulated chat and a 10-sat payment request received at the cabin](docs/preview-chat.png)](docs/preview-chat.png) |

</details>

### Quick start with an AI agent

<details>
<summary>Copy a setup prompt for Claude Code, Codex or another terminal agent</summary>

```text
Walk me through my first offline BarkMesh payment, one step at a time.
Use my checkout or clone https://github.com/PiHiker/bark-mesh.
Read AGENTS.md and docs/setup.md. Check Python 3.13 and SQLite, then
run make check. If GNU Make is missing, use the Python commands in
docs/setup.md. Ask before installing anything.

If the check fails, help me fix the first error. Once it says OK, give
me the command to run make preview or its Python equivalent in my own
terminal. Link to http://127.0.0.1:18780/ and let me enter the one-time
code in my browser. Never ask for it.

Guide me through requesting 10 simulated sats on A and paying once on B.
Help me confirm Verified, 1,010 sats on A and 990 on B, then stop the
preview with Ctrl+C. Stay offline after download. Leave Docker, .env,
wallet files and radios alone.
```

</details>

[Detailed setup and troubleshooting](docs/setup.md) · [Use real radios on Signet](docs/operate.md)

## Features

- **[Wallet-free gateway](docs/operate.md#one-wallet-and-a-relay-only-gateway).** Station B can relay requests for A without holding funds or running a wallet.
- **Tor routing.** If all configured proxies fail, the gateway blocks the request. You can [isolate inbox traffic](docs/results/README.md#signet-with-separate-tor-streams) from other Ark calls.
- **Mutual authentication.** Both stations verify pinned certificates and use TLS 1.3 with a [hybrid post-quantum key exchange](docs/privacy.md).
- **[Proof compression and reuse](docs/compression.md).** Delta encoding sends only the changes to cached proofs. Selective retries limit retransmissions.
- **[Double-payment protection](docs/debit-recovery.md).** A local journal tracks uncertain payments. A lost reply never triggers an automatic resend.
- **[Renew expiring funds](#renew-funds-over-radio).** Station A can replace expiring Ark outputs over radio without an internet connection of its own.
- **[Local dashboard](docs/payments.md).** Chat, request payments, send gifts and scan QR codes. A read-only monitor shows both stations’ activity.

| What works where | Signet (test bitcoin) | Mainnet (real bitcoin) |
| --- | --- | --- |
| Ark send and receive | Tested over radio | Tested over radio with small amounts |
| Renewal | Tested over radio | Available, not verified |
| [Lightning invoices](docs/experimental-rails.md#lightning-on-signet) | Experimental, tested over radio | Not verified |
| [On-chain bitcoin](docs/experimental-rails.md#bitcoin-on-signet) | Experimental, tested over radio | Disabled |

## Initial Bitcoin Mainnet results

Using two nearby radios, we [initialized a fresh Bark wallet over radio](docs/results/history.md#mainnet-wallet-initialization-over-two-radios), **received 21 sats and sent them back**. Only the gateway needed Internet access. It ran without a wallet.

We tested **eight separate Mainnet payments** on the Short Turbo preset as we changed compression, proof caching and packet recovery. The four sends took **6.1–24.5 seconds**. The receive tests used two different starting points.

| What we timed | All observations in trial order |
| --- | --- |
| Send · approval to local debit | 24.5 s, 15.6 s, 15.4 s, **6.1 s** |
| Receive · manual inbox check to verified credit | 51 s, 19 s |
| Receive · gateway alert to verified credit | ≈20 s, **≈6 s** |

We don’t know when the sender paid. Neither receive timer includes the wait before the check or alert. The fastest pair reused proof data. [Trial settings and retries](docs/results/short-turbo-mainnet.csv) · [Earlier, slower trials](docs/results/README.md#mainnet-ark-payments)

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

```mermaid
flowchart LR
    W["Bark A<br/>Signs locally · no internet"] <-->|"Loopback"| A["Station A<br/>Compress + hybrid TLS"]
    A <-->|"Stock Meshtastic LoRa"| B["Station B · Gateway<br/>Cannot sign · sees requests"]
    B <-->|"Tor by default · TLS"| U["Ark server + Esplora"]
```

Both stations handle [compression](docs/compression.md), proof reuse and fragment retries locally, so neither radio needs custom firmware. [Protocol reference](PROTOCOL.md)

## Renew funds over radio

Ark balances are held in VTXOs, Bitcoin outputs kept off-chain **that expire**. To keep them spendable, the wallet must swap them for new ones before the deadline. BarkMesh can do this over the radio link while Station A stays off the Internet.

1. Station A tracks the earliest expiry and shows it in the monitor.
2. Choose **Renew funds** and approve. On Signet, you can also opt in to [automatic renewal](docs/renewal.md#automatic-renewal-on-signet).
3. Station A signs locally. The gateway relays the request, and the Ark server runs the renewal round.
4. BarkMesh reports **Renewed** only after the wallet history and later-expiring replacements match.

**Tested on Signet with two radios:** one automatic renewal replaced **nine outputs** and moved the earliest expiry **135 blocks** later. It took about 13½ minutes, including two waits between checks. [See the result](docs/results/history.md#automatic-renewal-over-two-radios)

Renewal needs a working gateway and Ark server before the deadline, and fees may apply. **We have not verified renewal on Mainnet.** Plan a [recovery route](docs/renewal.md#manual-renewal-and-recovery) that does not depend on the radio.

## Privacy and trust

BarkMesh requires a two-way radio link with mutually authenticated TLS 1.3. **Hybrid post-quantum protection applies to the radio session’s key exchange.** Certificate authentication and Bitcoin signatures use classical cryptography.

| Who | What they can see | What stays private |
| --- | --- | --- |
| Nearby radio observer | Node numbers, timing and packet sizes | Application messages travel inside encrypted radio sessions. |
| Trusted gateway | Relayed requests and replies, including mailbox activity. The gateway can delay or drop them. | The wallet keeps its signing keys on Station A. |
| [Tor relays](https://support.torproject.org/about-tor/how-tor-works/overview/) | An entry relay sees the Tor client’s IP. An exit sees the destination and traffic timing. | Upstream TLS protects the request contents from the exit. |
| Ark server | Requests it processes. It can link a mailbox read to later output registration. | With Tor enabled, the server sees the exit IP. The wallet signs locally. |

The demo runs both stations on one host. Its administrator is trusted, and an unlocked dashboard can authorize payments. [Full trust model](docs/privacy.md)

For a [gateway without a wallet](docs/operate.md#one-wallet-and-a-relay-only-gateway), use **Ark** on Station A to pay and receive. The gateway can [request separate Tor circuits](docs/results/README.md#signet-with-separate-tor-streams) for mailbox reads and other Ark calls. This setting is opt-in.

> [!WARNING]
> **Start with Signet.** BarkMesh is experimental. Mainnet renewal remains unverified. Keep independent backups. If a send is uncertain, [check the original payment](docs/debit-recovery.md) before acting.

## What you need

| | Offline demo | Real radio pair |
| --- | --- | --- |
| Computer | One computer with a Unix-style shell | A dedicated x86-64 Linux PC or virtual machine |
| Software | Python 3.13 with SQLite. GNU Make is optional. | Bash, Python 3, OpenSSL and Docker with BuildKit and Compose v2.24.4 or later |
| Radios | None | Two compatible [Meshtastic](https://meshtastic.org/docs/hardware/devices/) radios connected by USB, set to the same region and modem preset |
| Network | None after download | Internet access and a trusted Tor SOCKS5 proxy for the gateway |

**Virtual machines work.** Our test VM had two CPU cores, 1–2 GiB of memory and a 16 GiB disk, with both radios passed through by USB. We have not measured the minimum.

**Raspberry Pi is not supported yet.** The station image pins an x86-64 package, so it will not build on ARM as it stands. We have not tested BarkMesh on a Pi.

**Both stations currently share one computer.** The [setup guide](docs/operate.md) covers a bench pair on a single host. Docker keeps Station A off the internet. Running the stations on separate computers is not documented yet.

### Set up two radios with an AI agent

For a fresh Signet pair, copy this into a coding agent with terminal access. You handle the hardware and keep the wallet details private. [Follow the steps yourself](docs/operate.md#connect-the-radios) or [try the offline demo](#try-it-offline) first.

<details>
<summary>Copy a Signet radio setup prompt for Claude Code, Codex or another terminal agent</summary>

```text
Guide me through setting up BarkMesh on Signet, one step at a time.
Use my checkout or clone https://github.com/PiHiker/bark-mesh.
Read AGENTS.md and docs/operate.md. Ask whether this is a new pair
or an existing setup. For an existing pair, stop before provisioning.

Check the Linux host and dependencies. Ask before installing anything.
Ask me to attach A's antenna, plug A in by USB and turn it on.
If I'm using a VM, guide me through USB passthrough. Wait for me to
confirm Linux sees A. Repeat for B and confirm two distinct devices.
Help me check the region, modem preset and pairing locally.

Keep Tor enabled. Walk me through setup, ./bm doctor and ./bm verify.
Explain each live step and wait for my approval before proceeding.
I'll handle private settings, wallet creation and unlock codes myself.
Finish with ./bm a probe. Stop at "Round trip verified", before funding.
```

</details>

### Get free Signet sats

Signet is a Bitcoin test network, and its coins have no monetary value. The offline demo needs none. For a real radio pair on Signet, get test sats from **[arkfaucet.com](https://arkfaucet.com/)**, a free faucet run by the BarkMesh maintainer.

1. On Station A, open **Ark ↗** and select **Receive address**, or run `./bm a receive-address`. Copy the fresh `tark1…` address.
2. At [arkfaucet.com](https://arkfaucet.com/), choose **Ark**, pick 500, 1,000 or 1,500 sats and paste the address.
3. Back on Station A, select **Check inbox** or run `./bm a check-external`. The sats arrive over the radio.

Use another device with internet access for step 2, since Station A has none. Never paste a Mainnet address into a faucet.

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

Thank you to the projects that make BarkMesh possible:

- [Second](https://second.tech/) for the [Bark wallet](https://gitlab.com/ark-bitcoin/bark) and its Ark tools, and Burak for first proposing the Ark protocol.
- [Meshtastic](https://meshtastic.org/) and its community for the open-source radio firmware.
- [The Tor Project](https://www.torproject.org/) for the network our gateway uses by default.
- [Go](https://go.dev/) for the TLS library behind our hybrid post-quantum key exchange.
- [jsQR](https://github.com/cozmo/jsQR), [uqr](https://github.com/unjs/uqr) and [Project Nayuki](https://www.nayuki.io/) for the QR code tools in the dashboard.

Our message packing draws on [SCHC header compression](https://www.rfc-editor.org/rfc/rfc8724.html) and the [Bech32](https://github.com/bitcoin/bips/blob/master/bip-0173.mediawiki) alphabet by Pieter Wuille and Greg Maxwell.

**Related work:** [BTC Mesh](https://github.com/eddieoz/btcmesh) and [Meshtastic Bitcoin Core Bridge](https://github.com/BTCtoolshed/MeshtasticBitcoinCore_Bridge) broadcast Bitcoin transactions over Meshtastic. [LOS Mesh](https://github.com/jvxis/brln-os-light/blob/master/docs/LOS_MESH.md) explores Lightning payments over mesh. These are independent projects with different designs.

BarkMesh is an independent community project. It is not affiliated with, sponsored by or endorsed by Second, Bark Technologies, Inc., the Meshtastic project or The Tor Project. All product names and trademarks belong to their owners.

[MIT license](LICENSE)
