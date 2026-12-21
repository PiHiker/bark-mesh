# BarkMesh changelog

Changes are grouped by release. Add new work to **Unreleased** with its impact, test evidence and any upgrade steps.

## Unreleased

### Gateway and wallet renewal

- Station A can request a delegated Ark round through Station B. Bark signs locally. The dashboard shows the earliest expiry and asks the operator to approve the reviewed outputs. A change to the inputs invalidates that approval.
- The station records the request before submission. If the reply is lost, it checks the existing round after reconnecting. It never automatically resubmits the request.
- **Renewed** requires successful refresh history and spendable replacement outputs with later expiries. An accepted request or a radio acknowledgement is insufficient.
- The gateway relays six additional Bark calls for round timing, submission, status, cosigning and completion. Interactive round streaming is outside this release.

**Verification status** — simulated renewal, lost reply and restart tests passed. A complete funded Signet round over physical radios remains unverified.

### Compression progress

One fewer fragment means one fewer radio transmission and acknowledgement in a loss-free exchange. The packet budget is 200 bytes. After 16 bytes of fragmentation metadata, 9 bytes of application framing and 22 bytes for an unpadded TLS record, **153 payload bytes fit in one data packet**.

These are reproducible synthetic examples. Sizes exclude framing. The last column gives the minimum outgoing data fragments for one TLS record, excluding handshakes, acknowledgements and retransmissions.

| Message | Technique | Before | After | Fragments |
| --- | --- | ---: | ---: | ---: |
| Address request | Binary identifiers and five-bit address characters | 184 B | 107 B | 2 → 1 |
| Long chat | UTF-8 in place of Base64 | 194 B | 135 B | 2 → 1 |
| Mailbox read | One-byte code for known client headers | 166 B | 153 B | 2 → 1 |
| Mailbox reply | Bounded compression of recognized outputs | 3,023 B | 2,575 B | 17 → 15 |
| Register a received output | Exact reference to a recent mailbox output | 2,578 B | 46 B | 15 → 1 |
| Deliver a payment | Reuse a matching part of a registered output | 3,014 B | 122 B | 17 → 1 |
| Register a related output | Reuse earlier registration data as a compression dictionary | 2,961 B | 737 B | 17 → 5 |

#### A repeated round check in one reply packet

The station can include a digest of its previous reply if it fits in unused request space. **Every check still goes to Ark.** The gateway sends a short acknowledgement only if the fresh response matches. A changed response goes through in full.

The following counts were observed with the Go TLS helper and a simulated radio link. Each row counts reply data packets for a 3,072-byte synthetic server response. The TLS implementation can split a response into several records, so observed counts can exceed the minimum above.

| Check | Reply data packets |
| --- | ---: |
| First query | 18 |
| Same response, fresh query | 1 |
| Response changed by one byte | 17 |
| First query after reconnect | 18 |

The request carrying the digest grew from 114 to 146 bytes and still fit in one packet. The short reply carried no application payload. These counts apply to individual messages. They do not predict total payment latency.

#### Reproduce the results

After [installing test dependencies](README.md#tests), run these commands from the project directory.

```sh
export PYTHONPATH=app:output/relay-libs:test
python3 test/measure.py
python3 -m unittest test_gateway.RelayTest.test_long_messages_fit_one_data_fragment \
  test_gateway.RelayTest.test_registration_and_mailbox_reconstruct_originals \
  test_gateway.RelayTest.test_status_always_polls_and_reduces_repeated_radio_reply
```

References are scoped to one authenticated session. A missing reference cannot authorize a payment. The gateway passes signed request bodies intact and checks reconstructed registration bytes. Compression runs before TLS encryption.

### Transport and network controls

- **Hybrid TLS 1.3 is mandatory in both wallet modes.** Both stations use mutual certificate authentication and X25519MLKEM768 key agreement. Removed the legacy application-message path and the manual NodeInfo announcement command.
- Tor is the default upstream route. The broker sends destination names to an operator-supplied Tor SOCKS5 proxy. Failed proxies never trigger direct access. Operators can explicitly choose a direct Internet connection.
- Signet and Mainnet have separate wallet, journal, report and transport directories. The radio protocol rejects network mismatches. Mainnet spending and renewal require explicit confirmation.
- The dashboard shows a vertical route, an expanded mobile view and a separate network selector. The offline preview has independent simulated balances for each network.

### Upgrade notes

Finish pending operations before changing profiles. Upgrade both peers together, provision a transport pair for each network, and configure the upstream route before starting. Review the [setup guide](README.md#run-the-gateway). The host publishes the dashboard on loopback.

## Initial Signet demo

- Paired chat, direct payments, approved requests and time-limited gift pickup.
- Two independent Bark wallets, a read-only activity monitor and a paired browser dashboard.
- An isolated wallet reaching Ark through an Internet-connected radio peer.
- Fragment acknowledgements, reconnects and payment reconciliation against local wallet history.
