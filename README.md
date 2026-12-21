# BarkMesh

**Run a Bark wallet over a Meshtastic radio link.** Station A can sign a Bitcoin payment locally, ask an Ark server to cosign, and collect incoming payments without an Internet route of its own. Station B carries selected wallet requests to the Internet and returns the replies by radio.

[Try the preview](#try-the-preview) · [Run the gateway](#run-the-gateway) · [Renew expiring funds](#renew-expiring-funds) · [Compression results](CHANGELOG.md#compression-progress) · [Changelog](CHANGELOG.md)

> **Experimental. Start with Signet.** Mainnet uses real bitcoin. The delegated renewal path has simulated test coverage. A complete funded renewal over physical radios still needs verification. Keep an independent recovery and maintenance plan.

## Gateway mode

<p align="center">
  <img src="docs/gateway-route.svg" width="720" alt="Station A signs locally and talks to Station B over encrypted Meshtastic radio. Station B forwards approved requests over Tor by default to Ark and Esplora. Replies return over the same path.">
</p>

[Open the full-size diagram](docs/gateway-route.svg)

### What actually travels over the radio?

Imagine Station A is at a cabin with a radio and no Internet connection. A user wants to pay Station B.

1. **Ask for an address.** A sends the offer over Meshtastic. B's wallet returns a fresh Ark address.
2. **Sign locally.** A's [Bark](https://gitlab.com/ark-bitcoin/bark) wallet prepares the payment. Its Ark and chain clients talk to adapters on loopback.
3. **Cross the radio link.** BarkMesh packs the allowed requests, encrypts them with hybrid TLS and splits them into acknowledged radio packets. B forwards the requests to fixed upstream services.
4. **Bring the answer back.** A receives the cosigning and delivery responses through the mesh. The dashboard checks the two wallets' histories for a matching debit and receipt.

The same path can carry mailbox reads, registration of received outputs, selected Bitcoin chain queries and delegated round requests. A two-way link is essential. If B loses Internet access, the stations can still chat while paired. Wallet operations requiring Ark must wait.

### Two wallet modes, one radio security policy

**Hybrid TLS 1.3 is mandatory for all BarkMesh application traffic in both modes.** There is no downgrade to a Meshtastic-only session.

| Wallet mode | Station A | Station B | What crosses the mesh |
| --- | --- | --- | --- |
| **Gateway** | Loopback and radio only | Radio and upstream access | Chat, offers, addresses, receipts and A's supported wallet requests and replies |
| **Direct wallets** | Own upstream access | Own upstream access | Chat, offers, addresses and payment notices |

Both modes check the pinned Meshtastic peer, require PKI-encrypted radio packets and authenticate both TLS endpoints with separate certificates. TLS uses hybrid X25519MLKEM768 key agreement. Certificate authentication uses Ed25519. Bitcoin and Ark signatures remain classical.

The upstream route is a separate choice. **Tor is the default** for public Ark and Esplora endpoints. Both wallet modes can use it. The gateway terminates the radio TLS session and can see relayed requests, so choose a trusted gateway. Signing material stays with the local wallet. The two containers in this demo share a host, whose administrator remains trusted.

## Try the preview

No radios, Docker, wallet files or Internet connection are needed. Use Python 3.13 from the project root.

```sh
PYTHONPATH=app PREVIEW_PROGRESS=1 python3 test/preview.py
```

Open [Chat](http://127.0.0.1:18780/) and use the one-time code printed in the terminal. The preview uses simulated balances. Select Signet or Mainnet to switch between independent demo wallets. Select **View route** on a phone or expand the diagram on a larger screen. The [monitor](http://127.0.0.1:18780/monitor) shows both sides.

| Try it | What to expect |
| --- | --- |
| Chat | Switch from A to B to read the incoming message. |
| Send | B returns an address. A pays and both histories provide receipts. |
| Receive | B requests a payment. A reviews and approves it. |
| Gift | A offers an amount. B chooses **Pick up** before it expires. |
| Renew funds | Review the amount and earliest expiry before delegating a round. |

A gift is an expiring offer. The sender must still be available and funded at pickup. No bearer secret or pre-funded voucher is broadcast. Leave out `PREVIEW_PROGRESS=1` to rehearse with two independently connected simulated wallets and an empty conversation.

## Run the gateway

Use a dedicated Linux host with Bash, Docker Compose v2.24.4 or later and two compatible Meshtastic radios. Both radios must know each other's public identity, support PKI and use compatible regional and modem settings. Follow local radio rules. The example uses serial group 20. Adjust it to match your host.

### 1. Choose the upstream route

```sh
umask 077
cp .env.example .env
```

Set the two local USB paths in `.env`. Use one of the following upstream policies.

| Setting | Behavior |
| --- | --- |
| `BM_EGRESS=tor` | Set `TOR_SOCKS` to a comma-separated list of trusted private IPv4 and port pairs, each in `IP:port` form. Tor resolves the public destination. Failure stops the request if no configured proxy succeeds. |
| `BM_EGRESS=direct` | Explicitly allow the broker to contact public services and resolve their names directly. This removes Tor privacy. Hybrid radio TLS stays mandatory. |

Use actual Tor SOCKS5 services on a trusted private network. A generic SOCKS proxy does not guarantee a Tor exit. The broker never retries an established application stream on a different proxy. Wallet containers have only loopback interfaces. Fixed local listeners carry the original TLS streams over Unix sockets to the broker. Only the broker receives the proxy list.

### 2. Prepare fresh Signet wallets and transport identities

Start with both wallets using their own upstream connections to initialize the demo. Run `./bm compose` for all Compose operations so the selected network and profile stay consistent.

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

`./bm verify` checks local isolation, configured routing and link freshness. It cannot confirm a Tor exit or prove a payment settled. Check both histories after a send. A progress bar tracks acknowledgements for the current record.

### 4. Choose a network

Signet is the default. The preview selector switches simulated networks immediately. On a deployed station the selector shows the host commands for a controlled switch. The browser cannot restart wallets.

Run `./bm network` to see the selected configuration. With the stack stopped, `./bm network signet gateway` selects test funds and `./bm network mainnet gateway` selects real bitcoin. The `direct` wallet profile is available for each network and still uses hybrid TLS. Mainnet requires separate initialization under `data/mainnet/`, including fresh transport identities. The software checks the wallet network and address prefix and rejects mismatched radio messages.

**Do not rely on this experimental build for long-term custody.** Verify the wallet version, server policies, fees, backups and recovery independently. The demo limits browser payments to 100 sats and CLI payments to 500 sats. Mainnet sends, gifts, approvals and renewals require an additional confirmation.

## Renew expiring funds

An Ark output (VTXO) has a deadline. **Checking the mailbox does not extend it.** A refresh replaces expiring outputs through an Ark round.

| Operator command | Effect |
| --- | --- |
| `./bm a sync` | Collect incoming mailbox messages. |
| `./bm a refresh-info` | Inspect spendable outputs, their earliest expiry and the chain height, or show the tracked request. |
| `./bm a refresh --delegate-all` | Ask Bark to register all reviewed spendable outputs for a delegated round. Fees can reduce the amount. |
| `./bm a refresh-status` | Check the existing round and verify the replacement outputs against wallet history. |

Use **Renew funds** in Chat to review the current set before approval. The approval expires after five minutes and is invalidated if the outputs change. Delegating lets the Ark server carry the participation through the round. Bark validates the result and finishes the exchange locally. The link must be available for follow-up checks.

BarkMesh saves the request before submitting it and checks pending work periodically. A lost reply leads to reconciliation. **Renewed** requires matching successful refresh history and later-expiring, spendable replacements. Review uncertain results manually. Starting a renewal requires approval. The gateway does not implement interactive round streaming or guarantee completion before expiry. Individual relay messages are limited to 16 KiB.

## What fits in a radio packet?

A 200-byte packet leaves 153 bytes for one application payload after the fragment header, application framing and an unpadded TLS record. A synthetic address request fell from 184 bytes to 107. A mailbox read fell from 166 to 153. Both went from two data packets to one.

A fresh status query still reaches Ark each time. When the reply matches the previous response exactly, the gateway can acknowledge that match in one packet. See the [compression measurements and reproduction commands](CHANGELOG.md#compression-progress) for cold, repeated and changed results.

## Privacy and scope

Keep `.env`, `data/`, backup files, device output, logs, screenshots and unlock codes out of source control. Use the synthetic preview for demonstrations. [Meshtastic packet headers](https://github.com/meshtastic/meshtastic/blob/master/docs/about/overview/mesh-alg.mdx) can expose node numbers. Review the radios' location, NodeInfo and MQTT settings. Tor protects the configured upstream route. It cannot hide radio activity.

BarkMesh is an independent project. Related work includes [LOS Mesh](https://github.com/jvxis/brln-os-light/blob/master/docs/LOS_MESH.md) for Lightning workflows and [Meshtastic Bitcoin Core Bridge](https://github.com/BTCtoolshed/MeshtasticBitcoinCore_Bridge) for transaction broadcast. BarkMesh focuses on carrying a locally signing Bark wallet's two-way Ark operations over radio.

## Tests

Use Go 1.26, Python 3.13 with Protobuf, Node.js and the pinned Linux x86-64 wheels. The radio tests use temporary identities and simulated serial queues.

```sh
mkdir -p output
(cd gateway && CGO_ENABLED=0 go build -o ../output/mesh-tls .)
python3 -m pip install --target output/relay-libs --only-binary=:all: --require-hashes -r gateway/requirements.txt
export PYTHONPATH=app:output/relay-libs:test
python3 -m unittest discover -s test
node --test test/network.test.js
python3 test/measure.py
```

The optional `SIGNET_PUBLIC_PROBE=yes` test needs an isolated loopback namespace with the configured route listeners. It reads public Signet server information and the chain tip without opening a wallet.

[MIT license](LICENSE)
