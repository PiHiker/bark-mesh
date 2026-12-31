# Security and privacy

**BarkMesh is experimental. Start with [the offline preview](docs/setup.md), then use Signet.** The [Mainnet bench test](docs/results/history.md#mainnet-wallet-initialization-over-two-radios) demonstrated a payment and return. Mainnet renewal remains unverified. Keep independent backups and a recovery plan under your control.

## Report a concern privately

**Keep vulnerability details out of issues, pull requests, discussions and public chat.** If GitHub offers **Security → Report a vulnerability**, follow [GitHub’s private reporting steps](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/report-privately). Otherwise, use an existing private channel with a maintainer. If you have none, ask [the maintainer](https://github.com/PiHiker) for a private contact method. Share no details of the finding until you have one.

Include the affected commit or version, the mode (Gateway or Mesh), what you expected, what happened and the possible impact. If you can reproduce it safely, use the offline preview with invented data. Do not test on someone else's station, send funds or repeat a payment to produce a report.

## Before sharing a report

| Safe to include | Keep private |
| --- | --- |
| Station A and Station B, firmware build, preset and aggregate retry counts | Radio names, node numbers, serial paths, device fingerprints, coordinates and exact locations |
| Simulated amounts and elapsed durations | Real addresses, invoices, transaction or movement IDs, balances, payment times and QR codes |
| A short description with invented values | Recovery words, keys, wallet backups, certificates, pins, pairing codes, review tickets and session cookies |
| Software versions and the name of a setting | Actual configuration, hostnames, IP addresses, proxy details, live links, logs, packet captures and screenshots |

Never attach `.env`, `data/`, local reports or rendered Compose output. Even a private report should contain only the minimum redacted information needed to investigate.

## If sensitive data was shared

1. Limit access and tell the operator privately. Revoke or rotate any exposed access credentials. If wallet recovery material was exposed, follow your independent wallet recovery plan immediately.
2. Identify where copies may remain, including commits, attachments, build logs and artifacts. Deleting the latest copy leaves earlier revisions accessible. Coordinate cleanup with the maintainer using [GitHub's removal guidance](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository).
3. Preserve the original payment journal privately. Do not delete wallet state or share secret material to prove an exposure.

## Deployment boundaries

- **Wallet and host.** Station A signs locally. In the single-host setup, the host administrator controls both stations. Keep the dashboard on loopback. An unlocked session can control both wallets, and even the locked monitor can show balances and activity. Use simulated data for demonstrations.
- **Radio.** Both modes require pinned peers, Meshtastic PKI and mutually authenticated hybrid TLS 1.3. Hybrid key agreement protects the radio session. It does not change Bitcoin signatures. Radio headers can reveal node numbers. Review location sharing, NodeInfo and MQTT before transmitting.
- **Gateway.** Station B terminates the encrypted link and can read, delay or withhold relayed requests. During initialization, the gateway and chain service can see script hashes. Tor is the default upstream route. It cannot hide relayed requests from B or local radio traffic from observers. See [privacy and scope](docs/privacy.md#privacy-and-scope).

## If a payment or renewal is uncertain

**Do not resend or begin another renewal.** A radio acknowledgement confirms transport progress only. Keep the original wallet and journal, restore connectivity and reconcile the original operation. An empty history alone cannot rule out later settlement.

- [Peer requests](docs/payments.md#request-a-payment-from-the-mesh-only-station) and [external Ark payments](docs/payments.md#if-a-mainnet-external-send-is-uncertain)
- [Bitcoin and Lightning debit recovery](docs/debit-recovery.md#check-the-existing-payment)
- [Renewal and expiry checks](docs/renewal.md#manual-renewal-and-recovery)
