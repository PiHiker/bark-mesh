# BarkMesh

**A self-hosted Bitcoin Signet demo for chat, payments and gift pickup over Meshtastic.** Connect two [Bark](https://gitlab.com/ark-bitcoin/bark) wallets by radio. In gateway mode, one station reaches Ark through the other station's Internet connection.

> Experimental software for disposable Signet funds only. Never import a real wallet. The two stations exchange messages in both directions. Gateway mode still needs an online peer.

[Changelog and upgrade notes](CHANGELOG.md) · [MIT license](LICENSE)

## Try it without hardware

With Python 3.13, run this from the project root.

```sh
PYTHONPATH=app PREVIEW_PROGRESS=1 python3 test/preview.py
```

Open [the local demo](http://127.0.0.1:18780/), select **Unlock**, and enter the temporary code printed in the terminal. Switch between **A** and **B** to play both sides. The preview uses simulated balances and a sample progress display. Omit `PREVIEW_PROGRESS=1` to start an empty conversation. Stopping the process discards the preview.

| Action | What happens |
| --- | --- |
| Chat | The other station receives a short message. |
| Send | The recipient returns a fresh Ark address. The sender's Bark wallet submits the payment. |
| Request | The recipient supplies an amount and address. The payer must approve. |
| Gift | The sender offers an amount with an expiry. Pickup returns the recipient's address to the sender, who must still be available and funded. |

A gift is an offer. It does not reserve funds or put a spendable secret on the mesh. If a payment stalls, check both wallets before trying again. Transport acknowledgements measure radio delivery. Only the wallet histories establish payment status.

## Gateway mode

```mermaid
flowchart LR
    subgraph A["Station A · mesh only"]
        WA["Bark A"] <-->|loopback| SA["Ark and chain adapters"]
        SA <--> RA["Radio A"]
    end
    RA <-->|"Meshtastic + hybrid TLS"| RB["Radio B"]
    subgraph B["Station B · mesh and Internet"]
        RB <--> SB["Gateway"]
        SB <-->|loopback| WB["Bark B"]
    end
    SB <-->|"Allowed RPCs and chain reads"| NET["Signet Ark and chain services"]
    WB <--> NET
```

A's Bark daemon shares its station's loopback-only network namespace. B forwards specific Ark calls and read-only chain requests to fixed services. B can see relayed application data. Each wallet signs locally. The optional overlay uses TLS 1.3 with X25519MLKEM768 key agreement and Ed25519 certificates for mutual authentication. This is hybrid key agreement. Certificate signatures and Bitcoin signatures remain classical.

**Direct mode** runs both wallets online. Meshtastic carries chat, offers, requests, addresses and notices. The gateway profile also carries A's supported wallet traffic. Neither profile implements a complete offline Bitcoin node or automatic VTXO renewal.

## Set up a disposable pair

Use Linux, Bash, Docker Compose v2 with `!reset` support and two PKI-capable Meshtastic radios. Match the radios' regional settings, modem preset and channel configuration. Check local radio rules and keep both devices under your control. The example uses group 20 for serial access. Adjust it in `compose.yaml` to match the device group on your host.

```sh
umask 077
cp .env.example .env
sudo install -d -m 0700 -o 10001 -g 10001 data/{a,b}/{wallet,state,report}
```

Set `RADIO_A` and `RADIO_B` in `.env` to the two stable USB device paths. Keep `DASH_IP` on loopback. Start with the direct profile for initial wallet creation. Both daemons have network access during setup.

```sh
docker compose build dashboard
docker compose up -d bark-a bark-b
docker compose run --rm --no-deps -T station-a identify.py
docker compose run --rm --no-deps -T station-b identify.py
```

Read each radio locally. Set `NODE_A` and `PIN_A` to A's node number and public identity fingerprint. Repeat for B. Compose cross-connects the peer pins. Keep the output private. Close other serial applications before running a station.

Create two fresh Signet wallets **once**. Skip creation if the wallets already exist.

```sh
docker compose run --rm --no-deps -T station-a -c 'from bark import Bark; Bark().create()'
docker compose run --rm --no-deps -T station-b -c 'from bark import Bark; Bark().create()'
```

For optional test funding, `fund.py --request-1000-signet` requests test sats from [ArkFaucet](https://arkfaucet.com/) for a fresh, empty wallet. Run it in place of the creation command's `-c` argument and Python expression. This shares a fresh Signet address with the service. Check availability and limits first. Check wallet history if the response is uncertain.

```sh
docker compose up -d --no-deps station-a station-b dashboard
./bm a status
./bm b status
./bm a probe
./bm demo
```

Once the peers are paired, open [the dashboard](http://127.0.0.1:8780/) or [the monitor](http://127.0.0.1:8780/monitor). The one-use code expires after five minutes and opens one browser session for an hour. Anyone with an unlocked session can operate both wallets within the demo's 1–500 sat limit. The monitor exposes balances and activity even when locked. Keep the HTTP service private.

## Switch to the gateway

Finish any outstanding transfers first. Build the gateway and provision a fresh transport pair once. Existing transport directories cause provisioning to stop.

```sh
docker build -f Dockerfile.gateway -t barkmesh-gateway:trial .
sudo install -d -m 0700 -o 10001 -g 10001 data/transport
docker run --rm --network none --read-only --cap-drop ALL \
  -v "$PWD/data/transport:/pair" --entrypoint /usr/local/bin/mesh-tls \
  barkmesh-gateway:trial provision /pair
docker compose stop station-a station-b bark-a
export COMPOSE_FILE=compose.yaml:compose.gateway.yaml
docker compose config -q
docker compose up -d --no-build bark-b station-b station-a dashboard
docker compose up -d --no-build bark-a
./bm verify
./bm demo
```

Keep `COMPOSE_FILE` set in each shell while using this mode. Allow time for the handshake. `./bm verify` checks network isolation and the current link report. `./bm a sync` asks Bark to sync through the configured path. Check both histories for a completed payment.

## Airtime and recovery

A 200-byte application packet leaves 184 bytes after fragment headers. An unpadded TLS record carrying one application frame can fit 153 payload bytes in one fragment. The link retries missing fragments and reconnects after failure. An uncertain payment is reconciled against wallet history. The demo does not automatically repeat a spend.

The hybrid profile packs long chat directly as UTF-8 and encodes the address suffix in five-bit symbols, preserving its checksum. Known mailbox read headers can use a one-byte code while leaving the request body intact. Selected registration data can reuse recent outputs from the same session. Run matching versions on both stations. The two peers do not negotiate these encodings separately.

## Privacy

Keep `.env`, `data/`, backups, identity output, screenshots, logs and dashboard codes off GitHub. A radio packet can expose [routing metadata](https://github.com/meshtastic/meshtastic/blob/master/docs/about/overview/mesh-alg.mdx) even when the payload is encrypted. Review location broadcasts, NodeInfo and MQTT settings on each radio. Use the synthetic preview for public demos.

## Tests

The full offline suite uses Go 1.26, Python 3.13 with Protobuf, Node.js and the pinned Linux x86-64 Python dependencies. The integration tests use temporary certificates and simulated serial queues.

```sh
mkdir -p output
(cd gateway && CGO_ENABLED=0 go build -o ../output/mesh-tls .)
python3 -m pip install --target output/relay-libs --only-binary=:all: --require-hashes -r gateway/requirements.txt
PYTHONPATH=app:output/relay-libs python3 -m unittest discover -s test -v
node --test test/network.test.js
```

The optional `SIGNET_PUBLIC_PROBE=yes` test contacts public Signet services. It is off by default.

## License

[MIT](LICENSE)
