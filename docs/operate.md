# Run the gateway

**For a fresh Signet pair.** For existing stations, follow the [upgrade notes](../CHANGELOG.md#upgrade-notes) and preserve the original configuration and identities.

Use a dedicated Linux host with Bash, Docker BuildKit, Docker Compose v2.24.4 or later and two compatible Meshtastic radios. Both radios must know each other's public identity, support PKI and use compatible regional and modem settings. Follow local radio rules. The example uses serial group 20. Adjust it to match your host.

### Connect the radios

Label the wallet radio **A** and the gateway radio **B**. If an agent is guiding you, it should pause after each step and wait for you to confirm what you see.

1. **Prepare the host.** Close any serial console or Meshtastic app using the radios. On the Linux host, run `ls -l /dev/serial/by-id/` to see the starting list. The directory may appear only after you connect a device.
2. **Connect A.** Attach the antenna before powering on. Plug A into a USB data port with a data cable and turn it on if needed. For a VM, pass A through to the guest. Repeat the command inside the system running BarkMesh. Keep the new path locally for `RADIO_A`.
3. **Connect B.** Leave A connected. Repeat step 2 for B and keep its path for `RADIO_B`. Confirm two distinct devices are present. If either is missing, check the cable, USB port and VM passthrough before proceeding. If both radios have the same USB identifier, check `/dev/serial/by-path/` and keep each on its assigned port.
4. **Check the pair.** Confirm both radios use the same region and modem preset and know each other's public identity. Close the configuration app before BarkMesh takes the ports. Keep device paths, node numbers and fingerprints out of chat.

### 1. Choose the upstream route

```sh
umask 077
test -e .env || cp .env.example .env
```

Set the two local USB paths in `.env`. Review the [settings reference](settings.md) for the defaults. Use one of the following upstream policies.

| Setting | Behavior |
| --- | --- |
| `BM_EGRESS=tor` | Set `TOR_SOCKS` to a comma-separated list of trusted private IPv4 and port pairs, each in `IP:port` form. Tor resolves the public destination. Failure stops the request if no configured proxy succeeds. |
| `BM_EGRESS=direct` | Explicitly allow the broker to contact public services and resolve their names directly. This removes Tor privacy. Hybrid radio TLS stays mandatory. |

Use actual Tor SOCKS5 services on a trusted private network. A generic SOCKS proxy does not guarantee a Tor exit. The broker never retries an established application stream on a different proxy. Wallet containers have only loopback interfaces. Fixed local listeners carry the original TLS streams over Unix sockets to the broker. Only the broker receives the proxy list.

**Experimental Tor stream isolation** is off by default. Set `BM_TOR_ISOLATE=1` with `BM_EGRESS=tor` on an updated stack to request distinct circuits for A’s relayed inbox reads and subscriptions, other Ark RPCs, and chain queries. The broker assigns a random label to each route until it restarts. The inbox uses a second local TLS channel to the same verified Ark host. No new radio headers are needed. A new proxy connection takes an extra SOCKS round trip and may need a new Tor circuit.

Each proxy must honor [Tor stream isolation](https://spec.torproject.org/socks-extensions.html) with [IsolateSOCKSAuth](https://manpages.debian.org/unstable/tor/tor.1.en.html). The broker refuses untagged SOCKS negotiation in this mode. A successful handshake cannot prove the proxy actually separates circuits. Station B still sees the relayed requests. Ark can correlate application data, and two circuits may share an exit. Station B’s own wallet and direct Mesh wallets keep their usual Ark connection for all Ark operations.

### 2. Prepare fresh Signet wallets and transport identities

Start in Gateway mode so A has only its radio route from the first wallet scan. B needs a working upstream connection. The default upstream policy is Tor. Run `./bm compose` for all Compose operations so the selected network and profile stay consistent.

```sh
./bm network signet gateway
sudo install -d -m 0700 -o 10001 -g 10001 data/{a,b}/{wallet,state,report} data/transport
./bm compose build broker station-a
docker run --rm --network none --read-only --cap-drop ALL \
  -v "$PWD/data/transport:/pair" --entrypoint /usr/local/bin/mesh-tls \
  barkmesh-gateway:trial provision /pair
./bm compose run --rm --no-deps -T station-a identify.py
./bm compose up -d --no-build route-b
./bm compose run --rm --no-deps -T station-b identify.py
```

Provision once. Never overwrite an existing pair. Enter each radio's own node number and public identity fingerprint in `NODE_A`, `PIN_A`, `NODE_B` and `PIN_B` in `.env`. Compose supplies the opposite pin to each peer. Keep the output private. Close other serial applications.

Run **`./bm doctor`** before starting the stations. It requires Python 3 and OpenSSL on the host. It checks Compose, device paths, the format of the two radio identities, public certificate dates and cross-pinning, and whether the configured proxies accept a SOCKS5 handshake. It never opens a wallet, reads a private key or transmits on the radios. It cannot verify the Tor exit or the actual radio identities.

In Tor mode, the setup check warns if only some proxies respond and fails if none respond. It prints counts only. A missing OpenSSL installation is reported separately from certificate expiry.

Choose **one** setup below. These commands create **fresh Signet wallets only**. Skip creation for an existing wallet. Wait for radio pairing and the listed Bark daemons to start before creating wallets.

#### One wallet and a relay-only gateway

Use this setup for an off-grid wallet that pays and receives from external Ark addresses. Set `BM_RELAY_ONLY=1` in `.env` **before** running `./bm doctor`. Only Station B in Gateway mode accepts this setting. Use `0` or `1`. Other values stop startup.

```sh
./bm compose up -d --no-build station-b station-a bark-a
./bm compose exec -T station-a python3 -B -c 'from bark import Bark; Bark().create()'
```

Leave `bark-b` stopped. The flag controls Station B and does not stop a running daemon. Use the named services above. An unrestricted Compose start can launch both daemons.

After [verification](#3-verify-the-radio-only-route), look for **Relay only** on B. Use **Ark** on A to [pay or receive from another wallet](payments.md#pay-or-receive-from-another-ark-wallet). Chat and probes work both ways. B ignores peer payments, including gifts and requests.

#### Two wallets

Keep `BM_RELAY_ONLY=0` for payments, gifts and requests between the two stations.

```sh
./bm compose up -d --no-build station-b station-a bark-b bark-a
./bm compose exec -T station-b python3 -B -c 'from bark import Bark; Bark().create()'
./bm compose exec -T station-a python3 -B -c 'from bark import Bark; Bark().create()'
```

For optional Signet funding on an empty B wallet, run `./bm compose exec -T station-b python3 -B fund.py --request-1000-signet` once after creating it. This requests funds from [ArkFaucet](https://arkfaucet.com/) and discloses a new test address to the service. Check wallet history after an uncertain result. The faucet is disabled on Mainnet.

### 3. Verify the radio-only route

Finish pending actions before switching. The gateway overlay removes A's upstream listeners, points its Ark and Esplora clients at local adapters, and waits for a fresh authenticated radio link before starting Bark A.

```sh
./bm compose up -d --no-build dashboard
./bm verify
./bm demo
```

Open [Chat](http://127.0.0.1:8780/) or the [read-only monitor](http://127.0.0.1:8780/monitor) on the host. The one-time code lasts five minutes and opens a one-hour session controlling both stations. The monitor displays balances and activity while locked. Keep the dashboard on loopback.

Expand the route to see Mesh or Gateway mode, radio retries and reconnections. The dashboard accepts only loopback Host names. For remote administration, use a trusted tunnel and open the dashboard through localhost.

`./bm status` prints both stations' latest dashboard reports, including their ages, traffic, signal and recorded renewal expiry. It makes no radio or wallet calls. A stale balance or historical renewal record cannot establish today's spendable balance or earliest expiry. Use `./bm a status` only when a fresh wallet check is needed. It may generate radio traffic.

The **pending debits** count covers the entire journal, even when recent activity fills the screen. An oversized packet warning means the receiver ignored frames larger than its configured limit. Check that both stations use the same `BM_FRAME_BYTES` and run `./bm doctor`.

To time a round trip, run `./bm a probe` once and look for **Round trip verified** in the radio log. The elapsed time includes station processing and radio retries. The peer limits probe replies to one every 15 seconds. A probe checks the link between stations and makes no Ark request.

#### Check the pair after a restart

Run `./bm verify` after restarting a station or routing service. Docker can leave a dependent container on the old network even if the provider keeps its container ID. The check looks for local listeners from inside each station. It sends no wallet requests or radio packets.

| If verification reports… | Check these services |
| --- | --- |
| A cannot see Barkd | `station-a` provides the network for `bark-a`. |
| B cannot see its local listeners | `route-b` provides the network for `station-b`. |
| B cannot see Barkd | On a two-wallet pair, `bark-b` also depends on `route-b`. |
| A wallet port is open on a relay-only B | Check whether `bark-b` was started inadvertently. |

Pause new payments. If a service is still starting, allow it to finish and verify again. If a dependent is stranded, preserve the original data and journals, review outstanding payments and recreate the affected dependent on the current network. Leave `bark-b` out on a relay-only gateway. Verify the pair before resuming. [Reproduce the restart check offline](testing.md#gateway-restart-drill).

A listening port cannot prove the service is healthy, Tor is connected or a payment settled. Check both histories after a send. A progress bar tracks acknowledgements for the current record.

**Payment timing.** After both histories agree, Chat and the expanded monitor entry show elapsed seconds from the payer submitting to Bark until both stations recorded verification. This includes any recovery delay. Pairing, negotiating an address and waiting for approval happen before this timer starts. The demo uses one host clock. Clock differences between separate hosts can skew the result. Simulations and older transfers without a start time omit the measurement.

### 4. Choose a network

Signet is the default. The preview selector switches simulated networks immediately. On a deployed station the selector shows the host commands for a controlled switch. The browser cannot restart wallets.

Run `./bm network` to see the selected configuration. With the stack stopped, `./bm network signet gateway` selects test funds and `./bm network mainnet gateway` selects real bitcoin. The `direct` wallet profile is available for each network and still uses hybrid TLS. Mainnet requires separate initialization under `data/mainnet/`, including fresh transport identities. The software checks the wallet network and address prefix and rejects mismatched radio messages.

**Do not rely on this experimental build for long-term custody.** Verify the wallet version, server policies, fees, backups and recovery independently. The demo limits browser payments to 100 sats and CLI payments to 500 sats. Mainnet sends, gifts, approvals and renewals require an additional confirmation.

**Fresh Mainnet setup.** Follow the same Gateway procedure with `./bm network mainnet gateway` and use `data/mainnet/` in place of `data/` in every directory and provisioning command. Keep the Signet files intact. A’s Bark daemon starts in A’s isolated network namespace and uses only the loopback Ark and Esplora adapters. B forwards the requests. Allow time for the initial scan. If setup times out, check the existing wallet’s status before taking any further action. The browser confirmation is part of a shared demo and cannot enforce independent approval by two people.

### Transport certificate maintenance

The radio TLS certificates last one year. Run `./bm doctor` periodically. It warns when less than 30 days remain. Before the pair expires, finish pending work and stop both stations. Provision a new pair in a fresh directory and keep the old pair together for rollback. Replace both transport directories together while stopped. Keep the wallet and journal directories unchanged. Run the setup check again before starting and verify pairing afterwards.

| Network | Wallet, state and report directories | Paired transport directory |
| --- | --- | --- |
| Signet | `data/{a,b}/{wallet,state,report}` | `data/transport` |
| Mainnet | `data/mainnet/{a,b}/{wallet,state,report}` | `data/mainnet/transport` |
