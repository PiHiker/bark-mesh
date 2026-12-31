# Recovering an uncertain debit

**Do not resend.** A timeout or an HTTP error can follow a successful payment. An unresolved outgoing payment blocks new spending and new renewals. Check expiry promptly. Keep the original wallet and station journal together across restarts.

## Check the existing payment

Use the paying station. Substitute `b` for `a` if B paid.

| Payment | First check | Evidence used |
| --- | --- | --- |
| Native Signet Bitcoin | `./bm a btc-scan` | A single new confirmed outgoing transaction with a matching output script, amount, transaction ID, fee and net debit |
| Signet Ark offboard | `./bm a btc-status` | One matching new Bark movement with the expected destination, amount, fee and inputs |
| BOLT11 | `./bm a ln-status` | Bark’s send status for the original payment hash, with history and input checks for a recovered failure |

A Bitcoin scan syncs the local chain wallet. Bark can rebroadcast existing unconfirmed transactions during sync. To advance pending Bark operations, review the impact first. `./bm a btc-sync` can resume offboards and `./bm a ln-sync` triggers wallet-wide sync when items are outstanding. Mainnet Lightning sync requires `--confirm-mainnet`. These commands do not create another payment.

## When Bark shows no payment

Use this operator-only procedure **only after independently verifying nonpayment** with the original sender records and the recipient. An empty history by itself cannot prove nonpayment. If evidence conflicts, keep the lock. A future debit against released funds could overspend the available balance.

1. Wait ten minutes after the last state change. For Lightning also wait until the original invoice expires. Check the wallet network and radio connection.
2. Use **one** of the commands below. Check the station, network, source, amount and timestamp. The station issues a single-use review ticket valid for five minutes. It is lost on restart.
3. If you have verified nonpayment and authorize wallet-wide sync, use the last command with that ticket. For Mainnet Lightning, append `--confirm-mainnet`. Mainnet Lightning remains unverified. Prefer Signet.

```sh
./bm a debit-review bitcoin
./bm a debit-review ark
./bm a debit-review lightning

./bm a debit-abandon TICKET --verified-unpaid
```

The last command syncs and rechecks the original evidence. It requires one unbound attempt, no unresolved peer transfer and zero pending offboard, Lightning send, Ark transfer, board and round funds. Native Bitcoin requires a fresh chain scan. Every current transaction must be confirmed. A new deposit must have a positive net credit and no output to the reviewed destination. A missing earlier transaction is allowed only if the station recorded it as unconfirmed before submission. If the ticket warns about prior unconfirmed transactions, check for replacements before clearing. Ark and Lightning require complete prior movement IDs and no ambiguous new movements. An unrelated failed or canceled receive may pass only with zero net change and no inputs, outputs, exits or recipients. A [completed refresh](https://gitlab.com/ark-bitcoin/bark/-/blob/bark-0.9.3/bark/src/round/mod.rs) must show replacement outputs, a funding transaction and only the refresh fee as a debit. A known Lightning attempt, active HTLC or preimage prevents manual release.

**Tracking cleared** records the operator decision locally. It does not assert that the payment failed, cancel a transfer or authorize a retry. The original Lightning invoice stays blocked. Check the wallet and renewal status again before any new activity.

After clearing, use the same checks above to look for a late payment. A unique confirmed native Bitcoin transaction, a matching successful offboard or a paid Lightning hash corrects the local status and logs **Payment found after clearing**. Manual Lightning checks rotate through one cleared invoice per check. Automatic checks add no polling for cleared payments. After manual clearing, a later confirmed Bitcoin spend to a different script can be excluded from matching. An open attempt still requires strict reconciliation. An ambiguous match stays unresolved. These checks never resubmit a debit or restore a cleared lock.

An older journal without pre-send evidence, a linked transaction or a conflicting history can still require manual investigation. Preserve the original data. Do not edit the database or reset the wallet to remove a lock. The dashboard cannot issue or approve a recovery ticket.

## Evidence and privacy

Only local wallet responses and the operator review can affect the lock. No recovery token or transaction list travels to the peer. For native sends the station stores prior transaction IDs, the subset originally unconfirmed and a digest of the destination script. The station keeps this evidence after manual clearing to detect a late payment. Older cleared native sends without a snapshot cannot be matched automatically. For Ark and Lightning it stores a digest of the previous movement IDs. Lightning also records invoice expiry and whether a send was observed. Do not publish a wallet journal or ticket.

The implementation targets the pinned Bark 0.9.3 [transaction fields](https://gitlab.com/ark-bitcoin/bark/-/blob/bark-0.9.3/bark-json/src/primitives.rs), [chain sync](https://gitlab.com/ark-bitcoin/bark/-/blob/bark-0.9.3/bark-rest/src/api/v1/onchain.rs) and [Lightning state](https://gitlab.com/ark-bitcoin/bark/-/blob/bark-0.9.3/bark-json/src/cli/mod.rs). [Recovery tests](../test/test_debit.py) use synthetic responses only.
