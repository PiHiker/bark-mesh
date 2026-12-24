# BarkMesh instructions for coding agents

## Start offline

For a request to set up or try BarkMesh, default to the [offline preview](docs/setup.md). It runs two simulated stations on one computer. From the directory containing `bm` and `Makefile`, use Python 3.13 with SQLite.

```sh
python3 --version
make check
```

Without GNU Make, run `PYTHONPATH=app:test PREVIEW_GATEWAY=1 python3 -m unittest test_demo test_dashboard`. A successful run ends in `OK`. No package install, Docker service, wallet, radio or `.env` file is needed for this check.

For an interactive demo, give the user `make preview` and [the loopback URL](http://127.0.0.1:18780/). The one-time code belongs in the user's terminal. Keep it out of transcripts and links. The [10-sat walkthrough](docs/setup.md#verify-your-first-simulated-payment) verifies both simulated balances. Stop the preview with Ctrl+C. Use `make preview-mesh` to compare Mesh mode.

## Keep live operations separate

- Work from tracked source and [.env.example](.env.example). Leave real configuration, wallet data, keys, transport identities, reports and logs private. Never request secrets or print resolved Compose settings.
- Require explicit operator authorization for deployment, station restarts, radio changes, external calls, funding, network switches and payments. Leave wallet creation, signing, approval and recovery material to the operator. Keep `BM_AUTO_RENEW_SIGNET` off during setup. Only the operator can authorize [recurring Signet renewals](docs/renewal.md#automatic-renewal-on-signet). Never provision over existing data or switch a station to Mainnet as part of setup.
- For an authorized hardware walkthrough, follow [Run the gateway](docs/operate.md#run-the-gateway). `./bm doctor` checks a configured host and may contact proxies. `./bm verify` checks a running pair. Both are outside the offline preview.
- Keep ports on loopback. Preserve Tor by default and stop if all proxies fail. The `direct` wallet profile selects Mesh mode. Only `BM_EGRESS=direct` opts out of Tor.
- Keep changes local unless the operator explicitly authorizes publication. Check the staged paths and diff for the identifiers listed in [SECURITY.md](SECURITY.md).

## Find the right code

| Area | Start here |
| --- | --- |
| Station lifecycle, commands, health | `app/station.py`, `app/ctl.py`, `app/doctor.py`, `bm` |
| Ark calls, receipts, payments and renewal | `app/bark.py`, `app/engine.py`, `app/recovery.py`, `app/renewal.py` |
| Radio, pairing and transport | `app/radio.py`, `app/meshlink.py`, `gateway/main.go` |
| Relay, routing and compression | `app/arkrelay.py`, `app/routes.py`, `app/protocol.py`, `app/vtxocache.py` |
| Dashboard and simulation | `app/dashboard.py`, `app/web/`, `test/preview.py` |
| Reproducible measurements | `test/measure.py`, `docs/results/`, [lab results](docs/results/history.md#lab-results) |

## Preserve these behaviors

1. Both modes require mutually authenticated hybrid TLS. In Gateway mode A reaches Ark through B. B can see relayed requests. Each wallet signs locally.
2. A radio acknowledgement proves transport progress only. Reconcile with wallet history after a timeout. Never repeat a debit or renewal to resolve an uncertain result. Report renewal only after verifying the replacement outputs and their expiry.
3. Keep Signet and Mainnet state separate. Preserve explicit approvals, replay protection and the original journal across restarts.
4. Compression must restore the exact original bytes. Bound decoding, verify references and discard session history on reconnect. Measure fragments as well as bytes.

## Finish a change

Use the [test matrix](CONTRIBUTING.md#choose-a-check). Run `make test-ui` for browser changes. For the full suite, follow [test setup](docs/testing.md#tests) and run `make test`. Run `git diff --check`. Add a dated [changelog](CHANGELOG.md) entry for user-facing changes. Report the checks run, anything skipped and whether all activity was simulated.
