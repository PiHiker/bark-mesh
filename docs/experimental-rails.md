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

For a new invoice, B waits over Tor for Ark to report a change. A matching encrypted radio hint wakes A to check and claim the payment. A starts checking pending sends immediately. Only Bark's local result changes a payment to paid or settled. A checks again after 30 seconds for an outstanding send or 120 seconds for an unpaid invoice if needed. Checks are bounded to 15 minutes from creation or submission, with an earlier cutoff for expiring invoices. If a wait ends or the link reconnects, use `ln-sync` for any unresolved payment after that window.

If a renewal check is due, run `./bm a refresh-status` before reviewing a new payment. After a timeout or uncertain result, check status and sync the existing payment. **Do not pay again.** A missing reply can follow settlement. An uncertain send also blocks new renewals. For a refused send with no movement, see [operator review after invoice expiry](debit-recovery.md). Monitor expiry and preserve the original journal. Mainnet Lightning remains unverified. Use Signet for testing.
