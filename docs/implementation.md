# Implementation notes

### Protocol v3

- The peers negotiate v3 during the mandatory hybrid TLS handshake. A previous helper can still negotiate v2. The new offer added 11 bytes and no handshake packets across all four helper combinations with both supported frame sizes.
- **Round status.** Every poll still reaches Ark. If the gateway loses the previous reply, it can use a fresh raw DEFLATE stream for a conditional poll. A changed reply can also use the prior bytes from this session as a dictionary. A random control stayed uncompressed.
- **Output registration.** One-byte selectors can combine previously received outputs and registered change. The receiver reconstructs the ordered list and checks its full SHA-256 digest. It rejects missing, stale or conflicting references.
- **Other Ark replies.** Selected output lookups, cosigning replies and forfeit nonces can use a fresh, bounded stream per response. The encoder keeps the original bytes if compression saves no data packets. The shared-history lookup fixture fell from 39 to 19 fragments.
- **Busy links.** A station with 32 queued events can pause new chats and offers while allowing payment notices and wallet replies through. In simulation, a payment notice and a wallet reply both arrived while 32 chats were waiting.

### Mailbox compression and registration boundaries

- The TLS handshake negotiates mailbox support with `barkmesh/3m` or `barkmesh/3mp`. Both peers keep at most four successful registrations per session. A includes a hint only when it fits in the existing request packets. Different histories use the ordinary reply on the same Ark call.
- For a single payment, B compares the best ordinary reply against a DEFLATE stream using a recent registration as a dictionary. A checks the full source and reply hashes, including the reconstructed checkpoint and pagination flag. Mixed batches stay literal. Reconnecting clears the history.
- On a simulated 208-byte link, shared output history reduced a 2,953-byte ordinary reply to 733 bytes, **16 data packets to 4**. Mismatched histories kept all 16. Each read reached the simulated Ark service once.
- Registration encoding now counts the compact metadata that will actually travel. In a sweep of 768 synthetic payloads per frame size, 52 cases saved a packet at 200 bytes and 45 saved one at 208 bytes. No case added a packet. For example, a 191-byte registration became 159 bytes and fit one 208-byte frame.

### Combined acknowledgements

- Set `BM_PIGGYBACK=1` on both stations to try combining the final acknowledgement with the next data packet. The TLS helpers negotiate `barkmesh/3mp` when both support mailbox compression, or `barkmesh/3p` for combined acknowledgements alone. Peers without either capability keep regular acknowledgements.
- A short final fragment can wait up to 0.8 seconds for a response. Partial windows and full-size fragments still receive their normal acknowledgements. If there is no reply, the station sends a separate receipt.
- A combined packet carries two absolute 16-bit sequence numbers in the existing header. The sender switches back to the ordinary 32-bit representation when the numbers no longer fit. No payload bytes are removed from the TLS stream.
- A simulated exchange of three requests and three replies used one separate acknowledgement instead of six. Tests cover a response that starts before the local socket write returns, unequal peer capabilities, a lost reply followed by a duplicate, an idle link and the sequence boundary.

### Pairing and packet efficiency

- On two physical radios, enabling the 208-byte profile with a window of two reduced the largest pairing group from 11 data packets to 10. Station A paired in 95.3 seconds after taking 135.5 seconds in the previous run. The new run had one retry at each end. Radio conditions vary.
- On a simulated link, 200-byte frames with individual pairing acknowledgements used 23 data packets and 23 acknowledgements. With `BM_FRAME_BYTES=208` and `BM_ACK_WINDOW=2`, the same handshake needed 22 data packets and 13 acknowledgements. The largest group fell from 11 data packets to 10. Twenty trials in each profile with a deliberate drop and duplication at each end measured 48 and 37 transmissions respectively. Both station configurations must match.
- One-byte selectors for previously received outputs made all 192 synthetic permutations fit one packet, up from 168. The test covers every ordering of two, three or four distinct outputs at six sizes. Both ends verified the original bytes.
- Both peers must run the new encoding. A queued registration chooses its reference only after earlier calls finish. In a concurrent mailbox test that shrank an 837-byte registration to 34 bytes. Two concurrent copies of the same registration made one upstream call.
- B can reuse the HTTPS connection for successive public chain reads within a single radio request. The connection closes after the request. A stale connection can trigger one retry of a read-only GET. No payment is resubmitted.
- Confirmed funding replies can carry a fresh tip and block ID. A checks the values even on a repeated lookup. This saves two radio round trips when the bundle fits. Large replies retain separate checks.

