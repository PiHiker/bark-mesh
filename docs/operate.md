# Run the gateway

**For a fresh Signet pair.** For existing stations, follow the [upgrade notes](../CHANGELOG.md#upgrade-notes) and preserve the original configuration and identities.

This walkthrough connects two Meshtastic radios to **one dedicated 64-bit Linux host (x86-64 or ARM64)**. Station A signs locally and reaches Ark over radio. Station B relays requests through Tor. You can verify the radio link without funding either wallet. For a simulation, use the [offline preview](setup.md) instead.

[Connect the radios](#connect-the-radios) · [Configure Tor](#1-choose-the-upstream-route) · [Create the pair](#2-prepare-fresh-signet-wallets-and-transport-identities) · [Open Chat and verify](#3-verify-the-radio-only-route) · [First payment](#optional-first-signet-payment)

### Using a Mac

Run the [offline preview](setup.md) directly in Terminal. For real radios, [Docker Desktop lacks direct USB passthrough](https://docs.docker.com/desktop/troubleshoot-and-support/faqs/general/#can-i-pass-through-a-usb-device-to-a-container). Use a 64-bit Linux VM with [USB sharing](https://docs.getutm.app/guest-support/sharing/usb/) for both radios. Choose ARM64 on Apple silicon or x86-64 on Intel. Follow the Linux steps below inside the VM to keep Station A isolated. This radio setup is untested on Mac hardware.

### Before you plug anything in

Use Bash on the Linux host or inside the Linux VM. You need Git, Python 3, OpenSSL, Docker with BuildKit, Compose v2.24.4 or later, and access to a trusted Tor SOCKS5 proxy. Check the host first.

```sh
uname -m
git --version
python3 --version
openssl version
docker version
docker compose version
```

Look for `x86_64` or `aarch64`, both Docker client and server versions, and a compatible Compose version. Resolve missing tools or Docker permission errors before continuing.

ARM64 is experimental. On a Raspberry Pi 4 or 5, use a 64-bit OS. A successful container build alone cannot confirm USB access or radio payments on a Pi.

If you already have the source, open its root directory. Otherwise run these commands once.

```sh
git clone https://github.com/PiHiker/bark-mesh.git
cd bark-mesh
```

Run each step from the folder containing `bm` and `compose.yaml`. Stop on errors. If this installation already has station data, identities or wallets, skip provisioning and follow the [upgrade notes](../CHANGELOG.md#upgrade-notes).

### Connect the radios

Label the wallet radio **A** and the gateway radio **B**. If an agent is guiding you, it should pause after each step and wait for you to confirm what you see.

Use two PKI-capable Meshtastic radios. Close serial consoles and other apps using the radios. Run this command once before plugging them in and again after connecting **each** radio.

```sh
ls -l /dev/serial/by-id/
```

1. **Connect A.** Attach the antenna before powering on. Plug A into USB with a data cable and turn it on if needed. For a VM, pass A through to the guest. Wait for a new entry on the system running BarkMesh. Record its full path locally for `RADIO_A`.
2. **Connect B.** Leave A connected. Repeat with B, including USB passthrough. Record the second path for `RADIO_B`. Confirm the paths point to two different serial devices.
3. **Check the pair.** Use the Meshtastic app to confirm both radios have the correct region for your location, the same modem preset and each other's public identity. Close the app before BarkMesh takes the ports. Follow local radio rules.

The directory may be absent until the first radio connects. If a radio is missing, check the data cable, port and VM passthrough. If USB identifiers collide, try `ls -l /dev/serial/by-path/` and keep each radio on its assigned port. Keep paths, node numbers and fingerprints private.

Check both numeric group IDs with `stat -Lc '%g %n' /dev/serial/by-id/*` (or use the by-path directory). The station containers default to group `20`. If both radios use another group, set `RADIO_GID` to that number in the next step. If the groups differ, configure each station’s `group_add` separately in your local Compose file.

### 1. Choose the upstream route

```sh
umask 077
test -e .env || cp .env.example .env
```

Open `.env` locally in your editor. Fill in `RADIO_A` and `RADIO_B` with the paths you recorded. Leave `NODE_A`, `NODE_B`, `PIN_A` and `PIN_B` blank until the identity check below. Keep automatic renewal off during setup.

**Choose B’s role now.** Set `BM_RELAY_ONLY=1` for one wallet on A with B acting only as a gateway. Keep `BM_RELAY_ONLY=0` for two wallets if you want station-to-station payments like the offline demo. [All settings](settings.md)

**Keep `BM_EGRESS=tor` for this walkthrough.** Set `TOR_SOCKS` to a trusted Tor proxy reachable from the broker, then save the file. Use a private IPv4 address reachable from the broker. Its own `127.0.0.1` cannot reach a proxy on the host. If you have no proxy yet, pause here. The offline preview works without one.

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
```

Check for `signet · gateway (Gateway mode)`. Only continue on a fresh pair. The following commands build the images and create the paired transport identities **once**.

```sh
sudo install -d -m 0700 -o 10001 -g 10001 data/{a,b}/{wallet,state,report} data/transport
./bm compose build broker station-a
docker run --rm --network none --read-only --cap-drop ALL \
  -v "$PWD/data/transport:/pair" --entrypoint /usr/local/bin/mesh-tls \
  barkmesh-gateway:trial provision /pair
```

**Identify A, then B.** The second command starts B’s network route. Keep the printed values on the host.

```sh
./bm compose run --rm --no-deps -T station-a identify.py
./bm compose up -d --no-build route-b
./bm compose run --rm --no-deps -T station-b identify.py
```

Enter each radio’s **own** values in `.env`. Compose supplies the opposite pin to each peer. Use the `Pin` from `identify.py`. TLS certificate pairing is handled separately by the provision command.

| Output | Station A | Station B |
| --- | --- | --- |
| `Node` (8 hex digits) | `NODE_A` | `NODE_B` |
| `Pin` (64 lowercase hex digits) | `PIN_A` | `PIN_B` |

Save the file and run the setup check as an operator with access to the setup files.

```sh
./bm doctor
```

Expect `Network signet` and `PASS` for identities, devices, profiles and certificates. Resolve any `FAIL` before starting the stations. A proxy warning means only some proxies responded. The check tests the SOCKS5 handshake. It cannot verify a Tor exit or the physical radio identities. It never opens a wallet, reads a private key or transmits on the radios.

### Start the Tor gateway

Check the plan before connecting to the wallets. It shows the selected network, B’s role and the station and wallet services. It does not start containers or display proxy or radio settings.

```sh
./bm gateway plan
```

Expect **signet** and the role you chose. If you see **gateway with its own wallet**, the plan includes `bark-b`. For **relay only**, it leaves that service out. Once the plan matches, start the pair.

```sh
./bm gateway up
./bm compose ps
```

`./bm gateway up` leaves the dashboard stopped on a fresh install. Start it in [step 3](#3-verify-the-radio-only-route) after wallet setup.

Wait for Station A to become healthy and the selected Bark services to start. Pairing can take time. Startup never creates a wallet. Run the matching initialization step below **once per fresh wallet**. Each command verifies the gateway before asking Bark to create the wallet. Station B allows up to 120 seconds of inactivity while creating its wallet over Tor. If initialization times out, check whether the wallet already exists before trying again.

#### One wallet and a relay-only gateway

With `BM_RELAY_ONLY=1`, B forwards A’s requests through Tor without a wallet of its own.

```sh
./bm gateway init a
```

[Verify the route](#3-verify-the-radio-only-route) and look for **Relay only** on B. Use **Ark** on A to [pay or receive from another wallet](payments.md#pay-or-receive-from-another-ark-wallet). B can chat but cannot pay requests or pick up gifts. Avoid an unrestricted Compose start, which can start `bark-b` even on a relay-only setup.

#### Two wallets

With `BM_RELAY_ONLY=0`, Station B runs its own Bark wallet alongside the gateway. B signs its own payments and reaches Ark through Tor. Station A still signs locally and reaches B only over radio. You can [request 10 Signet sats from B](#optional-first-signet-payment) without a third wallet.

```sh
./bm gateway init b
./bm gateway init a
```

**Adding B to an existing pair?** Finish pending operations, back up the installation and stop the pair before changing B’s role. Keep the same network, identities and station data. Set `BM_RELAY_ONLY=0`, check `./bm gateway plan` and run `./bm gateway up`. Initialize **only B** if its wallet is new. If B already has a wallet on this network, skip initialization. To return to relay-only mode, stop the pair including `bark-b`, set `BM_RELAY_ONLY=1` and repeat the plan and startup steps. Keep B’s data for recovery.

### 3. Verify the radio-only route

Finish pending actions before switching. The gateway overlay removes A's upstream listeners, points its Ark and Esplora clients at local adapters, and waits for a fresh authenticated radio link before starting Bark A.

```sh
./bm compose up -d --no-build dashboard
./bm verify
```

Look for `hybrid TLS` on **both** stations and the final line beginning `Both stations are loopback-only`. If verification fails, stop before funding and check `./bm compose ps` and `./bm doctor`.

**Open the dashboard.** Generate a one-time code in your private terminal.

```sh
./bm demo
```

Open [Chat](http://127.0.0.1:8780/) or the [read-only monitor](http://127.0.0.1:8780/monitor) on the host. In Chat, select **Unlock**, enter the code within five minutes and select **Unlock** again. The session controls both stations for an hour. If the code expires, run `./bm demo` again. The monitor displays balances and activity while locked. Keep the dashboard on loopback.

**Using a headless host or VM?** If you already have SSH access, run the following on your browser computer, replacing `user@host` with your SSH destination. Leave the tunnel running and open [Chat](http://127.0.0.1:8780/) on that computer. Keep the dashboard bound to loopback.

```sh
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8780:127.0.0.1:8780 user@host
```

If the host itself runs a monitor-only service, a tunnel to that service will still show only the monitor. The full dashboard serves Chat at `/` and the monitor at `/monitor`.

**Test the link before funding.** From the project directory on the Linux host, send one radio probe.

```sh
./bm a probe
```

Open [Monitor](http://127.0.0.1:8780/monitor) → **Radio log** and look for **Round trip verified**. This checks both directions without making an Ark request or moving funds. The elapsed time includes station processing and radio retries. The peer limits probe replies to one every 15 seconds.

#### Optional first Signet payment

- **One wallet.** Follow [Get free Signet sats](../README.md#get-free-signet-sats) to receive a deposit on A through B. Confirm the credit on A.
- **Two wallets.** To repeat the request where B pays A, fund **B** first. For a new, empty B wallet with no history, the operator can run `./bm compose exec -T station-b python3 -B fund.py --request-1000-signet` once. This sends a new test address to [ArkFaucet](https://arkfaucet.com/). Wait for B to show spendable funds before requesting a payment.

In the two-wallet setup, open [Chat](http://127.0.0.1:8780/) and confirm **Signet**. On **A**, select **Request**, enter `10` and choose **Send request**. On **B**, select **Review & pay** and check the amount before choosing **Pay 10 sats** once. Wait for **Verified**. Check the original wallet history if a faucet request or payment times out. Never repeat a payment to clear an uncertain result.

#### Monitor the running pair

`./bm status` prints both stations' latest dashboard reports, including their ages, traffic, signal and recorded renewal expiry. It makes no radio or wallet calls. A stale balance or historical renewal record cannot establish today's spendable balance or earliest expiry. Use `./bm a status` only when a fresh wallet check is needed. It may generate radio traffic.

The **pending debits** count covers the entire journal, even when recent activity fills the screen. An oversized packet warning means the receiver ignored frames larger than its configured limit. Check that both stations use the same `BM_FRAME_BYTES` and run `./bm doctor`.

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

**Fresh Mainnet setup.** Append `--confirm-mainnet` to `./bm gateway up` and each fresh wallet initialization, for example `./bm gateway init b --confirm-mainnet`. This does not authorize a payment. Follow the same Gateway procedure with `./bm network mainnet gateway` and use `data/mainnet/` in place of `data/` in every directory and provisioning command. Keep the Signet files intact. A’s Bark daemon starts in A’s isolated network namespace and uses only the loopback Ark and Esplora adapters. B forwards the requests. Allow time for the initial scan. If setup times out, check the existing wallet’s status before taking any further action. The browser confirmation is part of a shared demo and cannot enforce independent approval by two people.

### Transport certificate maintenance

The radio TLS certificates last one year. Run `./bm doctor` periodically. It warns when less than 30 days remain. Before the pair expires, finish pending work and stop both stations. Provision a new pair in a fresh directory and keep the old pair together for rollback. Replace both transport directories together while stopped. Keep the wallet and journal directories unchanged. Run the setup check again before starting and verify pairing afterwards.

| Network | Wallet, state and report directories | Paired transport directory |
| --- | --- | --- |
| Signet | `data/{a,b}/{wallet,state,report}` | `data/transport` |
| Mainnet | `data/mainnet/{a,b}/{wallet,state,report}` | `data/mainnet/transport` |
