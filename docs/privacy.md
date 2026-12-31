# Two wallet modes, one radio security policy

**Hybrid TLS 1.3 is mandatory for all BarkMesh application traffic in both modes.** There is no downgrade to a Meshtastic-only session.

| Wallet mode | Station A | Station B | What crosses the mesh |
| --- | --- | --- | --- |
| **Gateway** | Loopback and radio only | Radio and upstream access | Chat, offers, addresses, receipts and A's supported wallet requests and replies |
| **Mesh** | Own upstream access | Own upstream access | Chat, offers, addresses and payment notices |

Mesh mode uses the `direct` wallet profile in `./bm network`. The name means each wallet has its own route to Ark. It still uses Tor by default. Only `BM_EGRESS=direct` disables Tor.

Both modes check the pinned Meshtastic peer, require PKI-encrypted radio packets and authenticate both TLS endpoints with separate certificates. TLS uses hybrid X25519MLKEM768 key agreement. Certificate authentication uses Ed25519. Bitcoin and Ark signatures remain classical.

The upstream route is a separate choice. **Tor is the default** for public Ark and Esplora endpoints. Both wallet modes can use it. The gateway terminates the radio TLS session and can see relayed requests, so choose a trusted gateway. Signing material stays with the local wallet. The two containers in this demo share a host, whose administrator remains trusted.

The radio link is peer-to-peer. Payments and renewals require the Ark server. A gateway can delay responses, omit information or misreport chain height. Tor cannot hide A's relayed requests from B. The unlocked demo dashboard controls both wallets. Ark is the default payment rail. You can opt into [Lightning invoices](experimental-rails.md#lightning-on-signet). [Bitcoin on Signet](experimental-rails.md#bitcoin-on-signet) is a separate experiment. Station A verified a Bitcoin deposit and an outgoing payment in separate Signet blocks.

### Optional Tor stream isolation

With [stream isolation enabled](operate.md#1-choose-the-upstream-route), the gateway uses a separate Tor label for A’s mailbox reads and subscriptions. Other Ark calls, including sends and registration of received outputs, share the Ark label. Chain queries and the Signet faucet each have their own label. Labels last until the broker restarts.

This requests separation by service. Two payments may share a circuit, and separate circuits can use the same exit. Ark can link a mailbox read with the registration of the same outputs. If B has its own wallet, its Ark traffic uses the same route as A’s sends. The [Signet test](results/README.md#signet-with-separate-tor-streams) verified separate gateway connections. It could not establish which circuits the proxy used.

## Privacy and scope

Keep `.env`, `data/`, backup files, device output, logs, screenshots and unlock codes out of source control. Use the synthetic preview for demonstrations. [Meshtastic packet headers](https://github.com/meshtastic/meshtastic/blob/master/docs/about/overview/mesh-alg.mdx) can expose node numbers. Review the radios' location, NodeInfo and MQTT settings. Tor protects the configured upstream route. It cannot hide radio activity.

BarkMesh is an independent project. Related work includes [LOS Mesh](https://github.com/jvxis/brln-os-light/blob/master/docs/LOS_MESH.md) for Lightning workflows and [Meshtastic Bitcoin Core Bridge](https://github.com/BTCtoolshed/MeshtasticBitcoinCore_Bridge) for transaction broadcast. BarkMesh focuses on carrying a locally signing Bark wallet's two-way Ark operations over radio.
