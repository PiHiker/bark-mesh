# Experimental payment options

## Bitcoin on Signet

**Experimental and off by default.** In a [two-radio test](../CHANGELOG.md#bitcoin-on-signet), Station A initialized a fresh Signet wallet, confirmed an incoming Bitcoin deposit, sent a small on-chain payment to [ArkFaucet](https://arkfaucet.com/) and verified its block confirmation. Station A had only loopback networking. Station B relayed requests over Tor. An earlier Ark-to-Bitcoin transfer in a different test wallet remains unresolved.

Try `BM_ONCHAIN=1 make preview` with simulated funds. For Signet, update both stations together and set `BM_ONCHAIN=1` and `BM_EGRESS=tor` on both. This works independently of Lightning. Use a disposable Signet wallet. Mainnet and direct internet egress disable this option.

Open **Bitcoin** on the wallet station. **Receive** generates a new Signet address. **Balance** reads local wallet data. **Check chain** checks Bitcoin deposits and may rebroadcast unconfirmed Bitcoin transactions. It leaves Ark operations alone. **Resume pending Ark transfer** appears when Balance or Check chain finds funds pending from Ark. It runs a wallet-wide sync that can advance other Bark operations. Bitcoin receipts require a chain sync. Ark mailbox notices do not track them.

| Task | Station A command |
| --- | --- |
| Generate an address | `./bm a btc-address` |
| Check local balances | `./bm a btc-status` |
| Check the Bitcoin chain only | `./bm a btc-scan` |
| Resume a pending offboard with wallet-wide sync | `./bm a btc-sync` |
| Review an Ark offboard to Bitcoin | `./bm a btc-review ark "$ADDRESS" 500` |
| Review a spend from the Bitcoin balance | `./bm a btc-review bitcoin "$ADDRESS" 500` |
| Submit the reviewed payment once | `./bm a btc-pay "$TICKET"` |

Use 330–500 Signet sats and a lowercase P2WPKH or Taproot address. Verify the full destination and funding source. Ark estimates a total fee. For native Bitcoin sends, BarkMesh checks for a fee buffer of 140 vbytes at the regular rate, both at review and before submission. At 1 sat/vB a 500-sat payment needs at least 640 spendable sats. The buffer is a balance check. Bark sets the final fee, which can be higher for multiple inputs. A review expires after five minutes and cannot survive a restart.

**Submitted** means Bark returned a transaction ID. **Ark settled** means Bark reports success. Only a matching transaction with a block height and hash in the local Bitcoin wallet shows **Confirmed**. A payment to another wallet can stay at Ark settled.

**Pending** and **Uncertain** can block spending and new renewals across restarts. Do not resend. After a lost native Bitcoin reply, `./bm a btc-scan` looks for one new confirmed transaction matching the reviewed output and wallet debit. For an Ark offboard, check the original Bark movement. See [recovery steps and operator safeguards](debit-recovery.md).

In Gateway mode B sees chain queries, offboard requests and signed transactions. B can delay or withhold a broadcast. Signing stays on A. The gateway accepts a bounded transaction for the configured Signet endpoint. It cannot restrict that transaction to the amounts or destinations in the dashboard.

## Lightning on Signet

Station A can create or pay a fixed-amount BOLT11 invoice through Bark. A signs locally. B relays the Lightning calls over Tor and **can see invoice details and claim preimages**. Use a trusted gateway. Keep invoices, tickets and payment logs private.

Start with `BM_LIGHTNING=1 make preview` for a simulation. For a radio test, update both stations together, select Signet and set `BM_LIGHTNING=1` and `BM_EGRESS=tor` on both before starting. Lightning defaults to off. The unlocked demo accepts 1–100 whole sats and the station CLI accepts 1–500. Amountless invoices, Lightning addresses and LNURL are unsupported.

| Task | Station A command | What to check |
| --- | --- | --- |
| Receive | `./bm a ln-invoice 500` | Give the invoice to the payer. Keep A online to claim it. |
| Review | `./bm a ln-review "$INVOICE"` | Check the network, amount, estimated fee and expiry. |
| Pay once | `./bm a ln-pay "$TICKET"` | Use the review ticket within five minutes and before invoice expiry. |
| Advance settlement | `./bm a ln-sync` | Run after the payer starts or when a payment is pending. This runs a wallet-wide sync when there is outstanding Lightning activity. |
| Check locally | `./bm a ln-status` | Look for `settled` on receive or `paid` on send. |

**Automatic checks in Signet Gateway mode.** Set `BM_LIGHTNING_AUTO=1` on both upgraded peers to allow wallet-wide sync on A. This can advance other pending Bark operations. Keep the default `0` if you prefer manual control. Leave this off for Mainnet. The setup check rejects incompatible profiles.

For a new invoice, B waits over Tor for Ark to report a change. A matching encrypted radio hint wakes A to check and claim the payment. A starts checking pending sends immediately. For a matching alert on a single pending send or waiting receive, A can use the [Bark mailbox](https://gitlab.com/ark-bitcoin/bark/-/blob/bark-0.9.3/bark/src/mailbox.rs#L534) to finish the check. A first checks a pending send locally. If it is already paid, the alert costs no further radio traffic. Mixed activity and scheduled recovery still use a full sync. Only Bark's local result changes a payment to paid or settled. A checks again after 30 seconds for an outstanding send or 120 seconds for an unpaid invoice if needed. Checks are bounded to 15 minutes from creation or submission, with an earlier cutoff for expiring invoices. If a wait ends or the link reconnects, use `ln-sync` for any unresolved payment after that window.

**Lightning inputs on both networks.** At review and confirmation, BarkMesh checks that the quoted outputs are distinct, marked spendable by Bark and large enough to cover the invoice plus the fee. [Bark allows an expired Ark output to fund Lightning](https://gitlab.com/ark-bitcoin/bark/-/blob/bark-0.9.3/bark/src/vtxo/state.rs#L219-224). The invoice still has to be valid. BarkMesh still requires the available balance after reservations to cover the total and blocks spending during renewal review. The estimate does not reserve inputs or cap the final fee. Bark selects inputs again at payment time.

If a renewal check is due, run `./bm a refresh-status` before reviewing a new payment. After a timeout or uncertain result, check status and sync the existing payment. **Do not pay again.** A missing reply can follow settlement. An uncertain send also blocks new renewals. For a refused send with no movement, see [operator review after invoice expiry](debit-recovery.md). Monitor expiry and preserve the original journal. Start on Signet.

### Invoice packing

Set `BM_LIGHTNING_PACK=1` on both Gateway stations with `BM_LIGHTNING=1` and `BM_EGRESS=tor`. Update both TLS helpers together. The option defaults to off and works on both networks. Check `lightning_pack` in the paired transport report to see whether the peers negotiated it. If either peer lacks support, the existing invoice format remains in use.

The relay packs fixed-amount invoice text only when it saves a radio fragment. The gateway still sees the restored invoice. Payment approval, claim handling and automatic checks stay the same. See the [radio comparison](results/lightning-packing.md).

## Lightning on Mainnet

**Experimental.** Station A verified [three Mainnet Lightning receipts](results/README.md#mainnet-lightning-receive) and [one 21-sat send](results/README.md#mainnet-lightning-send). The first receipt used manual sync, the second was already settled when A read it locally and the third used the optional automatic check. Bark can also claim a Lightning payment while processing an Ark mailbox notification.

Use an [existing Mainnet gateway pair](operate.md#4-choose-a-network) with separate network state. Both stations need `BM_LIGHTNING=1` and `BM_EGRESS=tor`. The default `BM_LIGHTNING_AUTO=0` keeps checks manual. Keep the dashboard private. The gateway can see invoice details and claim preimages. Never share a dashboard code, payment ticket or screenshot of an invoice.

### Optional automatic receive check

Set `BM_LIGHTNING_AUTO=receive` on both upgraded Gateway peers. The dashboard then offers an unchecked box on Station A for each new invoice. Checking it authorizes a mailbox check and **at most one wallet-wide Mainnet sync** if needed. Sync can advance other pending Bark operations. The CLI and unchecked invoices stay manual. The Signet setting `1` cannot enable this on Mainnet.

B waits over Tor for up to 15 minutes and sends an encrypted radio alert if Ark reports a change. A requires a matching, unexpired watch on the same radio session and no outstanding debit or pending round. Only a matching local Bark receipt with the expected amount counts as settled. The gateway can trigger the approved check early or withhold its alert. If the read-only wait returns `UNAVAILABLE`, B retries that wait once over Tor within the original deadline. A never retries a send or a wallet-wide sync automatically.

On a matching alert, A consumes the one-time approval and checks the invoice locally. If it is still waiting, A syncs the mailbox and checks the same payment hash and amount again. When Bark confirms settlement, A skips the full sync. If the alert beats the mailbox message, A can still run the approved full sync while the session, deadline and idle checks hold. This case costs an extra mailbox read. A timeout or mismatched receipt stops the automatic check.

When both Ark and Lightning alerts are already queued, A shares one mailbox read. An Ark alert that arrives during that read may refer to a newer message. If the invoice is still waiting, A handles that queued alert before falling back to a full sync. Only a matching local receipt confirms the Lightning payment.

**Optional 250 ms wait.** By default A proceeds immediately. Set `BM_LIGHTNING_GRACE=1` on A with `BM_LIGHTNING_AUTO=receive` and `BM_MAILBOX_WATCH=1` or `persistent` to catch an alert still in flight. A waits only when the invoice is still pending and an eligible mailbox subscription is already active. It never opens a watch or sends a poll for this wait. If the alert arrives, A can use the mailbox read that recovery would otherwise perform later. If no alert arrives, the wait adds up to 250 ms before the usual fallback. A checks the local receipt again and requires the original session, valid approval and idle wallet before further syncs.

A also checks the watched invoice locally after a regular mailbox sync. If Bark already settled it, A closes the watch without another radio call. A balance increase alone cannot confirm a specific invoice.

For a successful alert-triggered sync, Station A records `lightning_auto.last_receive_path` as `mailbox` or `wallet`. The companion `last_receive_ms` measures alert handling through local confirmation. It excludes the payer's wait before the alert.

Read A's last saved report from the running dashboard without requesting a wallet check or sending radio traffic.

```sh
./bm compose exec -T dashboard python3 -B -c 'from dashboard import read_side; print((read_side("a") or {}).get("lightning_auto"))'
```

Under `last_receive_stages`, `mailbox_ms` measures the first read, `queued_mailbox_ms` the read for an alert that arrived during the first, and `wallet_sync_ms` the full wallet sync. A skipped sync step is `null`. The optional `grace_ms` field appears only when A waited for an alert. The total also includes local receipt checks. Starting a new watch or restarting A clears the timings.

If the link reconnects, A restarts, the window closes or the alert fails, use **Check** on the original payment. A manual sync cancels the watch. Do not pay twice.

### Receive on Station A

1. Check that the unlocked dashboard shows **Mainnet**, both radios are paired and A has no pending debit. Select **A → Lightning → Receive** and enter 1–100 whole sats.
2. If you want one automatic check, tick the box before creating the invoice. Choose **Create invoice**, check the estimated fee, net amount and expiry, then select **Show QR code**. Use the invoice only once. The CLI equivalent for a 100-sat invoice is `./bm a ln-invoice 100`.
3. With the watch armed, leave both stations connected and wait for A to check. For a manual receive, **as soon as the payer starts**, select **Check**, confirm the wallet-wide sync and choose **Sync and check**. The payer may still be waiting for A to claim the payment. The CLI equivalent is `./bm a ln-sync --confirm-mainnet`. Sync can advance other pending wallet operations.
4. For a watched invoice, keep the QR dialog open. Once Bark confirms that invoice, the dashboard removes the QR code and shows **Done**. The time shown, when available, starts when A handles the alert. If you close the dialog or restart A, check the payment in activity.
5. Look for **settled** on A and verify the credit. `./bm a ln-status` checks existing activity without initiating a wallet-wide sync. If the result is uncertain, check the original invoice and [reconcile the payment](debit-recovery.md) before taking further action.

### Pay a Mainnet invoice

**Check the minimum fee on small payments.** [Second’s pricing](https://second.tech/pricing) lists a 20-sat minimum for Lightning sends. Our [21-sat test](results/README.md#mainnet-lightning-send) cost 41 sats in total. If both wallets use the same Ark server, ask for an [Ark address](https://second.tech/docs/bark-wallet/send-receive) to use Second’s zero-fee Ark transfer instead. Always check the current quote.

If Station A reports a renewal under review, use **Check renewal** first. Spending stays paused until the renewal is resolved.

Select **Lightning → Pay** and review a fixed-amount Mainnet BOLT11 invoice (`lnbc`). Check the destination, amount, fee, total debit and expiry before confirming once. The CLI uses `./bm a ln-review "$INVOICE"` and then `./bm a ln-pay "$TICKET" --confirm-mainnet`. Keep the ticket private. BarkMesh checks the quote again at confirmation, but Bark can still charge a different final fee. Wait for **paid**.

If the response is lost, select **Lightning → Check → Check locally**. This reads existing payment records without initiating a wallet-wide sync or submitting another payment. The CLI equivalent is `./bm a ln-status`. If the send remains pending, **Sync and check** requires separate approval and can advance other wallet operations. **Never resend to resolve a timeout.**