### Radio traffic and dashboard

- A reconnect now counts distinct partial fragments and new acknowledgements as progress. A delayed first fragment followed by a lost second fragment recovered in the original handshake in twelve consecutive simulations. Duplicate packets cannot extend the stall deadline.
- A manual `probe` reports elapsed time in the activity log for a verified response within 60 seconds. It adds no background polling.
- The monitor shows the gateway and Tor in the payment route, announces pending sends before Bark responds and keeps the newest 25 log entries. Local wallet startup retries share one notice. Persistent failures still surface.
- Expand the route for per-session radio counts, signal and retries. The progress bar shows the elapsed time of the current operation. Reading these reports adds no radio traffic.
- `./bm status` reads the most recent station reports without contacting the wallets. It labels stale reports and separates their timestamps from the radio measurements. Oversized uncompressed RPCs return a size error before using the radio.
- The transport groups complete TLS records already in the local queue. It never waits for more bytes to fill a packet. Verified application events survive a radio reconnect within the station process.
- Idle mesh balance and renewal checks now wait five minutes from completion. Chat and probes no longer force balance reads. Spend checks still use live balances.
- The dashboard separates funds in a round from spendable sats and lists external Ark receipts without exposing addresses. Confirmed failed or canceled external debits stop blocking spending when their destination, amount and movement ID match.

### Payment verification and recovery

- A new peer payment checks for an unused destination. The station stores that check and the debit reservation in one journal transaction. An earlier external payment cannot verify a new peer request. A timeout without evidence stays unresolved.
- An exact failed or canceled peer debit releases its reservation, including after restart or the last recovery attempt. A simulated delegated renewal proceeded after verification. The dashboard keeps unresolved debits visible and counts them across the full journal.
- Signet operators can review an unbound peer payment by full ID after ten minutes. The terminal-only command checks for late settlement and refuses conflicting history. A cleared record stays in the journal, and its destination remains unavailable for another send.
- An operator can review a timed-out Signet send without resubmission. The journal reserves submitted peer payments and retains successful debits when a receipt notice fails. An oversized funding response pauses automatic renewal polling until a manual check.
- Offline preview coverage now includes sending, gift pickup and paying requests on simulated Signet and Mainnet. The gateway fixtures now expose a debit only after submission.

### External Signet transfers

- A mesh-only station can now review and send to a compatible Signet Ark address, generate a fresh address and check its mailbox over the gateway. The operator reviews the full address and amount. Only a matching, unused ticket can submit a send.
- External transfers have a separate journal. A delayed reply pauses new spending until the debit is verified. Earlier payments to the same destination cannot satisfy a new transfer. The monitor omits external addresses and tickets.

### Request and collect over the mesh

- Station A can request sats from Station B without an Internet route. The dashboard shows the approval deadline, amount, network and paying station. Use `PREVIEW_GATEWAY=1` for a clean simulation.
- B can approve a delivered request while A is away. A restart preserves pending receipt notices. Retrying a notice never repeats a payment. A can check a late receipt even after the approval deadline.
- A synthetic 42-sat request crossed the hybrid link in one data packet. After reconnecting, A rejected a mismatched 41-sat credit and accepted the matching receipt. Replaying the request produced one total debit.
- Chat and Monitor show the time from wallet submission to both verified histories. The original start survives a restart. Payment notices are best effort. The receiver can still check its own receipt if the link drops after the notice enters the TLS socket.

