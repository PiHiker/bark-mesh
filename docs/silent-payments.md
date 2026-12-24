# Silent Payments and gateway privacy

December 23, 2026 · Compatibility assessment for Bark 0.9.3

**Silent Payments are unsupported.** BarkMesh recognizes these destinations in the QR scanner so it can stop before editing a draft. It cannot create, pay, discover or recover Silent Payments. Do not fund a test with a real address.

## Where the support belongs

[BIP 352](https://bips.dev/352/) defines reusable on-chain receiving addresses. The sender derives an output using the inputs that the transaction will actually spend. The receiver needs a wallet that can scan eligible transactions and recognize its outputs. A text conversion from a reusable address to a fixed Taproot address cannot do that job.

Bark 0.9.3 treats a required Silent Payment extension as unsupported in its [payment request parser](https://docs.rs/crate/bark-wallet/0.9.3/source/src/payment_request.rs#593). An optional extension can be skipped. Its [Ark offboard API](https://docs.rs/crate/bark-wallet/0.9.3/source/src/offboard.rs#67) takes an ordinary Bitcoin address. Neither interface gives BarkMesh a verified Silent Payment path.

The [BIP 321 URI examples](https://bips.dev/321/) include links with both an ordinary destination and a Silent Payment option. The scanner rejects direct `sp1` and `tsp1` destinations, flags `sp` and `req-sp` parameters, and refuses all links with extra parameters. It never chooses the ordinary address on the user's behalf. Ark addresses and Lightning invoices retain their own payment flows.

## Proposed Signet milestones

1. **Send from the local Bitcoin balance first.** Require an explicit capability from a future Bark wallet that selects the final inputs, constructs the transaction and signs locally. Bind the review to the full reusable destination, amount, wallet, network and fee. Recheck after changes to inputs or fees. Keep Ark offboarding disabled for these destinations until the component constructing the final transaction supports them.
2. **Keep discovery on Station A.** Evaluate a wallet-supported scanning interface over the Tor gateway. Measure block data, radio airtime and catch-up after disconnection before considering an automatic mode. Keep scan keys, signing keys and the persistent scan checkpoint on A. A server that scans for one receiver can learn its incoming payments.
3. **Prove recovery before enabling receipt.** Require upstream test vectors, independent Signet interoperability, rescan from a restored wallet, reorganizations, interrupted scans, duplicate notifications and a verified spend. A matching QR code or a gateway notification cannot establish credit.

## Privacy choices available now

- Use a fresh Ark receive address for each tracked payment. Choose **Scheduled** in Inbox privacy to avoid a standing subscription. The gateway can still see relayed mailbox reads. **Balanced** trades a temporary watch for faster notification.
- Use **Hide wallet** on the monitor before sharing a screen. This hides wallet details and activity for that tab. Anyone with access to the monitor endpoint can still read the status response.
- Use a live camera instead of taking a saved photo when possible. Images are decoded locally. A phone may keep a photo or sync it to cloud storage, and copying can put a destination in clipboard history.
- Keep Tor routing and hybrid TLS enabled. Station B terminates the encrypted mesh connection and handles upstream requests. Tor does not conceal those requests from B.

A useful next privacy improvement would be a separate server-enforced radio monitor that returns only station health and aggregate link counters, with no wallet amounts, addresses, payment history or event text. This would let an operator share radio diagnostics without giving viewers access to the full status feed.
