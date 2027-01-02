# <img src="docs/mark.svg" width="42" height="42" alt=""> BarkMesh

[![Experimental project](docs/badges/status.svg)](SECURITY.md)
[![Offline checks](https://github.com/PiHiker/bark-mesh/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/PiHiker/bark-mesh/actions/workflows/ci.yml)
[![MIT license](docs/badges/license.svg)](LICENSE)
[![Stock Meshtastic firmware](docs/badges/firmware.svg)](#tested-meshtastic-firmware)
[![Gateway uses Tor by default](docs/badges/tor.svg)](docs/operate.md#1-choose-the-upstream-route)
[![Hybrid TLS 1.3 with X25519MLKEM768](docs/badges/tls.svg)](docs/privacy.md)

**Send and receive bitcoin when your internet connection goes down.** BarkMesh connects your wallet to a trusted gateway over encrypted LoRa using two radios running stock Meshtastic firmware.

[Bark](https://gitlab.com/ark-bitcoin/bark), the open-source wallet from [Second](https://second.tech/), keeps your keys and signs locally. Only the gateway needs internet access. It reaches Ark, a Bitcoin Layer 2 protocol, over Tor by default.

**[Try it offline](#try-it-offline)** · **[Set up two radios](docs/operate.md)** · [Lab results](docs/results/README.md) · [Privacy and trust](#privacy-and-trust)

[![Bark wallet over encrypted LoRa to a paired Tor gateway that reaches Ark. Mainnet Ark bench results with an illustrative Short Turbo range estimate.](docs/barkmesh-gateway.png)](docs/barkmesh-gateway.png)

## Initial Bitcoin Mainnet results

With two nearby radios, we [initialized a fresh Bark wallet over LoRa](docs/results/history.md#mainnet-wallet-initialization-over-two-radios), **received 21 sats and sent them back**. The gateway had no wallet.

We timed **eight separate Ark payments** on Short Turbo with stock Meshtastic **2.8.3 Alpha** as we tuned compression, proof caching and retries. Sends took **6.1–24.5 seconds**. The fastest send and receive reused cached proofs.

| What we timed | Results in trial order |
| --- | --- |
| Send · approval to local debit | 24.5 s, 15.6 s, 15.4 s, **6.1 s** |
| Receive · manual inbox check to verified credit | 51 s, 19 s |
| Receive · gateway alert to verified credit | ≈20 s, **≈6 s** |

Receive times exclude the wait for a check or alert. Sender timestamps were unavailable.

**[Mainnet Lightning](docs/results/README.md#mainnet-lightning-payments)** · In a separate test, Bark reported a 21-sat invoice as paid **24.91 seconds** after Station A submitted it. The 20-sat fee brought the total debit to 41 sats. A also verified three incoming Lightning payments.

**Compression before radio framing** reduced the [first funded inbox reply](docs/results/mainnet-proofs.csv) by **69%** (96,470 → 29,951 bytes). Reusing proof data cut a separate reply by **97%** (55,934 → 1,610 bytes).

[Trial settings and retries](docs/results/short-turbo-mainnet.csv) · [Earlier trials](docs/results/README.md#mainnet-ark-payments) · [Changelog](CHANGELOG.md)

### Tested Meshtastic firmware

<details>
<summary>Firmware builds, presets and frame sizes</summary>

| Firmware build | What we tested |
| --- | --- |
| `2.7.26.54e0d8d` | [Baseline transfers](docs/results/firmware-radio.csv) before the firmware upgrade |
| `2.8.3.65961e2` (Alpha) | [Medium Fast and Short Turbo comparison](docs/results/preset-radio.csv), then Short Turbo Mainnet payments with 219-byte frames and zero relay hops |

</details>

### Potential Short Turbo range

**Tested at close range only.** The [10–20 km (6–12 miles) estimate](docs/radio-tuning.md#short-turbo-range-estimate) assumes ideal conditions on a direct 915 MHz link with clear line of sight and little interference. Over flat ground, both antennas would need about 20 m (66 ft) of elevation for 10 km or 33 m (108 ft) for 20 km.

## Features

- **[Local dashboard](docs/payments.md)** for chat, payment requests, gifts, QR codes and a read-only monitor.
- **[Proof compression](docs/compression.md)** with delta encoding, cached proofs and selective fragment retries.
- **[Double-payment protection](docs/debit-recovery.md)** through a local journal. A lost reply never triggers an automatic resend.
- **[Wallet-free gateway](docs/operate.md#one-wallet-and-a-relay-only-gateway)** or **[two-wallet demo](docs/operate.md#two-wallets)**. B can relay A’s traffic and use its own wallet to pay A over the same radio link. A keeps its keys. [Separate Tor streams](docs/results/README.md#signet-with-separate-tor-streams) are optional.

| What works where | Signet (test bitcoin) | Mainnet (real bitcoin) |
| --- | --- | --- |
| Ark send and receive | Tested over radio | Small amounts tested over radio |
| [Renewal](#renew-funds-over-radio) | Tested over radio | Available, unverified |
| [Lightning invoices](docs/experimental-rails.md#lightning-on-signet) | Experimental, tested over radio | Three [receipts](docs/results/README.md#mainnet-lightning-receive) and one [send](docs/results/README.md#mainnet-lightning-send) tested over radio |
| [On-chain bitcoin](docs/experimental-rails.md#bitcoin-on-signet) | Experimental, tested over radio | Disabled |

## How the wallet reaches Ark

![Station A’s Bark wallet exchanges requests and replies with Station B over LoRa using hybrid TLS. The gateway connects to Ark for payments and Esplora for chain data over Tor and TLS.](docs/wallet-route.svg)

Bark signs locally on Station A and connects to BarkMesh over loopback. Only Station B needs internet access. It relays requests over Tor by default and can read them, but it cannot sign for A. [Protocol reference](PROTOCOL.md)

## Try it offline

Simulate a **10-sat payment from B to A** with Python 3.13 and SQLite. No radios, Docker, wallet setup or faucet required.

### Run it yourself

**1. Open a terminal** on the computer running your browser. Use a Unix-style shell. Already cloned? Run `make check` in the project folder. [No Git or GNU Make?](docs/setup.md#start-the-preview)

```sh
git clone https://github.com/PiHiker/bark-mesh.git
cd bark-mesh
make check
```

**2. Wait for `OK`**, then start the preview in the same terminal. [Troubleshoot a failed check](docs/setup.md#troubleshooting).

```sh
make preview
```

**3. Open [Chat](http://127.0.0.1:18780/)** and leave the terminal running. Click **Unlock**, enter the eight-digit `test code` from the terminal and click **Unlock** again. Keep the code private.

**4. Stay on Signet.** Both stations start with 1,000 simulated sats.

- On **Station A**, select **Request** → enter `10` → **Send request**.
- Switch to **Station B** → **Review & pay** → **Pay 10 sats**.
- Look for **✓ Verified** in Chat or the read-only [Monitor](http://127.0.0.1:18780/monitor). A should have **1,010 sats** and B **990**.

Press **Ctrl+C** to stop and clear the simulation. [Detailed setup](docs/setup.md)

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

## Renew funds over radio

Ark’s off-chain outputs (VTXOs) expire. Check the earliest expiry on Station A and approve **Renew funds** before the deadline. BarkMesh reports **Renewed** only after checking wallet history and confirming the replacement outputs expire later.

In a two-radio Signet test, opt-in [automatic renewal](docs/renewal.md#automatic-renewal-on-signet) replaced **nine outputs** and extended the earliest expiry by **135 blocks** in [about 13½ minutes](docs/results/history.md#automatic-renewal-over-two-radios), including two waits between checks.

**Mainnet renewal remains unverified.** Renewal needs the gateway and Ark server, and fees may apply. Plan a [recovery route](docs/renewal.md#manual-renewal-and-recovery) independent of the radio.

## Privacy and trust

Both stations authenticate with pinned certificates over TLS 1.3. **Hybrid post-quantum protection applies to the radio session’s key exchange.** Certificate authentication and Bitcoin signatures use classical cryptography. In Tor mode, requests fail if all configured proxies fail.

| Who | What they can see | What stays private |
| --- | --- | --- |
| Nearby radio observer | Node numbers, timing and packet sizes | Application messages travel inside encrypted radio sessions. |
| Trusted gateway | Relayed requests and replies, including mailbox activity. The gateway can delay or drop them. | The wallet keeps its signing keys on Station A. |
| [Tor relays](https://support.torproject.org/about-tor/how-tor-works/overview/) | An entry relay sees the Tor client’s IP. An exit sees the destination and traffic timing. | Upstream TLS protects the request contents from the exit. |
| Ark server | Requests it processes. It can link a mailbox read to later output registration. | With Tor enabled, the server sees the exit IP. The wallet signs locally. |

The demo runs both stations on one host. Its administrator is trusted, and an unlocked dashboard can authorize payments. [Full trust model](docs/privacy.md)

> [!WARNING]
> **Start with Signet.** BarkMesh is experimental. Mainnet renewal remains unverified. Keep independent backups. If a send is uncertain, [check the original payment](docs/debit-recovery.md) before acting.

## What you need

[Set up a Signet pair](docs/operate.md) on one dedicated Linux host with two USB radios. Docker keeps Station A off the internet.

<details>
<summary>Hardware, software and VM requirements</summary>

| | Offline demo | Real radio pair |
| --- | --- | --- |
| Computer | One computer with a Unix-style shell | A dedicated 64-bit Linux host or VM (x86-64 or ARM64) |
| Software | Python 3.13 with SQLite. GNU Make is optional. | Bash, Python 3, OpenSSL and Docker with BuildKit and Compose v2.24.4 or later |
| Radios | None | Two compatible [Meshtastic](https://meshtastic.org/docs/hardware/devices/) radios connected by USB, set to the same region and modem preset |
| Network | None after download | Internet access and a trusted Tor SOCKS5 proxy for the gateway |

**macOS.** Try the offline demo in Terminal with Python 3.13 and SQLite (`make check`, then `make preview`). For real radios, see [Linux VM setup on a Mac](docs/operate.md#using-a-mac).

**Virtual machines work.** Our test VM had two CPU cores, 1–2 GiB of memory and a 16 GiB disk, with both radios passed through by USB. We have not measured the minimum.

**Raspberry Pi 4 or 5 (experimental).** Use 64-bit Raspberry Pi OS (`aarch64`). The pinned base images and Python wheels include ARM64 builds. Native CI and physical Pi radio tests are pending.

</details>

### Set up two radios with an AI agent

<details>
<summary>Copy a Signet radio setup prompt for Claude Code, Codex or another terminal agent</summary>

For a fresh Signet pair. You handle the hardware and keep wallet details private. [Connect the radios yourself](docs/operate.md#connect-the-radios).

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