### Gateway and wallet renewal

- Station A can request a delegated Ark round through Station B. Bark signs locally. The dashboard shows the earliest expiry and asks the operator to approve the reviewed outputs. A change to the inputs invalidates that approval.
- Gateway mode keeps A in manual sync. BarkMesh checks approved and scheduled renewals. Bark's background refresh scheduler and automatic exit progression are disabled on A.
- The station records the request before submission. If the reply is lost, it checks the existing round after reconnecting. It never automatically resubmits the request.
- **Renewed** requires successful refresh history and spendable replacement outputs with later expiries. An accepted request or a radio acknowledgement is insufficient.
- The gateway relays six additional Bark calls for round timing, submission, status, cosigning and completion. Interactive round streaming is outside this release.
- New outgoing payments pause while a renewal is unresolved. A rejected input set gets a separate result. When a response is uncertain, `refresh --abandon` checks the rounds, original spendable outputs and history before clearing local tracking. It never cancels a server round or resubmits a request.
- The approval dialog shows the remaining review time and waits for the two-second radio action limit before enabling the next action.
- The relay now allows the exact read-only `GET /tx/{txid}` lookup Bark uses for funding confirmations. A checks the transaction ID. A simulated round stayed pending while unconfirmed and completed after confirmation. Expired outputs get no approval ticket, and an already-expired replacement cannot prove renewal.
- A confirmed funding transaction now needs valid block details, a height within the reported tip and a matching block ID at that height. A repeated response goes through the same checks.
- A completed round whose replacements have expired can leave review without being marked renewed. A new payment requires a fresh check for expired spendable outputs. Ambiguous history or a regressing tip keeps spending paused.
- The Mainnet fixtures exercise explicit payment and renewal approval, radio reconnects and replay protection. A synthetic 144-output response above the former raw size limit passed over the encrypted relay. Oversized results produce a distinct warning in renewal status.
- The station remembers oversized lookups that occur between renewal checks. The dashboard explains how to check the original round and what to do if one expired output blocks renewal.

### Transport and network controls

- **Hybrid TLS 1.3 is mandatory in both wallet modes.** Both stations use mutual certificate authentication and X25519MLKEM768 key agreement. Removed the legacy application-message path and the manual NodeInfo announcement command.
- Tor is the default upstream route. The broker sends destination names to an operator-supplied Tor SOCKS5 proxy. Failed proxies never trigger direct access. Operators can explicitly choose a direct Internet connection.
- Signet and Mainnet have separate wallet, journal, report and transport directories. The radio protocol rejects network mismatches. Mainnet spending and renewal require explicit confirmation.
- The dashboard shows a horizontal route on desktop and mobile, a mountain dog logo and a separate network selector. A delayed wallet report retains its last balance with an age label. The offline preview has independent simulated balances for each network.
- A smaller illustrated diagram compares Gateway mode with Mesh mode. The expanded dashboard route shows retry and reconnect counts. Browser requests require a single loopback Host.
- Station B keeps its current session during a replacement handshake. It accepts at most one candidate at a time and switches only after mutual hybrid TLS authentication. It remembers timed-out candidates to ignore repeat fragments. A stalled candidate can delay a genuine reconnect until its slot is free.
- Station A checks both compressed and literal block headers against the requested Bitcoin block ID. It still relies on the gateway for chain tip information.
- `./bm network` names the wallet mode. The setup check distinguishes partial proxy availability from a total outage. Renewal review explains missing history, the wrong state and a disconnected radio separately.
- `./bm doctor` checks configuration, device paths, certificate dates and proxy handshakes. `./bm test` runs the offline checks and all 26 synthetic comparisons. The shared dashboard and broker image omits the radio tooling.
