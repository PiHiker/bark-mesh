# Renew expiring funds

An Ark output (VTXO) has a deadline. **Checking the mailbox does not extend it.** A refresh replaces expiring outputs through an Ark round.

**By default you start a renewal with Renew funds.** On Signet, mesh-only Station A can also schedule future renewals for you. In both cases A signs locally, B relays the request and the Ark server runs the round. **Reconnect and verify completion before the original expiry.**

### Automatic renewal on Signet

To authorize recurring delegated refreshes and any associated Signet fees, set the following in the operator's local `.env` before starting the Gateway profile.

```dotenv
BM_AUTO_RENEW_SIGNET=1
```

The default is `0` so upgrading an existing station cannot silently authorize recurring requests or fees. Apply the change when recreating the station with the updated build. [Preserve the existing wallets, journals and pairing](../CHANGELOG.md#upgrade-notes). The setting applies only to Station A in Signet Gateway mode. Mainnet retains explicit approval for each renewal.

1. After the wallet and radio are ready, A checks spendable outputs and existing rounds. It skips scheduling while a payment is unresolved or a manual review is open.
2. For uncovered outputs, A requests a round **24 blocks before their earliest expiry**. This follows Bark's [Signet defaults](https://gitlab.com/ark-bitcoin/bark/-/blob/bark-0.9.3/bark/src/config.rs#L488-491). Inside that window it requests the next round. An expired output stops automatic submission.
3. Open the monitor or run `./bm status` to see the scheduled block and expiry. **Scheduled** means Bark reports a future round. A future schedule leaves the inputs spendable until a check is due or the round starts. After an Ark, Lightning or Ark-to-Bitcoin payment, A checks that Bark recorded a successful spend of the scheduled inputs before requesting coverage for spendable change.
4. **Partial** shows how many outputs have a future round. A small remainder may need to share a round with a larger output. A keeps checking the earliest expiry and avoids repeating the same request. Check coverage again after a payment. If the deadline approaches with any outputs uncovered, arrange maintenance before expiry.
5. **Renewed** means A found the successful refresh in wallet history and verified spendable replacements with later expiry. A lost reply leads to a status check. An ambiguous outcome pauses new submissions. Review the existing round before taking action.

After Bark rejects an automatic plan, A can plan again when new inputs arrive. It never retries an unchanged rejected set. If an operator cleared an uncertain automatic request, A waits for successful history showing that all its original inputs were spent before it considers a new set. Manual requests remain under operator control.

Set the flag back to `0` and recreate the station to stop new automatic requests. A continues tracking previously submitted rounds. Disabling the setting cannot cancel a server request.

[Bark introduced scheduled delegation in 0.9.1](https://second.tech/docs/changelog). Gateway mode keeps A on [manual sync](https://gitlab.com/ark-bitcoin/bark/-/blob/bark-0.9.3/bark/src/config.rs#L137-145) to control radio traffic. BarkMesh sends the optional `height` to [Bark's delegated refresh endpoint](https://gitlab.com/ark-bitcoin/bark/-/blob/bark-0.9.3/bark-rest/src/api/v1/wallet.rs#L943-995). A checks local inventory about every five minutes while connected. Distant schedule checks can be up to an hour apart. Pending rounds use five-minute checks.

**Test scope.** [Two physical radios on Signet](results/history.md#automatic-renewal-over-two-radios) verified automatic renewal in the next available round. After four payments, Bark reported all four current outputs scheduled for a future round. Execution at that target block still needs verification. [Simulated tests](results/history.md#scheduled-renewal-tests) also cover reconnects and lost replies.

### Manual renewal and recovery

**Plan for recovery.** Manual sync also stops Bark from advancing a unilateral exit automatically on A. The radio relay does not support exit recovery. Arrange a trusted maintenance connection and verify your recovery procedure before using this setup.

| Operator command | Effect |
| --- | --- |
| `./bm a sync` | Collect incoming mailbox messages. |
| `./bm a refresh-info` | Inspect spendable outputs, their earliest expiry and the chain height, or show the tracked request. |
| `./bm a refresh --delegate-all` | Ask Bark to register all reviewed spendable outputs for a delegated round. Fees can reduce the amount. |
| `./bm a refresh-status` | Check the existing round and verify the replacement outputs against wallet history. |
| `./bm a refresh --abandon` | Clear local tracking of an uncertain request only after Bark verifies that all original outputs remain free. |

For a manual renewal, use **Renew funds** in Chat to review the current set before approval. The approval expires after five minutes and is invalidated if the outputs change. Delegating lets the Ark server carry the participation through the round. Bark validates the result and finishes the exchange locally. The link must be available for follow-up checks.

BarkMesh saves the request before submitting it and checks pending work periodically. A lost reply leads to reconciliation. **Renewed** requires matching successful refresh history and later-expiring, spendable replacements. Review uncertain results manually. The gateway does not implement interactive round streaming or guarantee completion before expiry. Individual relay messages are limited to 16 KiB.

For the [Esplora transaction lookup](https://github.com/bitcoindevkit/rust-esplora-client/blob/v0.12.3/src/async.rs#L294-L297) that [Bark uses for funding confirmations](https://gitlab.com/ark-bitcoin/bark/-/blob/bark-0.9.3/bark/src/chain.rs#L704-722), A checks the transaction ID and confirmation fields. A confirmed transaction requires fresh reads of the chain tip and the block ID at the reported height. These checks can detect inconsistent replies. They still rely on B and cannot prove inclusion independently. The relay is read-only by default and always on Mainnet. The Signet Bitcoin experiment adds a limited broadcast path.

| Result | What to do |
| --- | --- |
| **Expired** during renewal preview | Even one expired output blocks approval for the whole set. Check the wallet and recovery options over a trusted maintenance connection. Review the outputs again after sync. BarkMesh never silently drops an expired input from your approval. |
| **Expired** after a completed round | Verify the wallet and the chain height independently. The station stops polling that completed round. It checks current spendable funds before a new payment and refuses while expired outputs are still selectable. |
| **Chain height moved backwards** | Keep spending paused. Check the chain source and run `refresh-status` again when the reported chain catches up. |
| **Funding transaction too large** | The transaction JSON exceeded 256 KiB or its packed response exceeded 16 KiB. Sync the existing round in Bark over a trusted maintenance connection before expiry. Run `./bm a refresh-status` again to check for verified replacements. Keep the journal and do not resubmit the request. |

While a renewal is pending or uncertain, the station pauses outgoing payments. A gift claim or payment request from the other station can expire during that pause. Finish time-sensitive transfers before renewing.

The monitor reads local reports. On the mesh-only station, background balance reads and pending renewal checks each wait five minutes after the previous check completes. Chat and probes do not request balances. Payments, recovery, manual checks and changes to a round can require earlier reads. One check can involve several chain queries and many radio packets. B checks its own wallet over its upstream connection.

Run `refresh-status` first. If the state stays in `review`, the operator can use `refresh --abandon` after checking the wallet. This checks rounds, movement history and the spendable amounts and expiries again. It cannot cancel a server round or submit a new one. If the movement history is incomplete or the result remains ambiguous, preserve the journal and investigate. Mainnet requires the additional `--confirm-mainnet` flag.
