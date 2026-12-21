# BarkMesh

**Send and receive off-grid Bitcoin payments over Meshtastic with a Bark wallet.** In Gateway mode, Station A can sign payments locally and renew Ark funds over a two-way radio link. Only Station B needs Internet access. It relays selected requests to Ark and Esplora and sends the replies back over the mesh.

The **BarkMesh Relay Protocol** packs wallet messages into small radio packets, acknowledges fragments and recovers from packet loss. Both stations require mutually authenticated **hybrid TLS 1.3**. Internet traffic uses Tor by default. The gateway can read relayed requests, so choose a gateway you trust.

[Start here](docs/setup.md) · [AI setup](docs/setup.md#using-an-ai-assistant) · [Try the preview](#try-the-preview) · [Run the gateway](#run-the-gateway) · [Lab results](#lab-results) · [How compression works](#how-compression-works) · [Renew funds](#renew-expiring-funds) · [Changelog](CHANGELOG.md)

> **Experimental. Start with Signet.** Mainnet uses real bitcoin and has only been tested in simulation. Keep an independent recovery and maintenance plan.

## Quick start

From the repository root with Python 3.13 and GNU Make, run the offline check and start two simulated stations.

```sh
make check
make preview
```

Open [Chat](http://127.0.0.1:18780/) and enter the code printed in your terminal. [Request 10 simulated sats](docs/setup.md#verify-your-first-simulated-payment) and check both balances. Press **Ctrl+C** to stop. [Python-only instructions](#try-the-preview) work without Make.

## Gateway mode and Mesh mode

<p align="center">
  <a href="docs/gateway-route.svg"><img src="docs/gateway-route.svg" width="588" alt="In Gateway mode, Station A at an off-grid cabin reaches Ark by radio through Station B. In Mesh mode both wallets reach Ark independently. Both modes require hybrid TLS 1.3 over Meshtastic and use Tor by default for Internet access."></a>
</p>

## Lab results

**Latest Signet check.** On two physical radios using Medium Fast, an 11-sat payment from the off-grid wallet to the gateway verified in **24 seconds**. The return took **22 seconds**. Both balances reconciled with zero radio retries. [Payment and mailbox measurements](CHANGELOG.md#signet-payments-after-the-compression-update)

**The first Long Fast return took about 4½ minutes.** Later, the median for that same B → A direction was 115 seconds on Long Fast and 25 seconds on Medium Fast. These runs span changes to the software, payloads and radio preset.

[![The first Long Fast return took about 270 seconds. An early pair took about 200 seconds from A to B and 240 seconds back. Later Medium Fast medians were 39 and 25 seconds respectively.](docs/results/evolution.svg)](docs/results/evolution.svg)

The early times are estimates from bench notes. The first A → B send needed recovery, so it has no timing bar. [Early observations](docs/results/early-payments.csv) · [How the measurements differ](CHANGELOG.md#early-gateway-timings)

### The 18 timed transfers

**In the original sample, all 14 Medium Fast payments verified in under a minute.** With two radios close together on a bench, the median was **37 seconds** on Medium Fast and **112.5 seconds** across four Long Fast payments. Two returns in the [later renewal trials](#payments-during-renewal-testing) took longer than a minute.

The first two Long Fast runs used a two-packet window and separate acknowledgements. The other two Long Fast runs and all 14 Medium Fast runs used a four-packet window with combined acknowledgements enabled. Output history and retries also varied, so the comparison cannot isolate the effect of the preset.

[![Offer to verification times for all 18 Signet transfers. The four Long Fast runs took 99 to 120 seconds. The 14 Medium Fast runs took 16 to 55 seconds.](docs/results/payments.svg)](docs/results/payments.svg)

Each bar starts when the sender creates an offer on an already paired link. It ends when both stations have verified the transfer. The dashboard timer starts later, at submission to Bark. [All 18 measurements and retries](docs/results/payments.csv) · [Timing method](CHANGELOG.md#payment-timing-over-two-radios)

**Pairing took 30 transmissions with zero retries.** With a four-packet window, A paired in 27.0 seconds and B in 25.3 seconds. [Compare the two pairing sessions](CHANGELOG.md#pairing-with-wider-windows).

**Funded Signet tests.** Across two physical radios, a mesh-only wallet collected incoming funds, verified an outgoing Ark debit and completed an approved delegated renewal. Bark found spendable replacements with an earliest expiry **108 blocks later**. [Read the Signet observations and timing limits](CHANGELOG.md#funded-signet-tests).

### Payments during renewal testing

**Mesh-only Station A automatically renewed nine Signet outputs through B.** The earliest expiry moved **135 blocks later**. A verified the replacements after about 13½ minutes, including the wait between status checks.

[![Four more Medium Fast payments. A to B took 26 and 22 seconds. B to A took 67 and 61 seconds.](docs/results/renewal-payments.svg)](docs/results/renewal-payments.svg)

Both stations verified all four 11-sat transfers and their balances reconciled. Neither radio retried a packet during the payment windows. Both returns missed the one-minute target. A separate recovery mailbox update failed during the 61-second return. [Four measurements](docs/results/renewal-payments.csv) · [Renewal results and recovery caveat](CHANGELOG.md#automatic-renewal-over-two-radios)

### Compression on the bench

**Four messages in one mailbox reply.** Two physical Meshtastic radios exchanged the same synthetic batch twice. With matching history, compact encoding cut the reply from **49 data packets to 6**. Station A verified every byte in **9.77 seconds**, down from **73.38 seconds**. These times cover one mailbox read. [See the radio measurements](CHANGELOG.md#compact-replies-over-two-radios).

Savings depend on what the stations already know. In the [offline comparison of four batch sizes](CHANGELOG.md#compact-mailbox-replies), a single receipt shrank from 335 to 285 bytes and still took two packets.

**ArkFaucet to A.** In a separate test on physical radios, A verified a 500-sat Signet credit in **33 seconds**. Its registration fit in 34 bytes. This run used the earlier software, before the new compression tests. [Timing and renewal checks](CHANGELOG.md#arkfaucet-to-station-a).

**Protocol v3 comparison.** We sent the same synthetic messages through two physical radios using both encodings in one encrypted session. The receiver reconstructed every byte.

| Message on the radio | v2 → v3 payload | Data packets | Fewer packets |
| --- | ---: | ---: | ---: |
| Round status reply after the gateway lost its cached copy | 3,072 → 300 B | 17 → 2 | **88%** |
| Registration request with a received output and previously registered change | 772 → 36 B | 5 → 1 | **80%** |

These counts cover one direction of each exchange. The status sample used repeating bytes. Savings vary with the data and the session history. [All five exchanges](CHANGELOG.md#two-radio-compression-comparison) include elapsed time, acknowledgements and retries. No funds moved during this comparison.

## What travels over the radio in Gateway mode?

Imagine paying Station B from an off-grid cabin. Station A has a Bark wallet and a Meshtastic radio, but no Internet connection.

1. **Ask for an address.** A sends the offer over Meshtastic. B's wallet returns a fresh Ark address.
2. **Sign locally.** A's [Bark](https://gitlab.com/ark-bitcoin/bark) wallet prepares the payment. Its Ark and chain clients talk to adapters on loopback.
3. **Cross the radio link.** BarkMesh packs the allowed requests, encrypts them with hybrid TLS and splits them into acknowledged radio packets. B forwards the requests to fixed upstream services.
4. **Bring the answer back.** A receives the cosigning and delivery responses through the mesh. The dashboard checks the two wallets' histories for a matching debit and receipt.

The same path can carry mailbox reads, registration of received outputs, selected Bitcoin chain queries and delegated round requests. A two-way link is essential. If B loses Internet access, the stations can still chat while paired. Wallet operations requiring Ark must wait.

### Request a payment from the mesh-only station

1. On **Station A**, choose **Request**, enter 1–100 sats and select **Send request**. A sends a fresh Ark address, amount and deadline to B over the encrypted radio link.
2. On **Station B**, select **Review & pay**. Check the station, amount, network and time remaining. Only **Pay** authorizes a debit. The request expires in 15 minutes.
3. A checks its Ark mailbox through B. **Paid · waiting for receipt** means B has verified its debit. **✓ Verified** appears after A also finds the matching successful credit.

Once B has received the request it can pay while A is off the air, provided B can reach Ark. A needs the radio link again to collect. If delivery is uncertain, **Resend request** reuses the original address, ID and deadline. If B already paid, **Check receipt** checks for that payment even after the approval deadline. Never create a second request to recover a missing receipt.

Each new peer payment requires an unused destination. Before paying, the sender checks local Bark history and records the result with the reservation. A single debit can verify only one payment. If Bark confirms that the exact debit failed or was canceled, the reservation clears and that payment stops blocking renewal. A timeout alone leaves it unresolved. **Do not resend.** An older unresolved send without a movement ID or a recorded destination check needs manual review.

**Signet operator recovery.** After a lost reply, inspect both histories and run `./bm a sync` on the paying station (use `b` if B paid). If the result is still uncertain after ten minutes, review the full payment ID in `./bm a status`. Only after manual review, `./bm a peer --abandon FULL_ID` can clear local tracking for an unbound payment with a recorded preflight check. It checks for late success, requires terminal wallet history and verifies that the destination is still unused. It cannot cancel a payment or rule out later settlement. Never use it to authorize a replacement payment.

The same flow is available from a terminal. These Signet examples use the full ID returned by the first command. Verify the request on B before approval.

```sh
./bm a request 42 15
./bm b status
read -r -p 'Full request ID to approve on Station B? ' request_id
./bm b approve "$request_id"
./bm a check-receipt "$request_id"
```

### Pay a Signet wallet outside the radio pair

Select **Station A → Ark ↗** on the unlocked dashboard. Paste a Signet `tark1…` address, enter an amount and choose **Review send**. Compare the entire address with the recipient's copy before confirming. Station A signs locally. B carries the supported Ark operations over its configured upstream route. The recipient needs a compatible Ark wallet on the same server and network. They need no radio or BarkMesh account.

For an incoming payment, select **Receive address**, copy the address and give it to the sender. Use a fresh address for each payment. After they pay, select **Check inbox**. Keep the radio connected while Bark downloads the mailbox and registers the outputs. The monitor shows the last external transfer separately from payments between the two stations.

The browser limit is 100 test sats and the CLI limit is 500. These actions are Signet only. The single-use review lasts five minutes. A verified debit means the sender's wallet recorded success. Only the external recipient can confirm collection. If a reply is lost, check the existing payment before authorizing another send.

After a timeout, use **Check inbox** and review both sides if possible. If Bark returned no movement ID, a Signet operator can run `./bm a external --abandon` after ten minutes. The command checks the mailbox, the destination and pending history again. It refuses ambiguous history and records a late success if found. Clearing tracking cannot cancel a payment or rule out delayed settlement. Never use it to retry a send.

```sh
./bm a receive-address
./bm a check-external
read -r -p 'Recipient Signet address? ' recipient
./bm a review-send "$recipient" 11
# Compare the destination and amount, then enter the returned ticket.
read -r -p 'Review ticket? ' ticket
./bm a confirm-send "$ticket"
```

External destinations and review tickets stay out of the monitor. Keep them private. The gateway still sees relayed Ark requests and the owner of the shared Docker host controls both stations.

### Two wallet modes, one radio security policy

**Hybrid TLS 1.3 is mandatory for all BarkMesh application traffic in both modes.** There is no downgrade to a Meshtastic-only session.

| Wallet mode | Station A | Station B | What crosses the mesh |
| --- | --- | --- | --- |
| **Gateway** | Loopback and radio only | Radio and upstream access | Chat, offers, addresses, receipts and A's supported wallet requests and replies |
| **Mesh** | Own upstream access | Own upstream access | Chat, offers, addresses and payment notices |

Mesh mode uses the `direct` wallet profile in `./bm network`. The name means each wallet has its own route to Ark. It still uses Tor by default. Only `BM_EGRESS=direct` disables Tor.

Both modes check the pinned Meshtastic peer, require PKI-encrypted radio packets and authenticate both TLS endpoints with separate certificates. TLS uses hybrid X25519MLKEM768 key agreement. Certificate authentication uses Ed25519. Bitcoin and Ark signatures remain classical.

The upstream route is a separate choice. **Tor is the default** for public Ark and Esplora endpoints. Both wallet modes can use it. The gateway terminates the radio TLS session and can see relayed requests, so choose a trusted gateway. Signing material stays with the local wallet. The two containers in this demo share a host, whose administrator remains trusted.

The radio link is peer-to-peer. Payments and renewals require the Ark server. A gateway can delay responses, omit information or misreport chain height. Tor cannot hide A's relayed requests from B. The unlocked demo dashboard controls both wallets. BarkMesh currently accepts Ark destinations only. Lightning invoices and on-chain sends are outside the supported payment flow.

## Try the preview

No radios, Docker, wallet files or Internet connection are needed. Use Python 3.13 from the project root.

```sh
PYTHONPATH=app PREVIEW_GATEWAY=1 python3 test/preview.py
```

Open [Chat](http://127.0.0.1:18780/) and use the one-time code printed in the terminal. The preview uses simulated balances. Select Signet or Mainnet to switch between independent demo wallets. Select **View route** on a phone or expand the diagram on a larger screen. The [monitor](http://127.0.0.1:18780/monitor) shows both sides.

| Try it | What to expect |
| --- | --- |
| Chat | Switch from A to B to read the incoming message. |
| Send | B returns an address. A pays and both histories provide receipts. |
| Request | A requests sats over the mesh. B reviews and pays. A checks the receipt. |
| Gift | A offers an amount. B chooses **Pick up** before it expires. |
| Renew funds | Review the amount and earliest expiry before delegating a round. |

A gift is an expiring offer. The sender must still be available and funded at pickup. No bearer secret or pre-funded voucher is broadcast. Use `PREVIEW_PROGRESS=1` for a sample transfer in flight. Omit both preview flags for two independently connected simulated wallets.

## Run the gateway

**For a fresh Signet pair.** For existing stations, follow the [upgrade notes](CHANGELOG.md#upgrade-notes) and preserve the original configuration and identities.

Use a dedicated Linux host with Bash, Docker BuildKit, Docker Compose v2.24.4 or later and two compatible Meshtastic radios. Both radios must know each other's public identity, support PKI and use compatible regional and modem settings. Follow local radio rules. The example uses serial group 20. Adjust it to match your host.

### 1. Choose the upstream route

```sh
umask 077
test -e .env || cp .env.example .env
```

Set the two local USB paths in `.env`. Use one of the following upstream policies.

| Setting | Behavior |
| --- | --- |
| `BM_EGRESS=tor` | Set `TOR_SOCKS` to a comma-separated list of trusted private IPv4 and port pairs, each in `IP:port` form. Tor resolves the public destination. Failure stops the request if no configured proxy succeeds. |
| `BM_EGRESS=direct` | Explicitly allow the broker to contact public services and resolve their names directly. This removes Tor privacy. Hybrid radio TLS stays mandatory. |

Use actual Tor SOCKS5 services on a trusted private network. A generic SOCKS proxy does not guarantee a Tor exit. The broker never retries an established application stream on a different proxy. Wallet containers have only loopback interfaces. Fixed local listeners carry the original TLS streams over Unix sockets to the broker. Only the broker receives the proxy list.

### 2. Prepare fresh Signet wallets and transport identities

Start with both wallets using their own upstream connections to initialize the demo. The `direct` wallet profile means Mesh mode. It keeps the Tor default unless you explicitly change `BM_EGRESS`. Run `./bm compose` for all Compose operations so the selected network and profile stay consistent.

```sh
./bm network signet direct
sudo install -d -m 0700 -o 10001 -g 10001 data/{a,b}/{wallet,state,report} data/transport
./bm compose build broker station-a
docker run --rm --network none --read-only --cap-drop ALL \
  -v "$PWD/data/transport:/pair" --entrypoint /usr/local/bin/mesh-tls \
  barkmesh-gateway:trial provision /pair
./bm compose up -d --no-build bark-a bark-b
./bm compose run --rm --no-deps -T station-a identify.py
./bm compose run --rm --no-deps -T station-b identify.py
```

Provision once. Never overwrite an existing pair. Enter each radio's own node number and public identity fingerprint in `NODE_A`, `PIN_A`, `NODE_B` and `PIN_B` in `.env`. Compose supplies the opposite pin to each peer. Keep the output private. Close other serial applications.

Run **`./bm doctor`** before starting the stations. It requires Python 3 and OpenSSL on the host. It checks Compose, device paths, the format of the two radio identities, public certificate dates and cross-pinning, and whether the configured proxies accept a SOCKS5 handshake. It never opens a wallet, reads a private key or transmits on the radios. It cannot verify the Tor exit or the actual radio identities.

In Tor mode, the setup check warns if only some proxies respond and fails if none respond. It prints counts only. A missing OpenSSL installation is reported separately from certificate expiry.

Create two **new, empty Signet wallets only**. Skip these commands for existing wallets.

```sh
./bm compose run --rm --no-deps -T station-a -c 'from bark import Bark; Bark().create()'
./bm compose run --rm --no-deps -T station-b -c 'from bark import Bark; Bark().create()'
```

Optional Signet funding is available through `fund.py --request-1000-signet` in place of the Python command. This requests funds from [ArkFaucet](https://arkfaucet.com/) and discloses a new test address to the service. Check wallet history after an uncertain result. The faucet is disabled on Mainnet.

### 3. Give A a radio-only route

Finish pending actions before switching. The gateway overlay removes A's upstream listeners, points its Ark and Esplora clients at local adapters, and waits for a fresh authenticated radio link before starting Bark A.

```sh
./bm compose down
./bm network signet gateway
./bm compose up -d --no-build
./bm verify
./bm demo
```

Open [Chat](http://127.0.0.1:8780/) or the [read-only monitor](http://127.0.0.1:8780/monitor) on the host. The one-time code lasts five minutes and opens a one-hour session controlling both stations. The monitor displays balances and activity while locked. Keep the dashboard on loopback.

Expand the route to see Mesh or Gateway mode, radio retries and reconnections. The dashboard accepts only loopback Host names. For remote administration, use a trusted tunnel and open the dashboard through localhost.

`./bm status` prints both stations' latest dashboard reports, including their ages, traffic, signal and recorded renewal expiry. It makes no radio or wallet calls. A stale balance or historical renewal record cannot establish today's spendable balance or earliest expiry. Use `./bm a status` only when a fresh wallet check is needed. It may generate radio traffic.

The **pending debits** count covers the entire journal, even when recent activity fills the screen. An oversized packet warning means the receiver ignored frames larger than its configured limit. Check that both stations use the same `BM_FRAME_BYTES` and run `./bm doctor`.

To time a round trip, run `./bm a probe` once and look for **Round trip verified** in the radio log. The elapsed time includes station processing and radio retries. The peer limits probe replies to one every 15 seconds. A probe checks the link between stations and makes no Ark request.

`./bm verify` checks local isolation, configured routing and link freshness. It cannot confirm a Tor exit or prove a payment settled. Check both histories after a send. A progress bar tracks acknowledgements for the current record.

**Payment timing.** After both histories agree, Chat and the expanded monitor entry show elapsed seconds from the payer submitting to Bark until both stations recorded verification. This includes any recovery delay. Pairing, negotiating an address and waiting for approval happen before this timer starts. The demo uses one host clock. Clock differences between separate hosts can skew the result. Simulations and older transfers without a start time omit the measurement.

### 4. Choose a network

Signet is the default. The preview selector switches simulated networks immediately. On a deployed station the selector shows the host commands for a controlled switch. The browser cannot restart wallets.

Run `./bm network` to see the selected configuration. With the stack stopped, `./bm network signet gateway` selects test funds and `./bm network mainnet gateway` selects real bitcoin. The `direct` wallet profile is available for each network and still uses hybrid TLS. Mainnet requires separate initialization under `data/mainnet/`, including fresh transport identities. The software checks the wallet network and address prefix and rejects mismatched radio messages.

**Do not rely on this experimental build for long-term custody.** Verify the wallet version, server policies, fees, backups and recovery independently. The demo limits browser payments to 100 sats and CLI payments to 500 sats. Mainnet sends, gifts, approvals and renewals require an additional confirmation.

The Mainnet profile has passed isolated tests with simulated wallets and upstream services. The physical tests used Signet only. The browser confirmation is part of a shared demo and cannot enforce independent approval by two people.

### Transport certificate maintenance

The radio TLS certificates last one year. Run `./bm doctor` periodically. It warns when less than 30 days remain. Before the pair expires, finish pending work and stop both stations. Provision a new pair in a fresh directory and keep the old pair together for rollback. Replace both transport directories together while stopped. Keep the wallet and journal directories unchanged. Run the setup check again before starting and verify pairing afterwards.

| Network | Wallet, state and report directories | Paired transport directory |
| --- | --- | --- |
| Signet | `data/{a,b}/{wallet,state,report}` | `data/transport` |
| Mainnet | `data/mainnet/{a,b}/{wallet,state,report}` | `data/mainnet/transport` |

## Renew expiring funds

An Ark output (VTXO) has a deadline. **Checking the mailbox does not extend it.** A refresh replaces expiring outputs through an Ark round.

**By default you start a renewal with Renew funds.** On Signet, mesh-only Station A can also schedule future renewals for you. In both cases A signs locally, B relays the request and the Ark server runs the round. **Reconnect and verify completion before the original expiry.**

### Automatic renewal on Signet

To authorize recurring delegated refreshes and any associated Signet fees, set the following in the operator's local `.env` before starting the Gateway profile.

```dotenv
BM_AUTO_RENEW_SIGNET=1
```

The default is `0` so upgrading an existing station cannot silently authorize recurring requests or fees. Apply the change when recreating the station with the updated build. [Preserve the existing wallets, journals and pairing](CHANGELOG.md#upgrade-notes). The setting applies only to Station A in Signet Gateway mode. Mainnet retains explicit approval for each renewal.

1. After the wallet and radio are ready, A checks spendable outputs and existing rounds. It skips scheduling while a payment is unresolved or a manual review is open.
2. For uncovered outputs, A requests a round **24 blocks before their earliest expiry**. This follows Bark's [Signet defaults](https://gitlab.com/ark-bitcoin/bark/-/blob/bark-0.9.3/bark/src/config.rs#L488-491). Inside that window it requests the next round. An expired output stops automatic submission.
3. Open the monitor or run `./bm status` to see the scheduled block and expiry. **Scheduled** means Bark reports a future round. A future schedule leaves the inputs spendable until a check is due or the round starts. After a spend, A reconciles the old schedule before requesting coverage for change.
4. **Partial** shows how many outputs have a future round. A small remainder may need to share a round with a larger output. A keeps checking the earliest expiry and avoids repeating the same request. Check coverage again after a payment. If the deadline approaches with any outputs uncovered, arrange maintenance before expiry.
5. **Renewed** means A found the successful refresh in wallet history and verified spendable replacements with later expiry. A lost reply leads to a status check. An ambiguous outcome pauses new submissions. Review the existing round before taking action.

After Bark rejects an automatic plan, A can plan again when new inputs arrive. It never retries an unchanged rejected set. If an operator cleared an uncertain automatic request, A waits for successful history showing that all its original inputs were spent before it considers a new set. Manual requests remain under operator control.

Set the flag back to `0` and recreate the station to stop new automatic requests. A continues tracking previously submitted rounds. Disabling the setting cannot cancel a server request.

[Bark introduced scheduled delegation in 0.9.1](https://second.tech/docs/changelog). Gateway mode keeps A on [manual sync](https://gitlab.com/ark-bitcoin/bark/-/blob/bark-0.9.3/bark/src/config.rs#L137-145) to control radio traffic. BarkMesh sends the optional `height` to [Bark's delegated refresh endpoint](https://gitlab.com/ark-bitcoin/bark/-/blob/bark-0.9.3/bark-rest/src/api/v1/wallet.rs#L943-995). A checks local inventory about every five minutes while connected. Distant schedule checks can be up to an hour apart. Pending rounds use five-minute checks.

**Test scope.** [Two physical radios on Signet](CHANGELOG.md#automatic-renewal-over-two-radios) verified automatic renewal in the next available round. After four payments, Bark reported all four current outputs scheduled for a future round. Execution at that target block still needs verification. [Simulated tests](CHANGELOG.md#scheduled-renewal-tests) also cover reconnects and lost replies.

### Manual renewal and recovery

**Plan for recovery.** Manual sync also stops Bark from advancing a unilateral exit automatically on A. The radio relay cannot broadcast an exit. Arrange a trusted maintenance connection and verify your recovery procedure before using this setup.

| Operator command | Effect |
| --- | --- |
| `./bm a sync` | Collect incoming mailbox messages. |
| `./bm a refresh-info` | Inspect spendable outputs, their earliest expiry and the chain height, or show the tracked request. |
| `./bm a refresh --delegate-all` | Ask Bark to register all reviewed spendable outputs for a delegated round. Fees can reduce the amount. |
| `./bm a refresh-status` | Check the existing round and verify the replacement outputs against wallet history. |
| `./bm a refresh --abandon` | Clear local tracking of an uncertain request only after Bark verifies that all original outputs remain free. |

For a manual renewal, use **Renew funds** in Chat to review the current set before approval. The approval expires after five minutes and is invalidated if the outputs change. Delegating lets the Ark server carry the participation through the round. Bark validates the result and finishes the exchange locally. The link must be available for follow-up checks.

BarkMesh saves the request before submitting it and checks pending work periodically. A lost reply leads to reconciliation. **Renewed** requires matching successful refresh history and later-expiring, spendable replacements. Review uncertain results manually. The gateway does not implement interactive round streaming or guarantee completion before expiry. Individual relay messages are limited to 16 KiB.

For the [Esplora transaction lookup](https://github.com/bitcoindevkit/rust-esplora-client/blob/v0.12.3/src/async.rs#L294-L297) that [Bark uses for funding confirmations](https://gitlab.com/ark-bitcoin/bark/-/blob/bark-0.9.3/bark/src/chain.rs#L704-722), A checks the transaction ID and confirmation fields. A confirmed transaction requires fresh reads of the chain tip and the block ID at the reported height. These checks can detect inconsistent replies. They still rely on B and cannot prove inclusion independently. The chain relay is read-only and cannot rebroadcast a missing transaction.

| Result | What to do |
| --- | --- |
| **Expired** during renewal preview | Even one expired output blocks approval for the whole set. Check the wallet and recovery options over a trusted maintenance connection. Review the outputs again after sync. BarkMesh never silently drops an expired input from your approval. |
| **Expired** after a completed round | Verify the wallet and the chain height independently. The station stops polling that completed round. It checks current spendable funds before a new payment and refuses while expired outputs are still selectable. |
| **Chain height moved backwards** | Keep spending paused. Check the chain source and run `refresh-status` again when the reported chain catches up. |
| **Funding transaction too large** | The transaction JSON exceeded 256 KiB or its packed response exceeded 16 KiB. Sync the existing round in Bark over a trusted maintenance connection before expiry. Run `./bm a refresh-status` again to check for verified replacements. Keep the journal and do not resubmit the request. |

While a renewal is pending or uncertain, the station pauses outgoing payments. A gift claim or payment request from the other station can expire during that pause. Finish time-sensitive transfers before renewing.

The monitor reads local reports. On the mesh-only station, background balance reads and pending renewal checks each wait five minutes after the previous check completes. Chat and probes do not request balances. Payments, recovery, manual checks and changes to a round can require earlier reads. One check can involve several chain queries and many radio packets. B checks its own wallet over its upstream connection.

Run `refresh-status` first. If the state stays in `review`, the operator can use `refresh --abandon` after checking the wallet. This checks rounds, movement history and the spendable amounts and expiries again. It cannot cancel a server round or submit a new one. If the movement history is incomplete or the result remains ambiguous, preserve the journal and investigate. Mainnet requires the additional `--confirm-mainnet` flag.

## How compression works

BarkMesh packs messages **before encryption**. On the default link a 154-byte payload spills into a second packet. Saving even one byte at that boundary saves a transmission and normally an acknowledgement.

| What the stations know | What crosses the link |
| --- | --- |
| Both remember the same payment outputs | One byte per selected output plus a full SHA-256 digest and a compact header. In v3, one list can combine mailbox outputs and previously registered change. B restores the original order and checks the digest before forwarding. |
| A and B remember the same recent registrations | An eight-byte hint lets B check for matching history. With compact mailbox support on both stations, B can compress up to four payments together. Earlier peers retain the single-payment format. Mixed notices travel unchanged. |
| A includes a digest from the last round check | B asks Ark again. An identical answer needs only a short confirmation. For a small change, B can use the previous reply as a DEFLATE dictionary and include a digest of the new reply. |
| B has lost the previous round reply | v3 can send an independent raw DEFLATE stream even when A supplied a digest. Selected Ark lookup and cosigning replies can also use fresh streams. Compression must save at least one data fragment. |
| Bark needs a transaction confirmation | B packs binary identifiers separately from the JSON structure. It can bundle the current chain height and block ID with the reply, saving two radio round trips. |

**Shared history cut mailbox reply sizes by 89.3% to 91.7%** compared with ordinary compression on four Signet receipts. The gateway encoded each reply both ways and sent the smaller payload. A verified the reconstructed reply. Payments without matching history may see no savings.

[![Mailbox replies for four transfers to A. Payloads of 4,004 to 5,378 bytes fell to 427 to 449 bytes, an estimated three data packets each.](docs/results/mailbox.svg)](docs/results/mailbox.svg)

[Reply sizes in bytes](docs/results/mailbox.csv) · [Packet estimates and limits](CHANGELOG.md#payment-timing-over-two-radios) · [Regenerate the charts](CHANGELOG.md#reproduce-the-charts)

BarkMesh can split a DEFLATE stream into blocks around repeated output data. This lets the compressor handle new bytes separately. It keeps the split only if it saves a whole packet. A separate setting handles messages that spill 64 bytes or less into the last packet. [Reproduce both comparisons](CHANGELOG.md#checking-packet-boundaries).

References last only for the authenticated session. A missing or mismatched output reference fails verification. The receiver limits decompression and restores the original bytes. [Reproduce the offline comparisons](CHANGELOG.md#reproduce-the-results) with synthetic inputs.

## What fits in a radio packet?

Open the dashboard route for packet counts, total transmitted and received bytes, retries and the last received signal for each station. The counts cover the active link session. The timer above the progress bar measures the current wallet call. A single payment may require several calls.

A 200-byte packet leaves 153 bytes for one application payload after the fragment header, application framing and an unpadded TLS record. A synthetic address request fell from 184 bytes to 107. A mailbox read fell from 166 to 153. Both went from two data packets to one.

Payment offers and notices use 27 bytes instead of 52. Reusing a recent registration brought one related output down from five data packets to four. The receiver checks the reconstructed bytes against a full SHA-256 commitment. Upgrade both stations together for the new encodings.

**Experimental grouped acknowledgements.** The default `BM_ACK_WINDOW=1` acknowledges each packet. After upgrading both stations, try `BM_ACK_WINDOW=2` in `.env` before starting. Values 3 and 4 are also available. Each station sets its own send window and can receive all supported widths. Expand the route to see the settings. With the default 200-byte frames, pairing acknowledges each fragment individually. Once paired, a single acknowledgement can report up to four received fragments and identify gaps. A lost acknowledgement triggers a one-fragment probe. Only the encrypted fragments are retried.

**Larger encrypted frames.** Use `BM_FRAME_BYTES=208` on both stations to test a 161-byte single-packet application budget. The first ClientHello fragment travels alone. The remaining handshake fragments use the configured window of one to four packets. In simulation, increasing the window from two to four reduced pairing from 35 transmissions to 30. Two physical radios also paired in 30 transmissions with a window of four. Pairing is separate from payment timing. Check that both radios deliver full-size PKI frames. If either end fails to pair, return both to `BM_FRAME_BYTES=200`. Keep peer pinning and encryption enabled.

**Combine acknowledgements with replies.** After rebuilding the TLS helper, set `BM_PIGGYBACK=1` on both stations. When the next reply is ready quickly, its radio header can also acknowledge the last incoming fragment. Otherwise the station sends a separate receipt. The expanded route counts combined acknowledgements for this session. The feature defaults to off and requires both peers to negotiate support.

The [timing trial](CHANGELOG.md#payment-timing-over-two-radios) used `BM_FRAME_BYTES=208`, `BM_ACK_WINDOW=4` and `BM_PIGGYBACK=1`. The [Meshtastic modem preset](https://meshtastic.org/docs/configuration/radio/lora/) is a separate radio setting. BarkMesh leaves it unchanged. Match both radios and check link reliability at the intended distance before choosing a faster preset.

On a simulated link, a 15-fragment mailbox reply took **19 total packets instead of 30** with a window of four. This counts the reply and radio acknowledgements only. Actual payment times depend on signal, radio buffering, other traffic and how quickly the wallets verify the payment. Compare retries and verified times on your test pair before choosing a window.

**Upgrade both stations together**, including the TLS helper. The peers negotiate BarkMesh v3 during the hybrid TLS handshake. A previous helper can negotiate v2, but older gateways may lack the new chain queries. Check the negotiated version in the route details. [See the upgrade steps](CHANGELOG.md#upgrade-notes).

When the receiver has 32 queued events, v3 pauses new chats and offers at the sender. Replies and existing payment messages can still pass. New work resumes at 16 events. If a burst fills all 64 slots, the station closes the session and reconnects. Queued events survive a reconnect within the running process. Check payment history before acting on an interruption.

The gateway can also send an Esplora block header in one 80-byte payload. Station A reconstructs the hexadecimal response and checks the header against the requested block ID, even when the gateway sends the full text. This check cannot establish that the gateway reported the correct chain tip. Matching Ark handshake and server information requests can reuse replies for up to ten minutes within a session. This cache does not apply to round status or chain reads.

## Privacy and scope

Keep `.env`, `data/`, backup files, device output, logs, screenshots and unlock codes out of source control. Use the synthetic preview for demonstrations. [Meshtastic packet headers](https://github.com/meshtastic/meshtastic/blob/master/docs/about/overview/mesh-alg.mdx) can expose node numbers. Review the radios' location, NodeInfo and MQTT settings. Tor protects the configured upstream route. It cannot hide radio activity.

BarkMesh is an independent project. Related work includes [LOS Mesh](https://github.com/jvxis/brln-os-light/blob/master/docs/LOS_MESH.md) for Lightning workflows and [Meshtastic Bitcoin Core Bridge](https://github.com/BTCtoolshed/MeshtasticBitcoinCore_Bridge) for transaction broadcast. BarkMesh focuses on carrying a locally signing Bark wallet's two-way Ark operations over radio.

## Tests

For a quick check, run `make check` with Python 3.13 or `make test-ui` with Node.js. For the full suite, use Go 1.26, Python 3.13 with pip and Protobuf, OpenSSL, Node.js, Docker Compose v2.24.4 or later and the pinned Linux x86-64 wheels. The radio tests use temporary identities and simulated serial queues.

```sh
mkdir -p output
(cd gateway && CGO_ENABLED=0 go build -o ../output/mesh-tls .)
python3 -m pip install --target output/relay-libs --only-binary=:all: --require-hashes -r gateway/requirements.txt
./bm test
```

`./bm test` runs the offline suite, checks the generated charts, prints the compression measurements and validates all four Compose combinations. The separate `SIGNET_PUBLIC_PROBE=yes` test needs an isolated loopback namespace with the configured route listeners. It reads public Signet server information, the chain tip, a block header and fee estimates without opening a wallet.

[Contributing](CONTRIBUTING.md) · [Security and privacy](SECURITY.md) · [MIT license](LICENSE)
