# BarkMesh Relay Protocol

**Experimental implementation reference · December 23, 2026**

BarkMesh lets two paired stations exchange payment instructions and chat over Meshtastic. In Gateway mode it also carries selected wallet calls. Station A can create a Bark wallet, send an Ark payment and check its inbox with only a radio link to Station B. B needs Internet access to reach the Ark server and chain service. Both stations must be able to transmit and receive.

**What proves payment?** A fragment acknowledgement confirms radio delivery. A successful wallet call can still leave an operation pending. The sender verifies the debit in its own wallet history. The recipient verifies its credit independently.

[Payment flows](#payment-flows) · [Peer messages](#peer-messages) · [TLS session](#tls-session) · [Application envelope](#application-envelope) · [Gateway calls](#gateway-calls) · [Radio transport](#radio-transport) · [Test vectors](#test-vectors)

## Roles and trust

```mermaid
flowchart LR
    A["Station A<br/>Bark signs locally"] <-->|"Meshtastic · hybrid TLS"| B["Station B<br/>Gateway"]
    B <-->|"Tor by default · TLS"| S["Ark server"]
    B <-->|"Tor by default · HTTPS"| E["Chain service"]
```

| Mode | Radio carries | Internet access |
| --- | --- | --- |
| Gateway | Peer messages and A's allowed wallet calls and replies | Only B needs it. B can run without a wallet. |
| Mesh | Peer messages | Each wallet reaches its own upstream services. |

A radio forwarding a packet is different from Station B. B terminates the paired TLS session and opens its own upstream connections. B can inspect requests and replies, correlate traffic, delay service or supply misleading answers. A retains its spending keys. In a shared deployment, the host administrator controls both stations. Tor is the default upstream route. Selecting direct egress is explicit. Neither route hides local radio activity.

Three labels occur at different layers. **BM1/BM2** select Signet/Mainnet in peer text. **barkmesh/2** and **barkmesh/3** are TLS application protocols. **PQ2** identifies a full radio header. The network and wallet mode must agree on both stations.

## Payment flows

### Send to an external Ark wallet

```mermaid
sequenceDiagram
    actor User
    participant A as A · wallet
    participant B as B · gateway
    participant Server as Ark
    User->>A: Review destination and amount, then approve
    A->>A: Record debit intent before calling Bark
    loop Each required wallet call
        A->>B: CALL with a fresh correlation ID
        B->>Server: Allowed request over upstream TLS
        Server-->>B: Response
        B-->>A: Reply with the same ID
    end
    A->>A: Match successful debit in local history
    A-->>User: Show verified debit or unresolved status
```

The external recipient needs a compatible wallet on the same network and Ark server. They need no BarkMesh account. The user reviews a destination on A and confirms a single-use ticket valid for five minutes. The dashboard limits external Ark sends to 100 sats and the CLI to 500. Mainnet requires explicit real-funds confirmation. A verified debit says nothing about when the recipient will check their mailbox.

**Voluntary gateway payment.** If privately configured on A, an immediately verified external debit can produce a separate five-minute offer for 1 sat. A 21 sat payment still pays the recipient 21 sats. Accepting the offer makes a second Ark transfer, bringing the total to 22 sats. Skipping costs nothing extra. No new wire opcode, routing toll or deduction is involved. The gateway cannot set the payout address in a packet. Recovery never creates an offer. See [consent, address reuse and privacy](docs/payments.md#optional-1-sat-gateway-fee).

### Send, request or pick up between peers

These are logical events. Each station performs its own wallet work between events. In Gateway mode that work can require many radio exchanges.

| Operation | First message | What authorizes the debit | After local debit verification |
| --- | --- | --- | --- |
| Direct send | Payer sends `D` | The original offer authorizes payment when the peer returns `A` with a fresh address. | Payer sends `S`. |
| Gift | Payer sends `G` | The peer chooses pickup and returns `C` with a fresh address while the offer is valid. | Payer sends `S`. |
| Request | Recipient sends `R` with its address | The payer reviews and explicitly approves the stored request. | Payer sends `S`, or queues the notice if disconnected. |

A gift reserves funds in the payer's local journal. It carries no bearer key or prepaid coins. The payer must be reachable to complete pickup. A wallet-equipped B can approve an already delivered request during a radio outage. A relay-only B cannot pay it.

All messages for one payment reuse the same ID, amount and expiry. A changed amount, expiry or request destination is rejected. A repeated `D` can prompt another copy of the same address after 15 seconds. An `S` prompts the recipient to check Bark. A recipient can also check a request after expiry in case it was paid earlier.

### Receive, watch and renew

A can check its mailbox on a schedule. With the [optional mailbox watch](docs/payments.md#pay-or-receive-from-another-ark-wallet), A wraps a signed read with a watch ID. An empty opening read lets B start a Tor-routed subscription. B signals activity over the paired link. A reads the mailbox and checks the credit locally. A watch covers mailbox activity, including payments to previously issued addresses. It discloses mailbox contents and timing to B.

A window lasts up to 900 seconds. Persistent mode renews watches. Optional prefetch holds one read in RAM for up to 15 seconds and requires matching payload and metadata. A missed notice or interrupted subscription falls back to checking the mailbox. A notice alone never changes a balance.

Ark funds are held in expiring virtual transaction outputs (VTXOs). For [delegated renewal](docs/renewal.md#renew-expiring-funds), A records the inputs and monitors Bark's round progress. Verification requires successful refresh movements covering the original inputs, their removal from the spendable set, and distinct spendable replacements with later expiries. Scheduling alone is insufficient. Automatic renewal is opt-in on Signet. Mainnet renewal remains unverified.

### Recovery rules

1. Journal the intended debit before invoking Bark. Store the returned movement ID when available.
2. Treat interrupted sends as uncertain. On restart, an unfinished `sending` entry becomes `uncertain`. Preserve reservations and reconcile with local history. Never submit another debit to repair a lost reply.
3. Match direction, destination, amount and movement where available. Reject ambiguous matches and reuse of another payment's movement. A bound terminal failure can release a reservation. An absent record cannot.
4. Radio retries resend fragments. A receipt retry sends a notice. Neither authorizes a new wallet operation. Keep the journal and wallet together during recovery.

A native Bitcoin send with a lost reply can reconcile against a single matching confirmed wallet transaction after a scan. An [operator review](docs/debit-recovery.md) can mark an unbound debit as locally abandoned only with independent verification and fresh wallet checks. No radio message can clear that lock. Abandonment never authorizes retransmission of a payment.

See [peer and external journals](app/engine.py), [recovery](app/recovery.py) and [renewal verification](app/renewal.py).

## Peer messages

The canonical text is ASCII, at most 200 bytes. Fields are separated by a literal vertical bar. `net` is `BM1` on Signet or `BM2` on Mainnet. Payment and chat IDs are 16 bytes represented by 32 lowercase hex digits. Amounts use decimal integers from 1 to 500 without leading zeros. Expiry is a ten-digit Unix timestamp in seconds.

```text
net|D|id|sats|expiry
net|G|id|sats|expiry
net|S|id|sats|expiry
net|A|id|sats|expiry|address
net|C|id|sats|expiry|address
net|R|id|sats|expiry|address
net|T|id|expiry|base64-utf8
net|Q|challenge
net|P|response
```

The receiver requires a future expiry within 3,610 seconds for payments or 310 seconds for chat. Chat is one printable, nonblank line of up to 108 UTF-8 bytes. A probe uses 24 lowercase hex digits. The response is the first 24 hex digits of SHA-256 over the ASCII challenge followed by `|BARKMESH`. This measures round-trip time. TLS authenticates the peer.

**Compact form.** All six payment operations and long chat use envelope type 5. Integers throughout this document are unsigned and big-endian unless stated otherwise.

| Offset | Bytes | Field |
| ---: | ---: | --- |
| 0 | 1 | ASCII operation |
| 1 | 16 | Binary ID |
| 17 | 8 | Expiry |
| 25 | 2 | Sats, zero for chat |
| 27 | variable | Payload below |

- `D`, `G`, `S` end at 27 bytes.
- `T` appends UTF-8 bytes directly.
- `A`, `C`, `R` append a one-byte suffix count (60–145), followed by that many five-bit symbols in the [codec alphabet](app/protocol.py). Pack the symbols most significant first into the minimum number of bytes, with zero padding at the high end. Include the checksum. Restore `tark1` or `ark1` from the network. Bark validates the destination before payment.

## TLS session

A initiates the connection. B accepts a new session only after authentication. The [Go helper](gateway/main.go) requires mutual certificate validation, TLS 1.3 and the X25519MLKEM768 hybrid key exchange. The transport certificates use Ed25519 signatures. The hybrid claim applies to key exchange on the radio link. Session tickets are disabled.

TLS application protocol negotiation (ALPN) offers `barkmesh/3` variants and a `barkmesh/2` fallback. Both require the same TLS security. The helper builds an ordered list of supported combinations. Do not construct arbitrary combinations from this table.

| v3 suffix in negotiation order | Meaning |
| --- | --- |
| `m` or `c` | Mailbox deltas, or deltas with compact mailbox support |
| `p` | Acknowledgement carried on return data with the full header |
| `w` | Wide selective acknowledgements |
| `s` | Slim post-handshake header, excluding `p` |
| `r`, then optional `d` | Session-long proof references, then cross-session proof inventory |
| `a` | Explicit acknowledgement on eligible slim data |
| `i` | Invoice packing on the preferred v3 profile when both sides opt in |

The helper's readiness bytes are local only. Reconnects start fresh sequence numbers, outstanding calls and session dictionaries. The optional proof store can restore matching entries through a new authenticated inventory exchange. Use matching software and frame sizes on both ends. ALPN does not negotiate every application feature or configured limit.

## Application envelope

Inside the TLS byte stream, each message starts with nine bytes, followed by exactly the declared body length. TLS record boundaries do not delimit messages.

```text
type_and_flags : u8     correlation_id : u32     body_length : u32     body : bytes
```

Bit 7 selects Mainnet, bit 6 selects Mesh mode. Zero in both selects Signet Gateway mode. The low six bits identify the operation. A mismatch in the top two bits rejects the message. The correlation ID is independent of a peer payment ID.

| Type | Name | Direction and body |
| ---: | --- | --- |
| 0 | CHAT | Either way, ID 0. Canonical text including probes and short chat. |
| 1 | CALL | A → B, nonzero RPC ID. One outstanding call at a time. |
| 2 | RESULT | B → A, matching RPC ID. Ordinary result. |
| 3 | FAILURE | B → A. Call-specific error or gRPC status. |
| 4 | PACKED_RESULT | B → A. Decode using the pending request's method. |
| 5 | COMPACT | Either way, ID 0. Binary peer message. |
| 6 | UNCHANGED | B → A. Reuse a matching previous result for a supported conditional read. |
| 7 | FRESH_RESULT | B → A. Independently encoded reply. |
| 8 | FLOW | v3, either way, ID 0. One byte, 1 pauses peer events and 0 resumes them. |
| 9 | NOTICE | v3, B → A, nonzero watch ID. ASCII A for active, R for ready, E for ended, L for Lightning activity. |

Only Gateway mode carries calls, replies and watch notifications. Late replies without a matching waiter are discarded. The ordinary message ceiling is 16 KiB. With `BM_LARGE_RPC=1`, types 1, 2, 4 and 7 can carry up to 128 KiB each. Selected local proofs can expand to 512 KiB subject to method-specific checks. Chat and notice limits stay unchanged.

## Gateway calls

The first byte of the CALL body determines how B interprets the remaining bytes. B selects upstream destinations from its configured network. A cannot choose an arbitrary host or URL.

An ordinary Ark request starts with three bytes for method, protocol version and ASCII user-agent length, then the agent (1–100 bytes) and serialized request. Valid versions are 0, 4, 5 and 6. The [method registry and codec](app/arkrelay.py) define these assignments in decimal.

| Code | Operation |
| --- | --- |
| 0 | Chain adapter. Only supported Esplora reads and explicitly enabled Signet broadcasts. |
| 1–6 | Handshake, Ark info, VTXO lookup and status by single ID or list |
| 7–9 | Register VTXO transactions, register VTXOs, request Arkoor cosignature |
| 10–12 | Post Arkoor message, read mailbox, post recovery VTXO IDs |
| 15 | Optional BOLT11 submethod. A watch request uses the special byte `8f` in hex. |
| 16–21 | Exact compact mailbox read headers for barkd/0.9.3 then bark/0.9.3, each in version order 4, 5, 6 |
| 22–27 | Next round time, submit participation, round status, leaf cosignature, forfeit nonces, forfeits |
| 28 | Conditional round status with a 32-byte prior digest |
| 29 | Plain offboard submethod. The delta flag changes the interpretation. |
| 30 | Watch wrapper followed by a four-byte watch ID and mailbox read. Zero ID alone stops a watch. |
| 31 | Negotiated proof inventory |

For ordinary methods, the high bits of the method byte indicate packing (`0x80`), a reference (`0x40`) or a delta (`0x20`). Only defined combinations are valid. In particular, delta plus 29 or 30 identifies a compact registration delta. These bits are separate from the network flags in the application envelope. Known metadata can use a second byte of `0x80 | version` for barkd/0.9.3 or `0x90 | version` for bark/0.9.3. Unmatched agents keep the full header.

**Optional services.** BOLT11 requires v3 on the relay, explicit enablement and Tor. The gateway can see invoices and claim preimages. Bitcoin offboard and broadcast require v3, Signet, Tor and explicit enablement. Signed transactions are visible to B. A broadcast begins with the two bytes `00 0c`. See [Lightning](docs/experimental-rails.md#lightning-on-signet) and [Bitcoin on Signet](docs/experimental-rails.md#bitcoin-on-signet) for scope and operator controls.

### Compression and state

The encoder compares candidates in radio fragments where possible. A smaller byte count can still cost the same number of transmissions.

- **Exact headers** replace known metadata with fixed codes. A mailbox read can carry an eight-byte inventory hint when it fits without another fragment. A mismatch disables that optimization.
- **Proof reuse** draws on eligible registrations and incoming output lists. Range patches refer to matching slices and include unmatched bytes as literals. A reverse search can find short matches between aligned probes. Receivers check bounds and commitments before accepting reconstructed data.
- **Fresh responses** can use independent compression without retaining the contents as a dictionary. Lightning payloads do not enter proof dictionaries.
- **Persistent cache** is off by default. When negotiated, a new session can compare up to four saved registration hashes and select matching entries. Proof files are sensitive. A digest match checks reconstruction against the supplied commitment. It cannot establish that B returned truthful upstream data.

See [compression details](docs/compression.md#how-compression-works), [proof storage](app/proofstore.py) and [codec tests](test/test_packing.py). For method-specific variants the current encoder and decoder are authoritative. This reference does not promise compatibility with an independent implementation.

### Invoice packing

Both peers must negotiate the `i` suffix. Under method 15 the packed InitiateLightningPayment submethod is `0x81` instead of `0x01`. StartLightningReceive, CheckLightningReceive and PrepareLightningReceiveClaim use FRESH_RESULT instead of RESULT for packed replies. The preparation reply nests the invoice in its first submessage. Other Lightning messages keep their original format.

Only the first length-delimited protobuf field 1 is rewritten, updating its length and the enclosing length if nested. The first invoice byte is `0x40 | network << 4 | amount_length`. Network 0 restores `lnbc` and 1 restores `lntbs`. The next bytes encode the amount two symbols per byte, high nibble first, using `0123456789munp` with a trailing `0xf` for odd lengths. A minimal unsigned protobuf varint gives the number of words after the separator `1`. The words use the Bech32 alphabet, five bits each in big-endian order, with zero padding on the left. The original checksum stays in the stream.

The encoder keeps the original bytes for unsupported forms or when the estimated fragment count does not decrease. The decoder enforces canonical lengths, amount syntax, padding, the 1,200-byte invoice bound and the original RPC limit. Bark validates the restored invoice. No dictionary, reply cache or additional request is involved.

## Radio transport

[Radio filtering](app/radio.py) requires directed Meshtastic PKI-encrypted `PRIVATE_APP` traffic from the paired peer, checks the configured public identity and rejects MQTT delivery. The sender sets `wantAck=False`. BarkMesh supplies its own receipts. A packet carries a fragment of the TLS byte stream or a link acknowledgement.

| Header | Layout in bytes | Use |
| --- | --- | --- |
| Full, 16 bytes | ASCII `PQ2` (3), session nonce (8), sequence (4), operation (1) | Handshake and default data |
| Slim, 8 bytes | Session tag (4), sequence (3), operation (1) | Negotiated after pairing |

A chooses an eight-byte nonce and sends the first ClientHello fragment alone with sequence 0 and operation 0. Each direction counts data fragments independently from zero. The slim tag takes the first four bytes of SHA-256 over ASCII `barkmesh-slim-v1` followed by the nonce, then sets the high bit of the first byte. It routes fragments to a session. B waits for a slim packet from A before switching its outgoing data to slim headers.

Both stations configure the same frame ceiling, one of 200 (default), 208, 216, 217, 218 or 219 bytes. Subtract the radio header to get TLS stream capacity. For one application message in a single unpadded TLS 1.3 record, also subtract 22 bytes for TLS and 9 for the envelope. A 200-byte full frame fits 153 body bytes. A 219-byte slim frame fits 180. A bundled slim receipt consumes another three bytes when present.

### Acknowledgements and repair

Let `n` be the window size and `i` its zero-based index. A data fragment's sequence is `base + i`. Bit `i` of a receipt mask means fragment `i` arrived. Window receipts use the base sequence. Operations below are hexadecimal before any bundled acknowledgement.

| Window | Data operation | Receipt |
| --- | --- | --- |
| 1 | `00` | `01`, same sequence, empty body |
| 2–4 | `10 OR ((n − 1) << 2) OR i` | `40 OR ((n − 1) << 4) OR mask`, empty body |
| 5–16 | `n − 1` | `02` followed by a two-byte mask |

For grouped data, set bit `0x20` on the last fragment sent in a burst to request a receipt. The decoder buffers out-of-order fragments. Nonfinal pieces fill the fragment capacity. Conflicting copies fail the session. A complete window is delivered in order once.

A partial receipt triggers repair of the missing indices. A lost receipt triggers a repeat of the last receipt-requesting fragment. The receiver can acknowledge an already completed window again. The normal limit is five attempts. Slim Short Turbo allows one extra attempt for a single outstanding fragment. Pairing uses individual acknowledgements at 200 bytes and at most four per window at larger sizes. Wide windows require both peers to opt in.

When negotiated, bit `0x80` on return data carries an explicit acknowledgement. The full header splits its sequence field into two 16-bit values, outgoing sequence first and acknowledged sequence second. Slim mode prepends a three-byte acknowledged sequence to an eligible standalone data fragment. An ordinary receipt is used if bundling cannot fit.

## Test vectors

**21 sat direct offer.** The following synthetic Signet Gateway message uses ID bytes 00 through 0f and expiry 1800000000. It tests serialization independently of wall-clock acceptance. Spaces in the hex are for readability.

```text
BM1|D|000102030405060708090a0b0c0d0e0f|21|1800000000

05 00000000 0000001b
44 000102030405060708090a0b0c0d0e0f 000000006b49d200 0015
```

The first line of hex is the envelope. The 27-byte body starts with ASCII D. On Mainnet in Mesh mode the envelope starts with `c5`, and the canonical text starts with `BM2`.

**Window repair.** For a four-fragment window starting at sequence 10 decimal, operations are `1c 1d 1e 3f`. If index 1 is missing, the receiver replies with `7d` at base 10. The sender retries only sequence 11 with operation `3d`. The full receipt is `7f`.

**Mailbox header.** A ReadMailbox call with agent `barkd/0.9.3` and version 6 starts with compact byte `12` hex (18 decimal), followed by the original request bytes. This is the CALL body, excluding the nine-byte envelope.

Run the [offline tests](docs/testing.md#tests) with simulated radio queues. [Peer encoding](test/test_transport.py), [session and loss recovery](test/test_gateway.py), [wallet state](test/test_engine.py) and [watch handling](test/test_mailwatch.py) cover different layers. For measurements, distinguish [actual transfers](docs/results/payments.csv) from [synthetic radio trials](docs/results/mailbox-gaps-2026-12-23.md).
