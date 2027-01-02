# Station settings

Use [.env.example](../.env.example) as the template for a **fresh** pair. Keep the populated file private. The [offline preview](setup.md) needs none of these settings. Use [the operator guide](operate.md) to choose the network, provision the stations and check their routes. Signet is the default. Gateway mode is selected separately with `./bm network signet gateway`.

A value of `0` disables a switch and `1` enables it. The word *empty* denotes an unset value. Change radio settings on a test pair first. Finish pending operations before restarting either station.

## Hardware and routing

| Setting | Default | Meaning |
| --- | --- | --- |
| `RADIO_A` | `/dev/radio-a` | Replace with A's stable serial path. |
| `RADIO_B` | `/dev/radio-b` | Replace with B's stable serial path. |
| `RADIO_GID` | `20` | Numeric group for both serial devices. [Check device permissions](operate.md#connect-the-radios) on the Linux host. |
| `NODE_A` | `empty` | A's own eight hexadecimal digits, without the leading exclamation mark. |
| `NODE_B` | `empty` | B's own eight hexadecimal digits. |
| `PIN_A` | `empty` | A's own Meshtastic public key fingerprint from `identify.py`, 64 lowercase hexadecimal digits. |
| `PIN_B` | `empty` | B's own Meshtastic public key fingerprint from `identify.py`. Compose supplies each peer with the opposite pin. |
| `BM_EGRESS` | `tor` | Fail closed when proxies fail. Only `direct` opts out of Tor. Both routes require hybrid TLS on radio. |
| `TOR_SOCKS` | `empty` | Required for Tor. Comma-separated trusted private IPv4 and port pairs. |
| `BM_TOR_ISOLATE` | `0` | Experimental stream separation. Requires Tor listeners with IsolateSOCKSAuth. |
| `BM_CHAIN_BURST` | `0` | Experimental. Let Gateway B reuse one HTTPS connection over Tor for consecutive transaction reads. [Limits and privacy](radio-tuning.md#consecutive-transaction-reads). |
| `BM_RELAY_ONLY` | `0` | Gateway B has [its own wallet](operate.md#two-wallets) at `0`. Use `1` for [relay only](operate.md#one-wallet-and-a-relay-only-gateway). Check with `./bm gateway plan` before starting. |

## Radio and compression

| Setting | Default | Meaning |
| --- | --- | --- |
| `BM_ACK_WINDOW` | `1` | Send 1–16 fragments per acknowledgement window. Higher values can increase retries on a noisy link. |
| `BM_FRAME_BYTES` | `200` | Use the same size at both ends. Supported sizes are 200, 208, 216, 217, 218 and 219. |
| `BM_HOP_LIMIT` | `1` | Range 0–7. Use zero only for direct radio contact. |
| `BM_SLIM_HEADER` | `0` | Compact headers after pairing on upgraded peers. |
| `BM_PIGGYBACK` | `0` | Allow both peers to combine acknowledgements with replies. |
| `BM_LARGE_RPC` | `0` | Both peers. Raises the encoded limit from 16 to 128 KiB and permits up to 512 KiB of raw proof data locally. |
| `BM_CPU` | `auto` | Load the self-tested portable C matcher if available. Fall back to Python. Use `off` for Python only. |
| `BM_PROOF_CACHE` | `0` | Gateway pair. Retain private proof history on disk across sessions on both stations. |

See [radio tuning](radio-tuning.md) and [proof reuse](compression.md) for compatibility and privacy tradeoffs.

## Wallet and inbox

| Setting | Default | Meaning |
| --- | --- | --- |
| `BM_MAILBOX_WATCH` | `0` | Tor Gateway pair. Use `1` for a 15-minute receive watch or `persistent` for repeated watches. B gains ongoing mailbox visibility. |
| `BM_MAILBOX_PREFETCH` | `0` | B starts a speculative Tor read on a mailbox alert. Requires a watch. |
| `BM_AUTO_RENEW_SIGNET` | `0` | Authorizes recurring Signet renewals and associated fees on Gateway A. Disabling leaves submitted rounds to verify. |
| `BM_GATEWAY_FEE_ADDRESS` | `empty` | Set on A to offer a separate, optional one-sat gateway payment. Keep the payout address private. |
| `BM_LIGHTNING` | `0` | Experimental BOLT11 over Tor. Enable on both stations. [Mainnet](experimental-rails.md#lightning-on-mainnet) defaults to manual settlement checks. |
| `BM_LIGHTNING_PACK` | `0` | Both Tor Gateway peers. Opt into packing BOLT11 text when it saves at least one radio fragment. Requires Lightning and updated TLS helpers. |
| `BM_LIGHTNING_AUTO` | `0` | Both Tor Gateway peers. `1` enables Signet checks. `receive` offers [one Mainnet sync per approved invoice](experimental-rails.md#lightning-on-mainnet). |
| `BM_LIGHTNING_GRACE` | `0` | A only. `1` waits up to 250 ms for an active mailbox watch before a [Mainnet Lightning fallback](experimental-rails.md#optional-automatic-receive-check). Requires `BM_LIGHTNING_AUTO=receive` and mailbox watches. |
| `BM_ONCHAIN` | `0` | Experimental Signet Bitcoin over Tor. Both stations must opt in. |

Review [inbox visibility](inbox.md), [renewal](renewal.md) and [experimental payments](experimental-rails.md) before opting in.
