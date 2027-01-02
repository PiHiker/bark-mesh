# BarkMesh changelog

[January 2](#january-2-2027) · [January 1](#january-1-2027) · [December 31](#december-31-2026) · [December 30](#december-30-2026) · [December 24](#december-24-2026) · [December 23](#december-23-2026) · [December 22](#december-22-2026) · [December 21](#december-21-2026) · [December 20](#december-20-2026) · [Upgrade notes](#upgrade-notes) · [Lab results](docs/results/history.md#lab-results) · [Implementation notes](docs/implementation.md#implementation-notes)

Unreleased development milestones, newest first. Dates mark when changes landed or tests were recorded. The v2 and v3 labels refer to the radio protocol.

**Upgrading an existing pair?** Finish pending operations and [update both stations together](#upgrade-notes). Older gateways cannot answer the new bundled chain query.

## January 2, 2027

- Replaced the interactive [wallet route diagram](README.md#how-the-wallet-reaches-ark) with a static illustration so GitHub’s zoom controls no longer cover the route.

## January 1, 2027

- Verified the [first Mainnet Lightning send](docs/results/README.md#mainnet-lightning-send) over radio. Bark reported the 21-sat payment as paid 24.91 seconds after submission, with a 20-sat fee. Added a third Mainnet receipt, the first to use the optional automatic check.
- The Lightning dashboard now offers **Check locally** before a wallet-wide sync. It also warns when a renewal review blocks spending. In an offline Mainnet simulation, Station A recovered the paid status after a lost reply with one submission and no sync.
- Added an [optional 250 ms wait](docs/experimental-rails.md#optional-automatic-receive-check) before a full Lightning receive sync. In paired simulations with alerts delayed by 25, 100 or 200 ms, A avoided 30 of 30 full syncs with unchanged mailbox read counts. At 325 ms or with no alert, A still needed the sync and waited about 250 ms longer. The option defaults to off. Live performance is unknown.
- Station A now reports [separate timings](docs/experimental-rails.md#optional-automatic-receive-check) for the first mailbox read, a queued read and the full wallet sync after a verified Lightning receive. Recording them adds no radio requests.
- [Lightning sends](docs/experimental-rails.md#lightning-on-signet) now stop before requesting a fee quote when a renewal blocks spending. At review and confirmation, BarkMesh rejects quotes with missing, duplicate, unavailable or insufficient inputs. Ark output expiry alone does not block a Lightning payment.
- Station A now checks a [mailbox alert that arrived during a Lightning check](docs/experimental-rails.md#optional-automatic-receive-check) before starting a wallet-wide sync. In 25 simulated cases where the second read delivered the receipt, all 25 avoided the full sync with the same number of mailbox reads. Live timing remains unmeasured.
- Added [gateway setup commands](docs/operate.md#start-the-tor-gateway) to preview Station B’s role, start the selected services and initialize one wallet at a time. A two-wallet demo can use B to pay A while B continues to relay traffic. B allows 120 seconds for wallet creation over Tor. Payment timeouts are unchanged.
- Station A publishes verified Lightning receipts before unrelated radio recovery. The [watched invoice dialog](docs/experimental-rails.md#receive-on-station-a) clears its QR code when that invoice settles. During an active Lightning check, the visible, unlocked dashboard reads the local report more often without sending radio requests.
- Station A shares one mailbox read when Ark and Lightning alerts are queued together. In 25 paired offline trials with a ready receipt, this cut mailbox reads from 50 to 25. Alerts arriving mid-read still get a separate check.
- On a [Lightning receive alert](docs/experimental-rails.md#optional-automatic-receive-check), A now tries Bark's mailbox before a wallet-wide sync. A single pending Signet send can also finish this way. In offline tests, 50 of 50 ready receipts in each direction avoided the full sync. Early alerts needed both checks. Live speed remains unmeasured.
- Added [optional HTTPS connection reuse](docs/radio-tuning.md#consecutive-transaction-reads) for up to 32 consecutive transaction reads on the Tor gateway. The idle limit is six seconds to allow for radio delays. An offline test reduced 32 connections to one while fetching all 32 responses afresh. Esplora can link requests on the same connection, so this defaults to off.
- Added optional BOLT11 invoice packing for paired Tor gateways. The [two-radio test](docs/results/lightning-packing.md) used 45 data fragments instead of 51 across eight synthetic exchanges. Total radio time stayed about the same.
- Recorded a second confirmed Mainnet Lightning receipt. After a temporary gateway failure, B can retry the read-only wait once over Tor. A checks the local receipt before acting on a late alert.
- Station A checks the watched Lightning receipt locally after an Ark mailbox sync. An exact match closes the watch and prevents a late alert from starting another sync.
- Verified [one Mainnet Lightning receive](docs/results/README.md#mainnet-lightning-receive) through the Tor gateway. Recorded invoice creation and manual sync separately.
- Documented [manual Mainnet Lightning settlement](docs/experimental-rails.md#lightning-on-mainnet) and tested receive recovery after a simulated restart.
- Added an optional Mainnet Lightning receive watch. Station A can approve one wallet-wide sync for a new invoice. B waits over Tor and sends an encrypted hint. Tested with simulated payments and a paired TLS link.
- Lightning receive now shows the network, requested sats, estimated fee and net amount. The dashboard hides expired invoice text and QR codes while keeping settlement checks available.

## December 31, 2026

- Added a macOS check for the offline demo and [Linux VM guidance for Mac users](docs/operate.md#using-a-mac).
- Added an experimental [native ARM64 check](docs/testing.md) for the offline suite and both container builds. Raspberry Pi radio operation remains untested.
- Added [`RADIO_GID`](docs/settings.md) for hosts where the radios use a serial group other than `20`.
- Pinned the ARM64 wheels for gRPC and the offline Protobuf tests alongside the existing x86-64 hashes.
- Moved the [eight Mainnet timings](README.md#initial-bitcoin-mainnet-results) above the walkthrough, clarified when each timer starts and simplified the radio diagram.

## December 30, 2026

- Clarified the [Signet setup order](docs/operate.md#run-the-gateway), corrected the source of the radio pins and added checks before wallet creation and funding.
- Moved the [offline demo](README.md#try-it-offline) ahead of the feature list and added browser steps, expected balances and [startup troubleshooting](docs/setup.md#troubleshooting).
- Added separate AI walkthroughs for the [offline payment demo](README.md#quick-start-with-an-ai-agent) and [connecting two Signet radios](docs/operate.md#connect-the-radios), including USB passthrough for a VM.
- Split the [eight Mainnet observations](docs/evidence.md#mainnet-results-on-stock-radios) by timer and documented [what each participant can see](README.md#privacy-and-trust).
- Recorded [backup Tor connection checks](docs/results/README.md#when-the-first-tor-proxy-is-unavailable) on Signet. After a simulated first connection failure, the backup completed TLS in 23 of 24 checks.
- Added a [Docker restart drill](docs/testing.md#gateway-restart-drill) for one and two wallets. `./bm verify` now detects a missing wallet listener even when Docker reports the expected container ID. It also flags an unexpected wallet port on a relay-only gateway.
- Added all eight [Short Turbo Mainnet timings](docs/evidence.md#evidence-by-question) to the evidence guide and a [roadmap](ROADMAP.md) for independent testing.
- Verified [Signet payments with Tor stream isolation](docs/results/README.md#signet-with-separate-tor-streams) over two nearby radios. The full receive took 26.38 seconds including the faucet wait. A separate send took 6.17 seconds from confirmation to local debit.
- Fixed a [payment check](docs/payments.md#pay-or-receive-from-another-ark-wallet) that could block spending and renewal before a send reached Bark. A lost reply after submission still requires reconciliation. Existing uncertain payments stay protected.
- Added separate [setup steps for a wallet-free gateway](docs/operate.md#one-wallet-and-a-relay-only-gateway). Invalid relay settings stop startup. The dashboard hides peer payments when B has no wallet. B ignores incoming payment messages and still handles chat and probes.
- Lightning now saves the payment and its recovery evidence together before contacting Bark. Simulated interruptions verified that an incomplete write rolls back and a committed attempt survives restart.
- [Gateway verification](docs/operate.md#3-verify-the-radio-only-route) now checks the listeners visible to B after a routing restart. The broker closes both sides of a disconnected tunnel without replaying the request.
- Updated the [Mainnet overview](README.md#initial-bitcoin-mainnet-results) with the Tor gateway diagram, [tested Meshtastic builds](README.md#tested-meshtastic-firmware), payment timing definitions and two examples of proof compression.
- Added a [Short Turbo range estimate](docs/radio-tuning.md#short-turbo-range-estimate) with antenna heights and terrain assumptions. All payment tests used nearby radios.

## December 24, 2026

- Added the [Mainnet payment history](docs/results/README.md#mainnet-ark-payments) to the front page and lab results. The chart shows two Medium Fast payments and eight Short Turbo payments, with separate start times for inbox checks and gateway alerts.
- Separated [December 22 payment times](docs/results/README.md#short-turbo-on-signet) from [December 23 radio tests](docs/results/README.md#short-turbo-radio-tests). The payment chart shows how much of the full wait occurred after the radio alert. The radio chart lists all four transfers.
- Shortened the [lab results](docs/results/README.md) and kept the [detailed measurements](docs/results/history.md#measurement-log) and source data available.

## December 23, 2026

- Grouped [timings by test](docs/results/README.md#which-times-can-i-compare) and separated the full Signet receive wait from the part after the radio alert.
- Extended the [payment timeline](docs/results/history.md#measurement-log) through Short Turbo. Added [Mainnet send and receive timings](docs/results/README.md#short-turbo-on-mainnet) and [radio window trials](docs/results/short-turbo-managed.svg) with separate timing definitions.
- Skip LZMA2 for [one-fragment mixed registrations](docs/results/registration-2026-12-23.md). Median encoder CPU fell from 12.17 to 1.80 ms across 96 synthetic pairs.
- Measured [12 synthetic exchanges on two Short Turbo radios](docs/results/short-turbo-2026-12-23.md), including three eight-fragment mailbox replies.
- Split the operator guides, [results](docs/results/README.md) and [implementation notes](docs/implementation.md) into separate pages. Expanded recovery guidance for an uncertain external Ark debit.
- Added a simulated dashboard walkthrough, a tested [settings reference](docs/settings.md), offline CI checks and issue forms for redacted reports.

### Recover interrupted payments and reduce encoding time

- Added [operator review](docs/debit-recovery.md) for unbound Bitcoin, Ark offboard and Lightning sends. It requires independent confirmation of nonpayment, fresh checks and a single-use ticket. Lightning invoices must expire first. Older rows without sufficient evidence stay locked.
- A native Signet scan can now reconcile a confirmed send after a lost reply. The scan reuses its transaction list. Lightning checks also skip one duplicate network lookup.
- `BM_CPU=auto` now defaults to portable C with Python fallback. Removed the AVX2 branches. The [portable gap scan](docs/results/native-match-2026-12-23.md#portable-gap-search) saved another 20.9% of encoding CPU time with identical output in simulation.

### Offer local CPU auto-detection

- Added `BM_CPU=auto` for optional AVX2 or portable C range matching. The initial default was `off`. Native instructions must reconstruct the input locally. A missing library, failed self-test or invalid patch falls back to Python.
- In the [station simulation](docs/results/native-match-2026-12-23.md#station-auto-detection), mean CPU time fell 62.4% over 240 generated replies with no change to the wire bytes. GCC builds now run the full native equivalence check during `./bm test`.
- Fixed the range decoder to enforce the minimum size for the restored message separately from the minimum length for a matching range.
- Documented how unresolved Bitcoin and Lightning sends can block new renewals. Recovery behavior is unchanged.

### Benchmark native proof matching offline

- The [native matcher experiment](docs/results/native-match-2026-12-23.md) reduced mean encoding CPU time from 39.99 to 14.40 ms across 2,400 synthetic replies with identical bytes. This first comparison ran offline. Stock zlib remains in use because zlib-ng added 16 fragments.

### Validate gap search on a larger synthetic sample

- Searching unmatched regions reduced estimated data fragments by 17.38% across [99,229 eligible validation replies](docs/results/mailbox-gaps-2026-12-23.md#larger-offline-validation). No eligible reply needed more fragments.

### Reduce mailbox encoding work and skip a fragment when possible

- Checking nearby bytes first reduced the cost of finding short proof matches. A filtered DEFLATE candidate replaces the usual encoding only when it saves a whole fragment. The previous decoder verified all [600 synthetic replies](docs/results/mailbox-filter-2026-12-23.md). The 102 improved cases saved 120 transmissions including acknowledgements in a separate simulated TLS replay.

### Protocol reference and review guide

- Added the [BarkMesh Relay Protocol](PROTOCOL.md) with payment flows, trust boundaries, message layouts, radio recovery and reproducible examples. No wire format changed.
- Added an [evidence guide](docs/evidence.md) with offline verification steps, timing boundaries, sample sizes and a calculation readers can run against the CSV files.

### Offer a voluntary gateway fee

- Station A can offer a [separate 1 sat gateway payment](docs/payments.md#optional-1-sat-gateway-fee) after a verified external Ark send. It defaults to off. The operator address is configured locally. A separate confirmation leaves the recipient’s amount intact.
- The dashboard and monitor label fee debits separately. The radio monitor excludes them from verified payment counts. Fixed the preview so an external send debits only the sending station.
- Simulated Signet and Mainnet tests cover consent, replay and separate history. Chromium tests covered skipping, closing and double-clicking the payment button with simulated Signet funds. No live fee payment was tested.

### Reuse short matches in large mailbox replies

- The gateway checks more offsets in cached sources up to 128 KiB. It can also index the unmatched parts of a reply and scan the cached proof for those pieces. Both changes use the existing decoder. Two [synthetic replies over physical radios](docs/results/mailbox-gaps-2026-12-23.md) each needed 36 data fragments instead of 62. The second search cost about 21 ms of additional CPU per scattered input in the offline test.
- A reverse search with no matches skips rebuilding and compressing the same patch a second time.
- The Signet monitor now keeps traffic counts on a clean verification timeout. Exit code 3 distinguishes that result from an invalid measurement. A timeout says nothing about whether a payment succeeded.

### Fewer radio packets for consecutive short calls

- Short Turbo can carry a reply’s acknowledgement on the next request when both peers use slim headers and ACK bundling. Across eight batches of four immediate calls, transmissions dropped from 96 to 73 and median batch time fell from 1.489 to 1.271 seconds. Delaying every reply saved no packets and raised the median by 51 ms. [Synthetic radio results, chart and data](docs/results/chain-ack-2026-12-23.md)
- The [Signet radio monitor](docs/radio-tuning.md#measure-a-signet-radio-window) can stop after Station A verifies one external Ark payment. Use `--until-verified` to measure aggregate traffic while the operator initiates the payment. Add `--bursts` to see separate groups of radio traffic alongside the total.

### Local QR scanning and screen sharing

- [Scan a payment code](docs/setup.md#scan-a-payment-code) with a live camera or image. Browsers without a native detector can load a bundled decoder. The user checks the text and chooses whether to edit a draft. The monitor only offers copying.
- **Hide wallet** hides wallet details, activity and the scanner on the monitor while leaving the route visible. It has no effect on status API access.
- [Silent Payments remain unsupported](docs/silent-payments.md). The scanner rejects payment links containing additional instructions, including optional Silent Payment destinations.

### Fewer TLS records on the first exchanges

The Go helper can now send a larger TLS record immediately after pairing. Two [Short Turbo exchanges near packet boundaries](docs/results/record-sizing-2026-12-23.md) used 44 transmissions with the new helper and 51 with the previous one. The broader simulation saved 105 transmissions across 400 matched replies. These were synthetic messages. Rebuild the helper to enable the change.

### Offline checks at every radio frame size

Run `./bm test-frames` to check all six supported sizes, or pass a list such as `./bm test-frames 208 219`. The packet tests now cover wider handshakes and adjust their payloads to test the actual fragment boundaries. The default `./bm test` still uses 200 bytes.

### Short Turbo recovery

After five attempts, a paired Short Turbo sender using slim headers can retry one remaining fragment once. A [two-radio test](docs/results/short-turbo-recovery-2026-12-23.md) recovered both lost acknowledgements and a missing fragment without duplicate delivery. Clean traffic stayed at 16 frames and 408 bytes for four exchanges per policy.

The [window and timing study](docs/results/transport-2026-12-23.md) found that aggressive timers failed more often during outages. We kept the normal timers and [tested a single extra fragment](docs/results/retry-notes.md) instead.

### Long Fast relay check

[Measured hop counts in both directions](docs/results/long-fast-hops-2026-12-23.md) with limits 0, 1 and 2. All 18 application frames arrived directly. Two simulated relays worked when the direct path was removed. A physical relay path remains unverified.

### Signet radio measurements

[Measure a radio window](docs/radio-tuning.md#measure-a-signet-radio-window) from the public monitor. The read-only tool matched both stations' counters in a live four-call test, with 13 transmissions, 393 bytes, three combined ACKs and no retries.

### Mailbox counters

When a gateway disconnects before a mailbox prefetch is claimed, the report now counts a discarded reply. A mismatch means the authenticated request or metadata differed on a live link. This changes reporting only.

## December 22, 2026

### Slim ACK piggybacking

With `BM_PIGGYBACK=1` and `BM_SLIM_HEADER=1` on both updated peers, short radio replies can carry the acknowledgement in three bytes. Rebuild both TLS helpers and station apps. A peer without matching support keeps separate slim ACKs. One-way traffic can wait up to 12 ms for a reply before the separate ACK is sent.

In [160 synthetic exchanges on two radios](docs/results/slim-ack-2026-12-22.md), bundling saved 79 transmissions across 80 attempts. Median round trips fell from 311 to 220 ms with zero retries or reconnects. These measurements exclude wallet processing and Tor. [Chart](docs/results/slim-ack-2026-12-22.svg) · [Paired timings](docs/results/slim-ack-2026-12-22.csv)

[Live Signet follow-up](docs/results/signet-ack-2026-12-22.md) · A combined six acknowledgements across two back-to-back batches of public Ark calls. Each batch used 13 packets versus 16 with spaced calls. The measurements include the gateway's Tor route and exclude payments. [Batch data](docs/results/signet-ack-2026-12-22.csv)

### Local wakeups

An authenticated mailbox or Lightning alert now wakes the station loop through a local socket. Chat and peer messages use the same signal. Idle stations with watches enabled check timers five times per second instead of twenty. Route details show the last local wakeup delay separately from the time to verified credit. The radio format and wallet verification are unchanged.

[Two-radio test](docs/results/wake-radio-2026-12-22.md) · Across 216 synthetic exchanges, local handling improved in 107 of 108 pairs with zero retries or reconnects. Median chat round trips decreased from 342 to 328 ms. Median mailbox round trips increased from 298 to 304 ms.

### Gateway reconnects

Closing a radio session now cancels the gateway’s mailbox subscription, pending prefetch and Signet Lightning waits immediately, even during another Ark call. A cancelled prefetch cannot trigger a fallback read on the closed session.

### Experimental Tor routing

`./bm doctor` checks that active routes, stations and the dashboard agree with the broker about the network, egress and isolation. It defaults an unset `BM_EGRESS` to Tor and reports how many proxies accept the isolation handshake.

`BM_TOR_ISOLATE=1` requests separate Tor circuits for relayed inbox reads, other Ark calls and chain queries. The option defaults to off. Offline tests covered route selection, remote name resolution and refusal of untagged proxy connections. Live circuit behavior and latency remain unverified.

### Dashboard

The unlocked Station A Ark dialog now offers Scheduled, Balanced and Fast inbox modes within the operator’s Tor Gateway settings. A remembers the selection and requests cancellation on B when switching to a more private mode. The dashboard shows the reported watch state without extra polling. A missed stop confirmation stays visible across browser reloads. **Retry stop** only cancels the gateway watch.

Receive dialogs can show a QR code for Ark addresses, BOLT11 invoices and Signet Bitcoin addresses. The browser loads the encoder on demand and generates the image locally. Browsers with native QR detection can fill a send field from a local image. The payment still requires review.

The monitor charts up to 12 verified peer transfers and shows wake-to-credit time, prefetch hits and the last mailbox compression saving when reported. Large radio blocks above 100 packets now show progress. The monitor uses existing reports without additional radio calls.

Payment reviews show the local expiration time and disable approval when the review expires. The Signet Bitcoin review explains how the minimum balance buffer differs from the final fee.

### Bitcoin on Signet

**First confirmed native Bitcoin send over two radios.** A separate Signet wallet initialized over the mesh and confirmed a deposit. Station A then sent a small on-chain payment to [ArkFaucet](https://arkfaucet.com/). Bark returned a transaction ID in 1.86 seconds. After a new block, a 7.95-second chain scan matched the outgoing transaction to a block and verified spendable change. These timings measure individual calls and exclude the wait for a block. The earlier wallet and its unresolved Ark transfer stayed separate.

**First confirmed Bitcoin deposit over two radios.** A later chain scan moved the 1,000-sat deposit from unconfirmed to confirmed. Bark reported all 1,000 sats spendable. Station A still had only loopback networking and reached the chain through Station B over Tor. The earlier Ark transfer still had 527 sats pending, so BarkMesh blocked new spending. No outgoing Bitcoin payment was submitted.

**First unconfirmed Bitcoin deposit over two radios.** [ArkFaucet](https://arkfaucet.com/) marked one 1,000-sat Signet payout as sent. Station A had only loopback networking and checked the chain through Station B over Tor. Its on-chain balance rose from zero to 1,000 sats, all unconfirmed. Confirmed and spendable balances stayed at zero. The separate 527-sat Ark transfer remained pending. We did not resubmit it.

**Block compression recovers after an outage.** A temporary upstream failure no longer disables compression for the entire session. In a simulated TLS test, the failed lookup and full retry used 10 data packets. The next unchanged lookup fell from 8 packets before the fix to 2 after it. Older gateways still serve full reads while A spaces out compression attempts. No background probes run.

Station A can now schedule renewal for change after an Ark-to-Bitcoin payment. A checks that Bark recorded a successful spend of the missing scheduled inputs. Pending, failed and unrelated payments cannot clear the old schedule.

The dashboard shows the pending debit before Bark starts a Bitcoin send. A lost reply records the time of the failure and keeps the spending block active. Both outcomes trigger a balance refresh.

Native Bitcoin sends now require a fee buffer at review and again before submission. The dashboard displays the minimum spendable balance. Failing this check leaves the payment journal untouched.

**Recent block scans over two radios.** Each unchanged lookup used 34 application bytes, down from 1,371 on the first scan. The gateway still fetched the block list over Tor. Three complete Bitcoin checks took 5.91, 2.46 and 3.79 seconds with no radio retries. Other reads varied. [Chart and measurement notes](docs/compression.md#recent-blocks-over-two-radios) cover the live scans and the separate simulated tip changes.

**Check chain** (`btc-scan`) now checks Bitcoin deposits independently of the wallet-wide sync used to resume a pending Ark transfer. The panel shows unconfirmed Bitcoin separately from funds pending in Ark.

Local history checks can now reconcile a lost reply for new Ark offboards after restart. Ambiguous matches and older uncertain entries remain blocked. The chat distinguishes Bark settlement from a Bitcoin block confirmation. Recovery tests use simulated wallet data.

Added a separate, default-off `BM_ONCHAIN` option for Tor-connected Signet pairs. The dashboard and CLI can generate Bitcoin addresses, check balances, sync and review a payment from Ark or Bitcoin. The relay carries signed transaction bytes in binary, saving half the hex payload before framing. Offline tests cover the broadcast path, fee changes, ticket reuse and restart recovery.

On two physical radios, Station A generated a Signet address, completed a chain sync and received a 27-sat fee estimate for a 500-sat Ark offboard. The upstream preparation call timed out. Bark kept 527 test sats pending across restart and sync. The station blocked further spending. [ArkFaucet](https://arkfaucet.com/) rate-limited a separate on-chain funding request. That initial trial ended without a broadcast, credit or confirmation. The on-chain trials are excluded from the payment timing charts.

### Four Signet payments and a radio comparison

Station A had only loopback networking. Station B relayed traffic over Tor. Both stations ran the station code from `faa6410` on a paired Short Turbo link with hybrid TLS, 219-byte frames and slim headers. We used [ArkFaucet](https://arkfaucet.com/) and one 500-sat Signet payment in each direction on each rail. The four payments reconciled to a net decrease of 20 sats, matching the outgoing Lightning fee.

| Station A | Interval | Result |
| --- | --- | ---: |
| Ark receive | Encrypted mailbox wake to verified local credit | 5.353 s |
| Ark send | Confirmed submission to verified local debit | 7.901 s |
| Lightning receive | Encrypted Lightning wake to Bark settled | ~28 s |
| Lightning send | Confirmed submission to Bark paid | ~51 s |

Incoming times exclude faucet processing before wakeup. From request submission to verified credit, the observations were about 14 seconds for Ark and 38 seconds for Lightning. The Ark send measurement ends at A. We did not independently time the recipient. The Ark reply compressed from 1,572 to 1,297 bytes with DEFLATE, below the threshold for the new large-proof search.

The gateway completed the incoming Lightning wait and sent one notice. The outgoing wait recorded an error. A confirmed settlement with its automatic fallback, with no payment replay. The counters do not identify the error cause. Six 34-byte chain queries received 23-byte replies over roughly seven seconds before the Lightning receive check. Sizes alone cannot establish whether the lookups were identical. No chain checks were skipped.

**Separate radio comparison.** With the wallets stopped, two network-isolated test containers exchanged four synthetic proofs using the same radios. A sent a two-byte test selector and timed each exchange through exact reconstruction with the original decoder. B alternated which encoder ran first across patterns. Pairing time was excluded. Each encoder ran once per pattern.

| Pattern | Data fragments before → after | Exchange before → after |
| --- | ---: | ---: |
| Large source | 108 → 29 | 18.261 → 6.818 s |
| Reordered blocks | 39 → 11 | 8.478 → 2.457 s |
| About 7 KiB of new data | 35 → 35 | 7.741 → 8.026 s |
| Single-byte edits | 103 → 47 | 22.661 → 10.305 s |

The 7 KiB fixture adds independent random bytes absent from the cache. Both encoders sent 7,194 bytes. At 211 bytes per fragment, 34 fragments carry only 7,174 bytes before framing. This case still requires 35 fragments. The two largest original replies used one more fragment than the single-record estimate. The highest revised encode CPU time was 104.15 ms, just above the 100 ms target.

[Chart](docs/results/signet-2026-12-22.svg) · [Payment data](docs/results/signet-2026-12-22.csv) · [Radio measurements](docs/results/proof-radio-2026-12-22.csv)

### Mailbox compression with the existing decoder

[Full benchmark report](docs/results/compression-2026-12-22.md) · [Aggregate CSV](docs/results/compression-2026-12-22.csv)

- Keep the strongest small cache entry for a second search when the combined entry is too large to index densely. For larger sources up to 256 KiB, a bounded search can probe every 16 bytes. Use the result only if it removes a whole radio fragment.
- After 96,301,128 overnight checks and 68,000 follow-up checks, compared the two changes together on 1,600 fresh synthetic messages. The previous decoder reconstructed all 1,600 exactly. Fragment counts fell in 276 cases and rose in none.
- Mean estimated data fragments across 160 samples per family, using 219-byte frames with slim headers. The other six families were unchanged. These are offline estimates. Peak encoding CPU time reached 113 ms on the benchmark machine. Radio latency and station CPU time remain unmeasured.

| Synthetic pattern | Before | After |
| --- | ---: | ---: |
| Short matches in a large source | 105.5 | 28.6 |
| Reordered blocks | 20.3 | 11.0 |
| Single-byte edits between blocks | 68.7 | 47.6 |
| About 7 KiB of new data | 35 | 35 |

### Lightning review

- Ignore still-pending responses, allow later hints after a short cooldown and cancel outstanding waits on teardown. The setup check validates both peers' automatic Signet settings.
- A new failed send can release the spending guard only with a unique matching failed movement newer than the submission baseline, zero net loss, no exited outputs or pending outgoing Lightning balance, and spendable recovered outputs. Unknown status alone remains inconclusive. Previously tracked invoices cannot be resubmitted. Tested offline.

## December 21, 2026

### Automatic Lightning checks on Signet

- Added `BM_LIGHTNING_AUTO=1` for Gateway mode. B can wait on Ark over Tor and send a short encrypted hint. A starts a wallet-wide check on a matching hint or a pending send. Neither a hint nor a timeout resubmits a payment. The dashboard shows when A starts checking.
- On two radios, Station A received 500 Signet sats from [ArkFaucet](https://arkfaucet.com/) with one wakeup and one automatic sync. A recorded the wake about 7 seconds after the faucet request started and verified credit 22 seconds later. The time from Ark accepting the payment to A waking was not measured.
- A submitted a separate 500-sat payment once with a 20-sat fee. The first automatic check started in the same second as the pending result. A observed `paid` about 154 seconds after submission on the fifth check. The fallback worked. No outbound wake was recorded, so live send notification remains unverified. These are individual observations with different routing and settlement delays.
- A scheduled renewal now recognizes an input spent by a successful Lightning send. Pending, failed and unrelated sends cannot retire a schedule.

### Lightning invoices over two radios

- Added opt-in [BOLT11 receive, review, pay and settlement checks](docs/experimental-rails.md#lightning-on-signet) to the station CLI and demo. Both peers require Tor for this feature. The gateway can see claim preimages. Lightning RPCs bypass proof caches.
- Tested Station A with only loopback networking and Station B forwarding through Tor. [ArkFaucet](https://arkfaucet.com/) paid a 500-sat Signet invoice. A recorded `settled` about 31 seconds after starting invoice creation.
- A paid a separate 500-sat Signet invoice with a 20-sat fee. The first review stopped for a renewal check before submission. After that check, the fresh invoice request through first observed `paid` took about 93 seconds, including manual sync intervals. One submission, no pending debit. These are single observations, not latency benchmarks. Mainnet Lightning was not tested.

### Denser mailbox proof search

- For large mailbox patches above eight estimated fragments, B can search every byte offset of the best matching source. Both inputs must fit within 64 KiB. The encoder keeps the existing format and uses the extra pass only when it saves a whole fragment.
- A synthetic stress test with 720 short shared spans separated by new bytes went from 21,144 to 4,226 encoded bytes (101 to 21 estimated data fragments). This targets misaligned matches. Proofs containing mostly new data may see no savings. The earlier 7,234-byte live reply was not replayed.

### Receive measurements

- The expanded route shows Tor prefetch hits, mailbox codec counts and the last verified wakeup-to-credit interval. Measurements reset with the radio session.
- A Mainnet lab receive went from mailbox read to registration in 5.01 seconds, down from 9.30 seconds on the preceding sample. Encoded replies were 2,041 and 7,234 bytes respectively. These samples used different proofs and predate the wakeup timer.

### Multi-round proof compression

- Large patches can reuse multiple registration slots in one pass on updated cache-enabled pairs. A deterministic offline fixture with two distinct 33,000-byte rounds and 1,700 new bytes reduced registration from 34,799 to 1,815 bytes and the mailbox reply from 34,803 to 1,819 bytes versus individual references. Both reconstructed exactly. These are synthetic encoded sizes before radio framing.
- Update both stations together. A missing reference fails verification. An oversized combined dictionary leaves individual sources available.

### Persistent mailbox watch

- Added `BM_MAILBOX_WATCH=persistent` for Tor Gateway pairs. Station A can check for payments to earlier addresses without an open request. The default remains off and `1` still selects a single short watch.
- An opening read that already contains a payment now clears the pending watch indicator immediately.
- Added optional `BM_MAILBOX_PREFETCH=1` on B. A simulated wakeup reused one matching Tor read and the next request went upstream again. Live timing is unmeasured.
- Station A checks for wakeups every 50 ms while idle with watches enabled. Other modes retain the 200 ms interval. This changes local scheduling only.

### Optional mailbox wakeups

- Gateway stations can enable `BM_MAILBOX_WATCH=1` together over Tor. The default is off. After a new receive address and an empty check, B can watch for up to 15 minutes. The first mailbox event prompts A to check its own inbox. Only verified history establishes credit.
- With a simulated Ark stream and two hybrid TLS peers, the alert used one data fragment. Tests covered duplicate and expired notices, stream failure, fallback polling and direct-mode rejection. Setup, receipts and the subsequent proof transfer are separate traffic. The two-radio Mainnet lab also established a live Ark subscription through Tor. End-to-end payment timing with the watch is still unmeasured.

### Gateway proof cache across restarts

- Added opt-in `BM_PROOF_CACHE=1` on both stations. A fresh session compares at most four proof digests and reuses only verified matches. The [privacy and removal instructions](docs/compression.md#optional-proof-cache-across-restarts) cover retained proof data.
- Offline restart tests reduced a registration from 5,105 to 35 encoded bytes plus a one-time inventory exchange. A related 35,814-byte mailbox response used 1,899 bytes. Missing either snapshot sent the ordinary registration exactly once.
- Before enabling disk reuse, separate Mainnet tests over two radios measured **15.6 seconds** from send confirmation to verified debit and **19 seconds** from automatic mailbox read to verified credit. Both had zero retries and reconnects. The receive waited 327 seconds from address issuance to the mailbox read. The sender's exact payment time was unavailable.

### Proof history recovery

- Oversized mailbox replies no longer evict cached outputs on the gateway. Both stations keep their previous reference order when a reply cannot fit.
- A timeout or invalid success reply during a mailbox read or registration now closes the affected session. The stations rebuild proof history on reconnect. The relay never resubmits the uncertain request automatically.
- In a synthetic same-round mailbox test, a matching prior registration reduced a 47,088-byte reply from 35,793 to 2,040 encoded bytes (170 to 10 estimated slim fragments at 219 bytes). The existing delta codec restored every byte. This result depends on a cache hit and excludes radio retries.

### Short Turbo payments and Phase 1B

- **Mainnet over two radios and Tor.** With 219-byte frames, slim headers, zero hops and window 16, one send took **24.5 seconds** from confirmation to verified local debit. The recipient separately confirmed delivery. An incoming payment took **51 seconds** from automatic mailbox check to verified credit, excluding the wait for polling. The send had zero retries and the receive had three. Both transfers used the same TLS session. These timings precede the changes below.
- **Session caches.** Matching daemon handshake and server information replies now last up to one hour. Updated peers negotiate bounded in-memory proof reuse across idle periods. Exact mailbox references still require digest verification. Eviction and reconnect tests cover stale references.
- **Radio encoding.** Fragment comparisons use the negotiated slim header budget. Removing redundant piggyback offers and adding the proof capability reduced a simulated ClientHello from 1,767 to 1,697 bytes with all options enabled. Both still needed nine 219-byte frames. Long Fast allows more time for wide bursts after pairing. Short Turbo keeps its original deadlines.
- **Dictionary experiment.** Run `PYTHONPATH=app:output/relay-libs python3 test/measure.py --dictionary-sweep` with the test dependencies. The 128, 256 and 512 KiB dictionaries tied on the two synthetic proof samples. Only the distant-repeat control improved, so the codec keeps 128 KiB.

### Evening firmware trial

- **Zero-hop Short Turbo recheck.** Both radios ran the station reconnect handler with slim headers. A 221-byte probe failed to pair. The firmware adds two bytes for its bitfield, making 219 bytes the largest Private App payload for this format. At 219 bytes, all six synthetic calls verified with no reconnects. Windows 16, 12 and 8 recorded two, one and zero retries respectively across each pair of calls. [Measurements](docs/results/short-turbo-managed.csv) · [Frame budget](docs/radio-tuning.md#what-fits-in-a-radio-packet).
- **Compact frames on Station B.** The station's reconnect handler now routes slim data and short acknowledgements to the active session by tag. Only a full ClientHello can start a replacement. Earlier radio benchmarks used the underlying link directly and missed this path. A regression test exchanges data both ways, reconnects, and checks that a stale packet cannot replace the new session.
- **Wide ACK recovery.** If a retransmitted fragment fills an earlier gap and the completion receipt is lost, the receiver now answers a probe anywhere in the last completed window. A test drops the third fragment and then the completion receipt. The sender recovers with one probe and the receiver delivers the request once.
- **Phase 1 radio transport sweep.** Over the two 2.8.3 Alpha bench radios on Short Turbo, the 208-byte, full-header, window-4 baseline verified a 34.7 KB A → B call in **37.67 seconds** and a 39.5 KB B → A call in **51.29 seconds**, with no retries. With 216-byte frames, the negotiated eight-byte header and a twelve-fragment selective ACK window, the same exact-byte checks took **29.89** and **47.05 seconds** with no retries. Window 8 took **29.19** and **48.41 seconds** with one retry on B; a repeat at window 16 took **30.58** and **47.07 seconds** with one B retry. An earlier window-16 pair had three B retries. The largest verified frame on this pair was **219 bytes**: two exact-byte pairs took **28.97 / 47.19** and **29.78 / 45.83 seconds**, with zero and one B retry respectively. An opt-in zero-hop window-12 run at 216 bytes took **30.39** and **46.10 seconds** with zero retries, showing no clear speed gain over the one-hop run. The samples are synthetic transfers after pairing, not wallet payments. [Chart](docs/results/phase1-radio.svg) · [Measurements](docs/results/phase1-radio.csv) · [Failed frame probes](docs/results/phase1-frame-probes.csv).
- **Short Turbo baseline on the alpha radios.** Set both bench radios to Short Turbo. With the same 208-byte frame, four-packet ACK window and hybrid TLS, two synthetic 10 KB verified calls took **10.12** and **9.49 seconds**, compared with **58.28** and **63.36** on Medium Fast. The 34,684-byte call took **44.64 seconds**, compared with **227.27**. All six transfers had zero retries; the number of data packets did not change. A separate two-direction check verified a 34.7 KB A → B request in **37.67 seconds** and a 39.5 KB B → A reply in **51.29 seconds**, both with zero retries. These are close-range synthetic samples, not wallet payment times. Both wallet stations restarted on Short Turbo and paired over hybrid TLS with Tor egress. [Speed chart](docs/results/preset-radio.svg) · [Preset measurements](docs/results/preset-radio.csv) · [Two-direction measurements](docs/results/preset-bidir.csv).
- **Negotiated link-speed options.** Added an optional five-to-sixteen-fragment selective ACK window and an eight-byte post-handshake radio header. The compact header keeps a 31-bit session tag and a 24-bit sequence number; a six-byte design would have reduced the session tag to 16 bits. Both features negotiate through the pinned hybrid TLS helper and fall back to the previous format when a peer lacks support. Added opt-in larger encrypted frames for the 2.8.3 trial. The first 221-byte probe failed to pair; a handshake race was then fixed and the second 221-byte probe and a 220-byte probe still failed to pair. Two 219-byte trials then passed, making 219 bytes the maximum verified frame on this pair. The parser rejects 220 and 221. Local integration tests cover the new framing and fallback.
- **Meshtastic 2.8.3 Alpha on two radios.** Flashed the official board-specific images to both radios after verifying the downloads and preparing rollback images. In a matched series of three synthetic calls over hybrid TLS, two 10 KB transfers took **86.43 → 58.28** and **69.85 → 63.36 seconds**; a 34,684-byte call took **267.21 → 227.27 seconds**. Retries were **1 → 0**, **0 → 0** and **2 → 0**. This is one bench series, so the 15% improvement on the largest call is a trial result, not a general speed claim. [Chart](docs/results/firmware-radio.svg) · [All measurements](docs/results/firmware-radio.csv).
- **Pairing after firmware upgrade.** [Meshtastic 2.8 changes node numbers](https://meshtastic.org/blog/lets-talk-about-2-8/) while retaining public identity keys. BarkMesh correctly refused to use A's payment journal with the new IDs. Added a one-time migration that checks the old pairing, unchanged peer pin, independently pinned local identity, live pinned peer and absence of pending debits. The existing Mainnet wallet and journal then started on the alpha pair, both stations paired over hybrid TLS, and the dashboard responded. No payment was made on the alpha build yet.
- **LNA eligibility.** The alpha's FEM LNA AUTO mode requires a board with a switchable external LNA. Neither lab board defines that hardware feature, so this pair cannot test AUTO or attribute its measured timing change to LNA. Transparent mode was not enabled; its effect on BarkMesh remains unmeasured.

### Afternoon

- **Small cosign proof references.** The live Mainnet cosign request was only 4,859 raw bytes, below the earlier large-proof cache threshold. The codec can now reuse byte-identical registered output ranges in smaller cosign requests too, with an exact digest check and fragment-count fallback. A constructed 4,859-byte cosign fell from 4,873 to 462 encoded bytes, or 26 to 3 estimated data fragments. The 21-sat live send above ran before this change, so its real saving remains unmeasured.
- **Timed Mainnet send.** A sent 21 sats to a fresh external Ark address through B. From confirmation launch to the successful local wallet debit took **362 seconds** on the updated Medium Fast build, with two radio retries and no new reconnects. A's balance changed from 52 to 31 sats; one matching successful outbound movement was verified. Recipient credit remains for the recipient to confirm. [Timing chart](docs/results/mainnet-timing.svg) · [Measured call sizes](docs/results/mainnet-send.svg).
- **Live send compression.** The first output registration carried 106,054 raw bytes and 34,684 radio bytes, or an estimated 553 → 181 data fragments. The cosign request carried 4,859 → 4,111 bytes, below the size where the new large cosign proof reference applies. A changed registration reused history (110,848 → 3,488 bytes), as did the final delivery (110,883 → 438 bytes). These are measured payload sizes; the first registration still dominates airtime.
- **Updated Mainnet lab pair.** After the full local suite passed, both physical-radio stations were updated to the build containing the large-proof bounds, cosign proof reuse and shorter lost-trigger wait. They paired with hybrid TLS, A retained its verified 52-sat balance, and the dashboard and monitor returned HTTP 200 before the next payment test.
- **Faster lost-fragment probe.** A four-packet window now probes a missing trigger after at most two acknowledgement intervals instead of four, even after pairing. It retries only the original trigger and still requires the matching window receipt before advancing. This changes the worst-case wait from 40 to 20 seconds with the lab's 10-second acknowledgement interval; the full Mainnet transfer has not yet been rerun on this build.
- **Proof reuse in cosign requests.** Large `RequestArkoorCosign` messages can now reference byte-identical output ranges already present on both sides of the authenticated session. Cosign-specific bytes remain literal, and a SHA-256 commitment verifies reconstruction. The encoder falls back when no matching source or packet saving exists. Synthetic coverage confirms a 96 KiB repeated proof fits in two estimated data fragments; a matching live Mainnet send is still needed to measure the actual gain.
- **Large-proof bounds.** The gateway now rejects decoded large registrations that are not canonical output lists, rejects encoded requests that exceed the radio ceiling, and bounds proof-patch expansion to the largest valid patch size.
- **Mainnet timing baseline.** A 52-sat external payment reached A through B. The successful manual inbox check took **458 seconds** from launch to verified wallet credit on two Medium Fast radios, with nine radio retries and no reconnect. This starts after repair of a gRPC size-limit failure; it excludes the earlier wait and therefore is not a funding-to-credit time. A showed one matching receipt and a 52-sat balance. The [timing row](docs/results/mainnet-timing.csv) is separate from the small Signet transfer sample.
- **Second live proof.** Its first inbox response carried 138,356 raw bytes and 39,525 bytes after lossless radio encoding, an estimated 721 to 207 data fragments. The output registration then reused the cached proof and carried 57 bytes from 138,352 raw bytes, an estimated 721 to one data fragment. [Measured proof sizes](docs/results/mainnet-proofs.svg) exclude acknowledgements, retries and the other calls in the 458-second check.
- **Bounded raw Ark replies.** The gateway can receive up to 512 KiB of raw Ark proof data locally and pass it to A only when the lossless encoding fits the separate 128 KiB radio message cap. An incompressible oversize reply fails before a radio write. A 52-sat Mainnet mailbox message exposed the previous 128 KiB gRPC receive ceiling.
- **Live warm-proof measurement.** A registration during the Mainnet return trial carried 96,466 bytes before radio encoding and 2,412 bytes on the link, or 503 to 13 estimated data packets. The [proof chart](docs/results/mainnet-proofs.svg) keeps this measured row separate from constructed codec tests. Payment settlement is tracked separately.
- **Proof patch compression.** A bounded DEFLATE stream can compress patch instructions, and 32-byte anchors find shorter shifted matches. Changed large deliveries can reuse only registered proof bytes. Constructed cases fell from 53 to 1 estimated data packet for a repeated literal, 314 to 53 for reordered short spans, and 202 to 4 for a changed delivery. These are synthetic cases, not live Mainnet timings. A second full DEFLATE pass was removed from large registration encoding.
- **Mainnet proof follow-up.** Large cosign and delivery requests now use independent DEFLATE or bounded LZMA2 streams when they save radio packets. Large proof references remain valid through slow transfers and operator review. Multiple mailbox outputs can form one bounded proof source. These changes have offline round-trip tests; live payment results are still being measured.
- **Wallet scan and receive fixes.** A new receive address resumes automatic inbox checks even when an older unused address has aged out. Populated Esplora history pages can compress on the default profile as well as the large-proof profile. Large scans use the full radio timeout. Follow-up pages can carry bounded large replies through B; that path has offline tests but no busy Mainnet wallet trial yet.
- **Wallet-free gateway.** B can explicitly run as a relay with `BM_RELAY_ONLY=1`. The dashboard labels it, and the station stops calling a missing wallet.

- **Nonempty wallet scans.** Four Esplora script-history pages can now use a compressed reply when a large-proof pair saves a packet. A batch that still exceeds its 128 KiB ceiling falls back to individual page reads. Errors stay errors and no empty history is invented.

- **Large Ark proofs.** Added an opt-in 128 KiB ceiling for selected Ark messages. TLS records and radio packets stay at their original limits. For large payment outputs the encoder compares a fixed-memory LZMA2 stream with DEFLATE and the literal bytes. An exact registration can reuse the output after delivery.
- **Automatic inbox checks.** For two hours after an external address is issued, a mesh-only station checks once every five minutes across all waiting addresses. Peer recovery and manual inbox checks share the same timer. A relay without a wallet can now identify itself on the monitor.
- **Wallet initialization over radio.** A [fresh Mainnet wallet](docs/results/history.md#mainnet-wallet-initialization-over-two-radios) completed its initial scan through B. Added bounded Esplora block and history reads. Four concurrent script queries fit in one 130-byte payload.
- **External Ark transfers.** Added Mainnet receive addresses, expiring reviews, a second check of the destination’s history and explicit real-money confirmation. Signet remains the default. Added guidance for uncertain debits.

- **Read-only Mainnet check.** The [gateway reached Ark and Esplora through Tor](docs/results/history.md#read-only-mainnet-check). The test used public information only, with no wallet or funds.
- **Lab chart.** The [latest radio results](docs/results/radio-bench.svg) show the two Signet payments and the separate synthetic mailbox test. The original 18 transfers and four renewal trials keep their own charts and statistics.
- **Renewal after payment.** After the return, a [status check](docs/results/history.md#signet-payments-after-the-compression-update) detected changed outputs. The next automatic check scheduled all five current outputs for a future round.
- **Signet payments.** After the compression update, two [11-sat transfers](docs/results/history.md#signet-payments-after-the-compression-update) verified in **24 seconds out and 22 seconds back**. Both balances reconciled with zero retries.
- **Radio measurements.** A [four-message mailbox reply](docs/results/history.md#compact-replies-over-two-radios) took **6 data packets instead of 49** on two physical radios. A separate registration request went from two packets to one. Both comparisons used synthetic data.
- **Gateway diagram.** The [off-grid cabin](docs/gateway-route.svg) shows where Station A signs locally and how Station B provides Internet access.
- **[ArkFaucet](https://arkfaucet.com/) receipt.** [Station A received 500 Signet sats in 33 seconds](docs/results/history.md#arkfaucet-to-station-a) through two physical radios. The existing build registered the output in 34 bytes. A later check found all five current outputs in one scheduled round.
- **Mailbox compression.** Added [compact replies for one to four payments](docs/results/history.md#compact-mailbox-replies). In a synthetic four-payment batch with matching history, the real hybrid TLS helper sent **6 reply packets instead of 49** over simulated radios.
- **DEFLATE.** Splitting blocks around repeated data saved [745 packets across 10,560 synthetic messages](docs/results/history.md#checking-packet-boundaries). The encoder keeps the original stream on a packet-count tie.
- **Lost replies.** A retry of a fragment with a combined acknowledgement now carries the same acknowledgement. Simulated losses of both single-packet and grouped replies recovered without repeating the application request.
- **Renewal recovery.** A new receipt can restart planning after an automatic rejection. After an operator clears an uncertain automatic request, A first checks that every original input was spent. Manual requests retain their existing approval rules.
- **Tests and charts.** Gateway tests use independent loopback ports. The full suite checks generated chart files without rewriting them. The timing charts show observed retry counts, the one-minute target and the recovery error during the 61-second return.
- **Automatic renewal over the mesh.** Station A [renewed nine Signet outputs through two physical radios](docs/results/history.md#automatic-renewal-over-two-radios). The earliest expiry advanced **135 blocks**. Automatic renewal remains opt-in for Signet Gateway mode.
- **Small receipts.** Let Bark group small outputs with larger ones for future rounds. The dashboards show partial coverage and the earliest expiry. An unchanged partial schedule triggers status checks without a duplicate submission. After another pair of payments, Bark confirmed a future round covering **all four current outputs**.
- **Four more payments.** Both stations verified each transfer. A → B took **26 and 22 seconds**. B → A took **67 and 61 seconds**. The [new chart](docs/results/renewal-payments.svg) keeps these results separate from the original 18.

### Morning

- **Automatic renewal.** Added [opt-in scheduling for mesh-only Signet wallets](docs/renewal.md#automatic-renewal-on-signet). Station A asks Bark for a future delegated round, checks existing schedules before submitting and reconciles spent inputs after payments. The dashboard separates the scheduled block from verified replacement expiry.
- **Payment and reconnect tests.** Repeated [two simulated transfers and a lost-reply renewal](docs/results/history.md#scheduled-renewal-tests) three times at each frame size. Both directions verified in every run. The lost-reply test observed one submission per run.
- **Project guides.** Added [shared AI assistant instructions](AGENTS.md), a [contributor test matrix](CONTRIBUTING.md#choose-a-check), [private reporting guidance](SECURITY.md) and GitHub templates.
- **Getting started.** Added [a simulated payment walkthrough](docs/setup.md), `make check` for the Python demo tests and preview commands for both wallet modes.
- **Payment timing.** Published [charts and source data](docs/results/history.md#payment-timing-over-two-radios) for 18 verified Signet payments. Median offer-to-verification time was **37 seconds** on Medium Fast (14 payments) and **112.5 seconds** on Long Fast (4 payments). All 14 Medium Fast transfers finished within a minute on the bench. The [early Long Fast estimates](docs/results/history.md#early-gateway-timings) are separate.
- **Pairing.** Extended the four-packet window to the rest of the handshake after the first fragment. [Two radios paired](docs/results/history.md#pairing-with-wider-windows) in **30 transmissions** with zero retries. A took 27.0 seconds and B took 25.3 seconds.
- **Compression.** Tried a second DEFLATE setting for messages near a packet boundary. It [saved one packet in 288 of 6,720 synthetic cases](docs/results/history.md#checking-packet-boundaries). No case grew by a packet.
- **Mailbox replies.** Reused recent registrations within a paired session. Four [measured replies](docs/results/history.md#payment-timing-over-two-radios) shrank by **89.3% to 91.7%** compared with ordinary compression. The savings apply to the reply alone.
- **Radio traffic.** Added [optional combined acknowledgements](docs/implementation.md#combined-acknowledgements). A reply can carry the final receipt. A separate receipt still goes out if the peer has nothing to send.
- **Protocol v3.** Added negotiation with v2 fallback. In a [two-radio comparison using synthetic messages](docs/results/history.md#two-radio-compression-comparison), a repetitive status reply fell from **17 to 2** data packets and a registration fell from **5 to 1**.
- **Payment recovery.** Bound each peer debit to an unused destination. [Failed or canceled debits](docs/implementation.md#payment-verification-and-recovery) release their reservation after verification. An uncertain payment stays visible for review.

### Overnight

- **Smaller registrations.** [One-byte output selectors](docs/implementation.md#pairing-and-packet-efficiency) fit all 192 test permutations in one packet. Added the matched 208-byte frame option. The default remains 200 bytes.
- **Dashboard.** Added [read-only station reports](docs/implementation.md#radio-traffic-and-dashboard) with `./bm status`, displayed the relay direction and elapsed time, and limited the monitor to 25 recent log entries.
- **Chain and round checks.** [Bundled fresh chain reads](docs/results/history.md#compression-progress) and sent only changes to repeated round replies when that saved a packet. The gateway still checks upstream on each poll.

## December 20, 2026

### Late evening

- **Delegated renewal.** A [funded Signet run](docs/results/history.md#funded-signet-tests) confirmed spendable replacements with the earliest expiry **108 blocks later**. Idle balance and renewal checks now wait five minutes after completion.
- **External payments.** Added [Signet sends and mailbox collection](docs/implementation.md#external-signet-transfers) for wallets outside the radio pair. A reviews the destination and signs locally. B relays the request.
- **Fewer transmissions.** Added [grouped acknowledgements](docs/results/history.md#fewer-packets-on-an-established-link), selective retries and a smaller commitment for related registrations. A simulated 15-packet reply went from 30 transmissions to 19 with a window of four.
- **Requests.** A can [request payment over the mesh](docs/implementation.md#request-and-collect-over-the-mesh), disconnect and collect the receipt later. B can approve while A is away. Replaying the request produced one debit in the reconnect test.

### Evening

- **Renewal controls.** Added [approval, expiry and funding checks](docs/implementation.md#gateway-and-wallet-renewal). A lost reply triggers a lookup of the existing round. Spending pauses while the outcome is uncertain.
- **Network controls.** Required [mutually authenticated hybrid TLS](docs/implementation.md#transport-and-network-controls) in both modes, made Tor the default upstream route and separated Signet and Mainnet storage. Mainnet tests used simulated wallets.
- **First gateway transfers.** A reached Ark through B with only a radio connection. A sync recovered the interrupted first send. The [Long Fast return took about 270 seconds](docs/results/history.md#early-gateway-timings). After early compression and automatic recovery, the next pair took about 200 seconds out and 240 seconds back.

### Initial Signet demo

Paired two Bark wallets for encrypted chat, direct sends, approved requests and time-limited gift pickup. Added a read-only monitor, a browser dashboard and a [hardware-free preview](docs/setup.md#try-the-preview). The stations reconcile payment receipts against their own wallet histories.

## Upgrade notes

For compact mailbox replies, rebuild the TLS helper and update the application on both stations. The updated helper negotiates `barkmesh/3c` or `barkmesh/3cp` with combined acknowledgements. An earlier helper can still negotiate the existing mailbox format. In simulated pairings at both frame sizes, the new offer added 25 bytes and no handshake packets.

1. Finish or reconcile pending actions. Preserve wallet data, journals and paired identities. Provision a new pair only for a fresh network or a planned rotation.
2. Rebuild the TLS helper and update both stations. Confirm the network and upstream route with `./bm network`. Use matching frame sizes. Start with the default 200-byte profile and a window of one.
3. Run `./bm doctor` before startup and `./bm verify` after pairing. Check the negotiated protocol in the dashboard route. Use `./bm a probe` to time a radio round trip without contacting Ark. See the [setup guide](docs/operate.md#run-the-gateway).

**Meshtastic 2.7 → 2.8.** Firmware 2.8 changes node numbers even when the radio identity keys survive. Verify both public keys against the pair's existing pins, update `OWN` and `PEER`, and reconcile pending debits before restarting a wallet station. Its journal rejects the new IDs by default. For one startup only, set `BM_PAIR_MIGRATE_FROM` to the exact old `OWN:PEER` values and `BM_PAIR_MIGRATE_OWN_PIN` to this radio's identity fingerprint as pinned by the other station before the upgrade. BarkMesh also checks the unchanged peer pin, the live peer and the current radio numbers. Remove both migration variables after the journal has bound to the new pair. Preserve the journal and wallet data; a new journal would lose payment recovery history.
