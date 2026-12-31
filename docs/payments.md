# What travels over the radio in Gateway mode?

**Does B say Relay only?** Use [Ark on Station A](#pay-or-receive-from-another-ark-wallet) for external payments. Paying B directly, picking up a gift or requesting a payment from B requires a second wallet.

Imagine paying Station B from an off-grid cabin. Station A has a Bark wallet and a Meshtastic radio, but no Internet connection.

1. **Ask for an address.** A sends the offer over Meshtastic. B's wallet returns a fresh Ark address.
2. **Sign locally.** A's [Bark](https://gitlab.com/ark-bitcoin/bark) wallet prepares the payment. Its Ark and chain clients talk to adapters on loopback.
3. **Cross the radio link.** BarkMesh packs the allowed requests, encrypts them with hybrid TLS and splits them into acknowledged radio packets. B forwards the requests to fixed upstream services.
4. **Bring the answer back.** A receives the cosigning and delivery responses through the mesh. The dashboard checks the two wallets' histories for a matching debit and receipt.

The same path can carry mailbox reads, registration of received outputs, selected Bitcoin chain queries and delegated round requests. A two-way link is essential. If B loses Internet access, the stations can still chat while paired. Wallet operations requiring Ark must wait.

### Request a payment from the mesh-only station

1. On **Station A**, choose **Request**, enter 1–100 sats and select **Send request**. A sends a fresh Ark address, amount and deadline to B over the encrypted radio link.
2. On **Station B**, select **Review & pay**. Check the station, amount, network and time remaining. Only **Pay** authorizes a debit. The request expires in 15 minutes.
3. A checks its Ark mailbox through B. **Paid · waiting for receipt** means B has verified its debit. **✓ Verified** appears after A also finds the matching successful credit.

Once B has received the request it can pay while A is off the air, provided B can reach Ark. A needs the radio link again to collect. If delivery is uncertain, **Resend request** reuses the original address, ID and deadline. If B already paid, **Check receipt** checks for that payment even after the approval deadline. Never create a second request to recover a missing receipt.

Each new peer payment requires an unused destination. Before paying, the sender checks local Bark history and records the result with the reservation. A single debit can verify only one payment. If Bark confirms that the exact debit failed or was canceled, the reservation clears and that payment stops blocking renewal. A timeout alone leaves it unresolved. **Do not resend.** An older unresolved send without a movement ID or a recorded destination check needs manual review.

**Signet operator recovery.** After a lost reply, inspect both histories and run `./bm a sync` on the paying station (use `b` if B paid). If the result is still uncertain after ten minutes, review the full payment ID in `./bm a status`. Only after manual review, `./bm a peer --abandon FULL_ID` can clear local tracking for an unbound payment with a recorded preflight check. It checks for late success, requires terminal wallet history and verifies that the destination is still unused. It cannot cancel a payment or rule out later settlement. Never use it to authorize a replacement payment.

The same flow is available from a terminal. These Signet examples use the full ID returned by the first command. Verify the request on B before approval.

```sh
./bm a request 42 15
./bm b status
read -r -p 'Full request ID to approve on Station B? ' request_id
./bm b approve "$request_id"
./bm a check-receipt "$request_id"
```

### Scan and review a payment

Open a send form and choose **Scan QR** to read an Ark address, BOLT11 invoice or Signet Bitcoin address. Check the full text before putting it in a draft. Camera frames and images stay on your device. The [scanner guide](setup.md#scan-a-payment-code) covers camera access, photo import and supported formats.

The monitor offers **Scan QR → Copy text** and **Hide wallet** for screen sharing. Hiding wallet details only affects this tab. [Silent Payments and gateway privacy](silent-payments.md) explains why Bark 0.9.3 cannot handle Silent Payments and how to reduce mailbox exposure.

### Pay or receive from another Ark wallet

Select **Station A → Ark ↗** on the unlocked dashboard. Paste a fresh `tark1…` address on Signet or `ark1…` on Mainnet, enter an amount and choose **Review send**. Compare the entire address with the recipient's copy before confirming. Station A signs locally. B carries the supported Ark operations over its configured upstream route. The recipient needs a compatible Ark wallet on the same server and network. They need no radio or BarkMesh account.

For an incoming payment, select **Receive address**, copy the address and give it to the sender. Use a fresh address for each payment. By default, a connected mesh-only A checks the mailbox every five minutes for the first two hours after an address is issued. One check covers all waiting addresses. **Check inbox** requests an earlier update. The sender only has to pay once. Keep the radio connected while Bark downloads the mailbox and registers the outputs. The monitor shows the last external transfer separately from payments between the two stations.

[Compare scheduled checks, watches and prefetch](inbox.md) before giving the gateway longer access.

The browser limit is 100 sats and the CLI limit is 500 sats. Mainnet uses real bitcoin. Check the confirmation box in the browser or append `--confirm-mainnet` to the CLI confirmation. BarkMesh checks the destination against the sending wallet’s history before review and again before payment. Mainnet amounts below the 330-sat refresh threshold can become difficult to maintain or exit on chain. Check the server’s current limits and fund the wallet with a suitable reserve before relying on tiny outputs. The single-use review lasts five minutes. A verified debit means the sender's wallet recorded success. Only the external recipient can confirm collection. If a reply is lost, check the existing payment before authorizing another send.

After a timeout, use **Check inbox** and review both sides if possible. If Bark returned no movement ID, a Signet operator can run `./bm a external --abandon` after ten minutes. The command checks the mailbox, the destination and pending history again. It refuses ambiguous history and records a late success if found. Clearing tracking cannot cancel a payment or rule out delayed settlement. Never use it to retry a send.

```sh
./bm a receive-address
./bm a check-external
read -r -p 'Recipient Signet address? ' recipient
./bm a review-send "$recipient" 11
# Compare the destination and amount, then enter the returned ticket.
read -r -p 'Review ticket? ' ticket
./bm a confirm-send "$ticket"
```

BarkMesh checks the network, amount and destination before recording a possible debit. A failed check creates no pending debit. A peer offer can still reserve funds until it expires. If you lose the reply, check the original payment in history before acting. A timeout alone cannot tell you where the operation stopped. Upgrading leaves earlier unresolved entries intact.

#### If a Mainnet external send is uncertain

1. **Stop sending.** A timeout can hide a completed payment. Keep the original wallet, station journal and network selection together. Do not repeat the payment, edit the database or restore an older journal to clear a reservation.
2. On the paying station, check `./bm network` and reconnect the original radio pair. For A, run `./bm a check-external` and then `./bm a status`. Substitute `b` if B paid. These checks reconcile existing records. They do not submit another payment.
3. Privately compare the destination and amount with the original review and Bark's wallet history. If Bark returned a movement ID, check that exact movement. A unique new successful debit can resolve a missing ID. A matching failed or canceled debit clears a reservation only when the journal already has its ID. Confirm collection separately with the recipient.
4. If the station still shows `uncertain` or `submitted`, leave spending and renewal paused. Missing history or a recipient who has seen nothing cannot rule out later settlement. Check again when the connection recovers. **Mainnet has no manual abandon command for an unbound external send.** If it remains unresolved, follow your independent recovery plan and [request private support](../SECURITY.md#report-a-concern-privately). Share only a redacted description.

Bark can resume a saved action during a full sync. Funds stay in the Bark wallet until spent. A journal reservation only blocks another operation in BarkMesh. For Bitcoin, offboards or BOLT11, use the [separate recovery guide](debit-recovery.md).

External destinations and review tickets stay out of the monitor. Keep them private. The gateway still sees relayed Ark requests and the owner of the shared Docker host controls both stations.

### Optional 1 sat gateway fee

Station A can offer a voluntary payment to the gateway operator after Bark verifies an outgoing external Ark debit. **Off by default.** To enable it in Gateway mode, privately verify the operator’s Ark address for the selected network and server. Set `BM_GATEWAY_FEE_ADDRESS` in the private `.env` and apply it when recreating Station A. Leave it empty to disable offers. A relay-only B can use an operator’s separate wallet. B never supplies or changes the payout address over the radio.

For a 21 sat send, the recipient gets the full 21 sats. The dashboard shows the payout address and a total of 22 sats if you choose to pay. **Skip fee** or close the dialog to finish at 21 sats. To pay, check the consent box and choose **Pay gateway 1 sat**. The CLI equivalent is `./bm a confirm-gateway-fee "$fee_ticket"` with the separate ticket from the `gateway_fee` object returned by `confirm-send`. Mainnet requires a second explicit confirmation, including `--confirm-mainnet` on the CLI.

The offer lasts five minutes and requires a spare sat at review. Each approved fee makes a second Ark transfer over the radio and gets its own history entry. Timing and address reuse can link payments. Mainnet requires a fresh payout address after each use. If a fee is uncertain, check its history and leave the original payment alone. There are no automatic charges or retries. Incoming payments, peer transfers, gifts, renewals, Lightning, on-chain transfers and individual mesh hops are excluded.

Try `PREVIEW_GATEWAY_FEE=1 make preview` with simulated funds. In the preview only, Station B receives the fee. A regular `make preview` keeps offers off.
