# What fits in a radio packet?

Open the dashboard route for packet counts, total transmitted and received bytes, retries and the last received signal for each station. The counts cover the active link session. The timer above the progress bar measures the current wallet call. A single payment may require several calls.

A 200-byte packet leaves 153 bytes for one application payload after the fragment header, application framing and an unpadded TLS record. A synthetic address request fell from 184 bytes to 107. A mailbox read fell from 166 to 153. Both went from two data packets to one.

Payment offers and notices use 27 bytes instead of 52. Reusing a recent registration brought one related output down from five data packets to four. The receiver checks the reconstructed bytes against a full SHA-256 commitment. Upgrade both stations together for the new encodings.

**Experimental grouped acknowledgements.** The default `BM_ACK_WINDOW=1` acknowledges each packet. Try `2` on an upgraded pair. To use wide selective ACKs, **both stations must set a window of 5 through 16**. They can choose different widths within that range. If either peer does not offer wide ACKs, each sender uses at most four packets. Expand the route to see the active width.

Pairing acknowledges each fragment individually with 200-byte frames and uses at most four per group with larger frames. After pairing, a wide ACK uses two bytes to identify which fragments arrived. The sender retries gaps. If the final receipt goes missing, the sender probes with one fragment and the receiver repeats the receipt without delivering the data twice.

**Larger encrypted frames.** Set the same `BM_FRAME_BYTES` on both stations. Start at `200`, then try `208` on compatible radios. The largest verified setting on the 2.8.3 Alpha bench pair was `219`. With an eight-byte slim header, that leaves 211 bytes per full TLS stream fragment. If pairing fails, return both to `200` and keep peer pinning and encryption enabled.

