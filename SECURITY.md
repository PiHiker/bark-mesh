# Security and privacy

BarkMesh is experimental. Start with Signet. [Mainnet testing](docs/results/history.md#mainnet-wallet-initialization-over-two-radios) includes wallet initialization through a radio gateway. Mainnet renewal remains unverified. Keep an independent recovery plan and separate backups under your control.

## Report a concern privately

For a possible security issue, use GitHub's **Security → Report a vulnerability** if available. Otherwise, arrange a private channel with a repository maintainer before sharing details. Keep sensitive findings out of issues, pull requests and chat transcripts.

Include the affected version, what you expected, what happened and the impact. Prefer a minimal example using the offline preview and invented data. Never send wallet backups, secrets or a live dashboard link.

## Before sharing a report

- Omit wallet addresses, transaction and movement IDs, recovery words, private keys, pairing codes, session cookies, certificates and pins.
- Omit radio node numbers, serial paths, location, hostnames, network addresses and proxy configuration. Use Station A and Station B as labels.
- Keep `.env`, `data/`, local reports, logs, screenshots and packet captures private. A rendered Compose configuration can include local values. Use a short redacted description.
- If information has already been shared, limit further access and contact the operator privately. Removing a file from the latest commit leaves earlier copies in history.

## Deployment boundaries

The dashboard controls both stations. Even a locked monitor can display balances and activity. Keep the dashboard on loopback. Use [the preview](docs/setup.md) for demonstrations.

Both modes require mutually authenticated hybrid TLS over radio. Station B can read the Ark and chain requests it relays. During initialization the gateway and chain service see script hashes and may correlate the queries. A signs with its own wallet. Tor is the default upstream route and does not conceal local radio activity. See [privacy and scope](docs/privacy.md#privacy-and-scope).

If an actual payment or renewal times out, keep the original state and verify its outcome before taking further action. A radio receipt alone cannot establish settlement. See [payment recovery](docs/payments.md#request-a-payment-from-the-mesh-only-station) and [renewal checks](docs/renewal.md#renew-expiring-funds).
