# Inbox checks and mailbox watches

**Optional mailbox watch.** Set `BM_MAILBOX_WATCH=1` on both updated Gateway stations with `BM_EGRESS=tor`. The default is off. Requesting a fresh external receive address queues an immediate inbox check. After an empty reply, B uses the same signed mailbox read request and checkpoint to open one Ark `SubscribeMailbox` stream over Tor for up to 15 minutes. A pauses its scheduled external inbox polls only while the stream reports active. B sends a short encrypted notification on the first message and closes the stream. A then checks the mailbox through Bark and verifies the credit in its local history. Other mailbox activity can also trigger this check. An alert alone never marks a payment received.

The watch lets B see mailbox contents and arrival times during the window. The authorization covers mailbox reads and is not restricted to a single payment. Spending keys stay on A. BarkMesh does not save the stream or its authorization to the proof cache. The watch ends on an alert, stream failure, disconnect or expiry. A new receive address replaces the preceding watch. Normal scheduled checks remain available after the watch ends. **Check inbox** still works manually.

**Persistent mailbox watch (optional).** Set `BM_MAILBOX_WATCH=persistent` on both Tor Gateway stations to listen even without an open receive request. A checks the mailbox on connection and reopens the 15-minute watch after expiry, reconnect or a wakeup. A successful wakeup check is followed by a new read after five seconds. Failed or unacknowledged openings are retried at most once per 30 seconds. Each opening uses radio traffic. B gains ongoing visibility into mailbox activity. Set the option back to `1` for short windows or `0` to disable watches and restart the pair.

Payments to earlier addresses can update the wallet balance without adding another entry to a completed receive request. Use a new address for each payment to track it separately.

**Inbox privacy** is in the unlocked Station A Ark dialog on Tor Gateway pairs. The summary shows the saved preference separately from the last reported gateway watch. Choose a mode and press **Apply**. Station A stores your choice across reconnects and restarts. The operator setting on both stations limits the available modes. The preview simulates all three.

| Mode | When B listens | Required `BM_MAILBOX_WATCH` |
|---|---|---|
| Scheduled | No standing watch. A checks waiting receive requests about every five minutes for up to two hours. Use **Check inbox** for older addresses. | Any setting |
| Balanced | Up to 15 minutes after requesting a new address | `1` or `persistent` |
| Fast | Reopens watches even without a pending request | `persistent` |

B sees mailbox reads in every mode. A watch additionally exposes ongoing contents and timing. Prefetch remains a separate operator setting. Lowering the mode asks B to cancel the current stream and discard any pending prefetch. If confirmation is lost or B runs an older build, a previous watch may continue for up to 15 minutes. While Station A is running, **Stop unconfirmed** survives a browser reload. **Retry stop** asks B to cancel again without repeating a payment or mailbox read. The warning expires with the watch window or clears when a new watch replaces it. Changing the preference cannot revoke read information already shared. Only a local wallet check can verify payment.

**Optional Tor prefetch.** With a watch enabled, `BM_MAILBOX_PREFETCH=1` lets B start a read over the existing Tor channel while notifying A. This can add a read even when A never checks. Only the next matching mailbox request on that session can use the result. B compares the entire request and metadata, holds one result in memory for up to 15 seconds and drops it on disconnect. A changed request, empty reply or failed prefetch uses the normal read. The default is off.

**Local wakeups.** Accepted mailbox alerts, Signet Lightning hints and incoming messages wake the station loop directly. A nonblocking local socket signals that work is ready. The wallet still runs on the station thread. A busy wallet operation can delay the check. The 200 ms fallback for station timers sends no radio packets by itself.

On [two radios in the lab](results/wake-radio-2026-12-22.md), the median chat round trip fell from 342 to 328 ms. Station A handled mailbox alerts sooner, but the full mailbox round trip took about 6 ms longer. This test measured synthetic messages and receipts only.

**Receive measurements.** Expand the dashboard route to see session counters. Station B counts speculative reads and hits. A hit means B reused a matching nonempty reply. A counts nonempty, decoded mailbox replies by compression method and shows the most recent raw and encoded sizes before radio framing. Empty subscription checks leave these sizes intact.

**Last wake to station loop** measures how long the last accepted mailbox alert waited for local handling on A. This can include other work on the station thread. A wakeup alone never confirms a payment.

**Last wake to verified credit** measures elapsed milliseconds from accepting a wakeup to observing a new successful Ark receipt in local Bark history after sync. This includes local processing and history checks. It excludes sender submission and the wait for the wakeup. Reused addresses work because the check compares movement IDs in memory. Multiple new receipts in one check count as one credited wakeup. Opening reads, missing history and unchanged history produce no timing sample. Counters reset on reconnect. The reports contain aggregate measurements without addresses, proof contents or movement IDs.