For these Private App packets the [255-byte radio limit](https://github.com/meshtastic/firmware/blob/v2.8.3.65961e2/src/mesh/RadioInterface.h#L19-L21) includes a 16-byte mesh header, 12 bytes of PKI overhead and eight bytes of protobuf framing. The latter includes a [two-byte bitfield added by the firmware](https://github.com/meshtastic/firmware/blob/v2.8.3.65961e2/src/mesh/Router.cpp#L1206-L1209). At 220 or 221 bytes the packet exceeds the [firmware size check](https://github.com/meshtastic/firmware/blob/v2.8.3.65961e2/src/mesh/Router.cpp#L1298-L1301) before hybrid TLS can pair. [Frame probes](results/phase1-frame-probes.csv)

**Compact radio header.** Set `BM_SLIM_HEADER=1` on both updated stations to negotiate an eight-byte header after hybrid TLS pairing. The ClientHello and handshake retain the full 16-byte header. The compact header has a 31-bit session tag and 24-bit sequence number, saving eight bytes per post-pairing fragment. Peers without slim support retain the full header. Meshtastic PKI and pinned hybrid TLS remain required.

**Direct neighbors.** `BM_HOP_LIMIT=0` prevents relays from forwarding BarkMesh packets when A and B can hear each other directly. The default remains `1` for a path through one relay. The zero-hop trial above delivered both proof-sized calls, but did not establish a speed advantage. Do not use zero hop if the stations depend on a relay.

**Check whether a relay was used.** On radios that report the initial hop count, subtract the remaining limit from the starting limit on each received packet. In the [Long Fast test](results/long-fast-hops-2026-12-23.md), all nine exchanges arrived directly, even with forwarding allowed. A separate two-relay simulation succeeded with a limit of 2.

**Reduce extra packets just after pairing.** Rebuild the Go TLS helper on both stations to use larger records from the first exchange. In a [Short Turbo radio test](results/record-sizing-2026-12-23.md), two exchanges near packet boundaries took 44 transmissions instead of 51. The broader simulation saved 0.32% across 400 matched replies.

**Recover one missing fragment on Short Turbo.** With slim headers negotiated, a sender can make one final attempt after five tries if just one fragment remains. This costs up to one more acknowledgement interval for that window. The [radio test](results/short-turbo-recovery-2026-12-23.md) recovered two controlled losses with no extra traffic on clean exchanges. A radio timeout alone is never a reason to repeat a payment.

**Combine acknowledgements with replies.** Rebuild both stations and their TLS helpers. Set `BM_PIGGYBACK=1` on both sides to opt in. With `BM_SLIM_HEADER=1`, a short reply can carry a three-byte acknowledgement and save one radio transmission. Both peers must negotiate the same profile. An older slim peer continues to use separate acknowledgements. Full-header peers keep their existing format.

On Short Turbo, the next request can also acknowledge a reply that already carried an ACK. The receiver allows up to 4 ms for this. Station B skips the extra wait if its last data packet carried no ACK. In [two-radio tests](results/chain-ack-2026-12-23.md), four immediate calls typically used nine transmissions instead of twelve. When every reply was delayed, both versions used thirteen.

For a short standalone packet, the slim receiver allows up to 12 ms for a reply. If the reply takes longer or lacks three spare bytes, the receiver sends the ACK separately. One-way traffic can incur that wait. Selective ACKs and full-size fragments keep their usual format. The dashboard route shows the combined ACK count. [Two-radio results and timings](results/slim-ack-2026-12-22.md)

In the [live Signet gateway test](results/signet-ack-2026-12-22.md), four consecutive read-only Ark calls used **13 packets**. Spacing the calls 350 ms apart used **16 packets**. Repeating the same two cached server information requests used no radio packets.

The [timing trial](results/history.md#payment-timing-over-two-radios) used `BM_FRAME_BYTES=208`, `BM_ACK_WINDOW=4` and `BM_PIGGYBACK=1`. The [Meshtastic modem preset](https://meshtastic.org/docs/configuration/radio/lora/) is a separate radio setting. BarkMesh leaves it unchanged. Match both radios and check link reliability at the intended distance before choosing a faster preset.

On a simulated link, a 15-fragment mailbox reply took **19 total packets instead of 30** with a window of four. This counts the reply and radio acknowledgements only. Actual payment times depend on signal, radio buffering, other traffic and how quickly the wallets verify the payment. Compare retries and verified times on your test pair before choosing a window.

**Upgrade both stations together**, including the TLS helper. The peers negotiate BarkMesh v3 during the hybrid TLS handshake. A previous helper can negotiate v2, but older gateways may lack the new chain queries. Check the negotiated version in the route details. [See the upgrade steps](../CHANGELOG.md#upgrade-notes).

When the receiver has 32 queued events, v3 pauses new chats and offers at the sender. Replies and existing payment messages can still pass. New work resumes at 16 events. If a burst fills all 64 slots, the station closes the session and reconnects. Queued events survive a reconnect within the running process. Check payment history before acting on an interruption.

The gateway can also send an Esplora block header in one 80-byte payload. Station A reconstructs the hexadecimal response and checks the header against the requested block ID, even when the gateway sends the full text. This check cannot establish that the gateway reported the correct chain tip. Matching Ark handshake and server information requests can reuse replies for up to one hour within a session. Changes to server settings may take that long to appear. This cache does not apply to round status or chain reads.

### Consecutive transaction reads

With `BM_CHAIN_BURST=1`, Station B can keep one Esplora HTTPS connection open over Tor for up to 32 consecutive compact transaction queries of the same kind. Each query still fetches a fresh response, including after a 404. BarkMesh never infers a transaction is missing from an earlier answer. A six-second gap, another kind of call, a response that cannot be reused or the end of the radio session ends reuse. Existing stale-connection recovery allows one new connection for a failed read. Broadcasts and payment commands never use this path.

This experiment defaults to off. **Esplora can directly link the reads on one connection.** Use it only if that tradeoff is acceptable. No radio protocol change is required. In B's transport report, `chain_reads.eligible` counts matching requests and `chain_reads.reuse_attempts` counts attempts to use the open socket. A server can close a socket before the next read, so attempts alone do not establish a speedup.

### Measure a Signet radio window

On the dashboard host, start with both stations idle. Run `python3 test/radio_window.py --seconds 60` for a quiet baseline. Repeat the command and start your test when the measuring message appears. Allow time for the transfer and the final idle reports. Use a longer window for a slow link.

The tool reads the public monitor on loopback every two seconds. It prints aggregate packets, bytes, retries and combined ACKs for both stations. A reconnect, counter reset, stale report or missing idle boundary stops the measurement. If `counts_match` is false, the two stations disagree on packet or byte totals. Check for losses or overlapping traffic.

For one **operator-initiated external Ark payment**, run `python3 test/radio_window.py --until-verified --seconds 180` before starting the payment. The window closes after Station A reports one new verified debit or credit and both radios settle. It ignores confirmations in the starting second, and rejects multiple new confirmations. A clean timeout returns traffic totals with `verification` set to `timeout` and exit code 3. An invalid measurement exits with code 1 and no totals. A timeout cannot establish a payment outcome. It records the direction and aggregate counts without amounts, addresses or identifiers. `observed_after_s` is time from starting the monitor to seeing the status update. For an outgoing payment, `sent` confirms the local debit only.

Add `--bursts` to either command to see separate groups of packets. For example, `python3 test/radio_window.py --seconds 600 --bursts` can show periodic traffic during an idle test. Each group starts at the first observed counter change and ends after both stations publish fresh, unchanged idle counters. The offsets include monitor delay. A payment can span several groups or share one with a background check.

The interval includes background activity. Its duration measures observation time. Use wallet history separately to verify credit. The tool initiates no payment or radio call. [Live counter check](results/signet-ack-2026-12-22.md#checking-the-radio-window-tool)

## Short Turbo range estimate

**Bench tests only.** The [Short Turbo Mainnet trials](results/history.md#short-turbo-on-mainnet) used nearby radios with zero forwarding hops. We have no measured field range for BarkMesh. The examples below describe possible direct paths under ideal conditions. They give neither a maximum distance nor a probability of completing a payment.

Assume 915 MHz, a quiet channel, equal antenna heights over level open ground and no obstructions. [Meshtastic's radio settings](https://meshtastic.org/docs/overview/radio-settings/) list a nominal 140 dB link budget for Short Turbo at 22 dBm with zero antenna gain. Use settings permitted in your region.

| Example path | Minimum antenna height at **each** end for the modeled clearance | Free-space loss | Nominal margin |
| --- | ---: | ---: | ---: |
| 3 km (1.9 mi) | 10 m (33 ft) | 101.2 dB | 38.8 dB |
| 10 km (6.2 mi) | 20 m (66 ft) | 111.7 dB | 28.3 dB |
| 20 km (12.4 mi) | 33 m (108 ft) | 117.7 dB | 22.3 dB |

**How to reproduce the estimate.** For distance `d` in metres and wavelength `λ = 299792458 / 915000000` metres, free-space loss in dB is `20 log10(4πd / λ)`. Subtract that from 140 dB for the nominal margin before any other losses. To clear [60% of the first Fresnel zone](https://meshtastic.org/docs/software/android/user/map-and-waypoints/#line-of-sight) at the midpoint, use `0.6 √(λd / 4) + d² / (8R)` metres. The second term allows for Earth curvature with `R = 6,371,000 m` and no atmospheric refraction. Heights round up to whole metres.

Trees, buildings, interference, antenna placement and cable losses can reduce range. Two hilltops across a valley may have more clearance than two rooftops. The [Meshtastic Site Planner](https://meshtastic.org/docs/software/site-planner/) can help estimate a particular path. A payment requires many packets to arrive in both directions. Receiving a beacon alone cannot establish payment reliability.
